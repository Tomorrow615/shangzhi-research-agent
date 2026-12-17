from __future__ import annotations

from datetime import datetime, timezone
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps.auth import CurrentUserContext, get_current_user
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    AnalysisResult,
    AuditLog,
    Material,
    ModelConfig,
    Report,
    ResearchTask,
    TaskStageLog,
)
from app.models.enums import ObjectType, OperatorType, StageLogStatus, TaskStatus
from app.schemas.research import (
    ModelConfigSummaryResponse,
    ResearchAnalysisResultResponse,
    ResearchMaterialResponse,
    ResearchQuestionRequest,
    ResearchQuestionResponse,
    ResearchQuestionCitationResponse,
    ResearchReportResponse,
    ResearchTaskCreateRequest,
    ResearchTaskDetailResponse,
    ResearchTaskListResponse,
    ResearchTaskStatusResponse,
    ResearchTaskSummaryResponse,
    TaskStageLogResponse,
)
from app.services.report_qa import answer_report_question, select_citations
from app.agent.engine import EvidenceRun, render_answer
from app.services.ai_research import format_object_type_label, sanitize_report_markdown
from app.services.model_configs import (
    PROVIDER_GEMINI,
    PROVIDER_OPENAI_COMPATIBLE,
    normalize_provider_code,
)
from app.services.research_tasks import append_stage_log

router = APIRouter(prefix="/research/tasks", tags=["research-tasks"])
SUPPORTED_RESEARCH_MODEL_PROVIDERS = {"local", PROVIDER_GEMINI, PROVIDER_OPENAI_COMPATIBLE}

DISPLAY_TEXT_REPLACEMENTS = (
    ("课堂演示", "课堂展示"),
    ("演示用途", "展示用途"),
    ("演示链路", "研究流程"),
    ("演示兜底材料", "公开信息核验材料"),
    ("兜底材料", "公开信息核验材料"),
    ("采集失败", "未返回可用数据"),
    ("接口暂不可用", "当前材料暂未覆盖"),
)

DISPLAY_TEXT_PATTERNS = (
    (r"免费搜索来源[：:]\s*", ""),
    (r"检索关键词[：:][^。\n]*(?:。|\n|$)", ""),
    (r"\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*", ""),
    (r"来源(?:标题|域名|链接|摘要)[：:][^。\n]*(?:。|\n|$)", ""),
    (r"(?:source_name|authority_level|published_at|source_url)\s*:\s*[^。\n]*(?:。|\n|$)", ""),
)


def is_admin(current_user: CurrentUserContext) -> bool:
    return "admin" in current_user.role_codes


def resolve_operator_type(current_user: CurrentUserContext) -> str:
    if is_admin(current_user):
        return OperatorType.ADMIN.value
    return OperatorType.USER.value


def generate_task_no() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"RT{timestamp}{uuid4().hex[:6].upper()}"


def sanitize_display_text(value: str | None) -> str | None:
    if value is None:
        return None

    cleaned = value
    for source, replacement in DISPLAY_TEXT_REPLACEMENTS:
        cleaned = cleaned.replace(source, replacement)
    for pattern, replacement in DISPLAY_TEXT_PATTERNS:
        cleaned = re.sub(pattern, replacement, cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[；;]\s*(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*", "", cleaned)
    cleaned = re.sub(r"(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*(?:。|\n|$)", "", cleaned)
    cleaned = re.sub(r"[\t ]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()


def sanitize_text_list(value: str | list[str] | None) -> str | list[str] | None:
    if isinstance(value, list):
        return [item for item in (sanitize_display_text(item) for item in value) if item]
    return sanitize_display_text(value)


def sanitize_analysis_text(value: str | None) -> str | None:
    cleaned = sanitize_display_text(value)
    if cleaned is None:
        return None
    return "\n".join(line for line in cleaned.splitlines() if line.strip())


def sanitize_structured_payload(value: dict | None) -> dict | None:
    if not isinstance(value, dict):
        return value
    cleaned = dict(value)
    if isinstance(cleaned.get("report_markdown"), str):
        cleaned["report_markdown"] = sanitize_report_markdown(cleaned["report_markdown"])
    for key in ("summary", "conclusion"):
        if isinstance(cleaned.get(key), str):
            cleaned[key] = sanitize_display_text(cleaned[key])
    for key in ("key_findings", "risks", "opportunities"):
        if isinstance(cleaned.get(key), list):
            cleaned[key] = sanitize_text_list(cleaned[key])
    return cleaned


def serialize_model_config(model: ModelConfig | None) -> ModelConfigSummaryResponse | None:
    if model is None:
        return None
    return ModelConfigSummaryResponse(
        id=model.id,
        provider_code=model.provider_code,
        model_name=model.model_name,
        display_name=model.display_name,
    )


def serialize_stage_log(log: TaskStageLog) -> TaskStageLogResponse:
    return TaskStageLogResponse(
        id=log.id,
        stage_code=log.stage_code,
        stage_name=log.stage_name,
        status=log.status,
        message=log.message,
        detail_data=log.detail_data,
        operator_type=log.operator_type,
        created_at=log.created_at,
    )


def serialize_material(material: Material, *, verbatim: bool = False) -> ResearchMaterialResponse:
    return ResearchMaterialResponse(
        id=material.id,
        title=material.title,
        summary=material.summary if verbatim else sanitize_display_text(material.summary),
        content_text=material.content_text if verbatim else sanitize_display_text(material.content_text),
        source_name=material.source_name,
        source_url=material.source_url,
        source_type=material.source_type,
        authority_level=material.authority_level,
        published_at=material.published_at,
        captured_at=material.captured_at,
        topic_tag=material.topic_tag,
        relevance_score=float(material.relevance_score),
        is_selected=material.is_selected,
    )


def serialize_analysis_result(
    result: AnalysisResult | None,
) -> ResearchAnalysisResultResponse | None:
    if result is None:
        return None

    verbatim = "run" in (result.structured_payload or {})
    return ResearchAnalysisResultResponse(
        id=result.id,
        summary=result.summary if verbatim else sanitize_display_text(result.summary),
        key_findings=result.key_findings if verbatim else sanitize_analysis_text(result.key_findings),
        risks=sanitize_analysis_text(result.risks),
        opportunities=sanitize_analysis_text(result.opportunities),
        conclusion=result.conclusion if verbatim else sanitize_display_text(result.conclusion),
        structured_payload=result.structured_payload if verbatim else sanitize_structured_payload(result.structured_payload),
        model_config_detail=serialize_model_config(result.model_config),
        created_at=result.created_at,
        updated_at=result.updated_at,
    )


def serialize_report(report: Report | None, *, verbatim: bool = False) -> ResearchReportResponse | None:
    if report is None:
        return None

    return ResearchReportResponse(
        id=report.id,
        report_type=report.report_type,
        report_version=report.report_version,
        title=report.title,
        markdown_content=report.markdown_content if verbatim else sanitize_report_markdown(report.markdown_content or ""),
        status=report.status,
        created_at=report.created_at,
        updated_at=report.updated_at,
    )


def sort_stage_logs(logs: list[TaskStageLog]) -> list[TaskStageLog]:
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(logs, key=lambda item: ((item.created_at or fallback_time), item.id or 0))


def sort_materials(materials: list[Material]) -> list[Material]:
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    return sorted(
        materials,
        key=lambda item: (
            -int((item.published_at or item.captured_at or fallback_time).timestamp()),
            item.id or 0,
        ),
    )


def resolve_latest_analysis_result(
    results: list[AnalysisResult],
) -> AnalysisResult | None:
    if not results:
        return None
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    return max(
        results,
        key=lambda item: ((item.updated_at or item.created_at or fallback_time), item.id or 0),
    )


def resolve_latest_report(reports: list[Report]) -> Report | None:
    if not reports:
        return None
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    return max(
        reports,
        key=lambda item: (item.report_version, item.updated_at or fallback_time, item.id or 0),
    )


def serialize_task_summary(task: ResearchTask) -> ResearchTaskSummaryResponse:
    return ResearchTaskSummaryResponse(
        id=task.id,
        task_no=task.task_no,
        object_type=task.object_type,
        object_name=task.object_name,
        task_title=task.task_title,
        research_goal=task.research_goal,
        status=task.status,
        current_stage=task.current_stage,
        progress_percent=task.progress_percent,
        result_summary=task.result_summary,
        error_message=task.error_message,
        selected_model=serialize_model_config(task.selected_model),
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def serialize_task_detail(task: ResearchTask) -> ResearchTaskDetailResponse:
    stage_logs = [serialize_stage_log(log) for log in sort_stage_logs(task.task_stage_logs)]
    verbatim = bool((task.task_params or {}).get("agent"))
    materials = [serialize_material(item, verbatim=verbatim) for item in sort_materials(task.materials)]
    latest_analysis_result = serialize_analysis_result(
        resolve_latest_analysis_result(task.analysis_results)
    )
    latest_report = serialize_report(resolve_latest_report(task.reports), verbatim=verbatim)

    return ResearchTaskDetailResponse(
        **serialize_task_summary(task).model_dump(),
        user_id=task.user_id,
        time_range=task.time_range,
        source_strategy=task.source_strategy,
        task_params={k: v for k, v in task.task_params.items() if k != "_pending_input"},
        started_at=task.started_at,
        completed_at=task.completed_at,
        stage_logs=stage_logs,
        materials=materials,
        latest_analysis_result=latest_analysis_result,
        latest_report=latest_report,
    )


def serialize_task_status(task: ResearchTask) -> ResearchTaskStatusResponse:
    stage_logs = [serialize_stage_log(log) for log in sort_stage_logs(task.task_stage_logs)]
    verbatim = bool((task.task_params or {}).get("agent"))
    materials = [serialize_material(item, verbatim=verbatim) for item in sort_materials(task.materials)]
    latest_analysis_result = serialize_analysis_result(
        resolve_latest_analysis_result(task.analysis_results)
    )
    latest_report = serialize_report(resolve_latest_report(task.reports), verbatim=verbatim)

    return ResearchTaskStatusResponse(
        id=task.id,
        task_no=task.task_no,
        status=task.status,
        current_stage=task.current_stage,
        progress_percent=task.progress_percent,
        result_summary=task.result_summary,
        error_message=task.error_message,
        started_at=task.started_at,
        completed_at=task.completed_at,
        live_run=(task.task_params or {}).get("live_run"),
        stage_logs=stage_logs,
        materials=materials,
        latest_analysis_result=latest_analysis_result,
        latest_report=latest_report,
    )


def resolve_model_config(db: Session, selected_model_id: int | None) -> ModelConfig:
    settings = get_settings()
    default_provider_code = normalize_provider_code(settings.default_model_provider)
    if selected_model_id is not None:
        model = db.scalar(
            select(ModelConfig).where(
                ModelConfig.id == selected_model_id,
                ModelConfig.is_enabled.is_(True),
                ModelConfig.provider_code.in_(SUPPORTED_RESEARCH_MODEL_PROVIDERS),
            )
        )
        if model is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected model is not available.",
            )
        return model

    model = db.scalar(
        select(ModelConfig)
        .where(
            ModelConfig.is_enabled.is_(True),
            ModelConfig.is_default.is_(True),
            ModelConfig.provider_code.in_(SUPPORTED_RESEARCH_MODEL_PROVIDERS),
        )
        .order_by(ModelConfig.id.asc())
    )
    if model is not None:
        return model

    model = db.scalar(
        select(ModelConfig)
        .where(
            ModelConfig.is_enabled.is_(True),
            ModelConfig.provider_code == default_provider_code,
        )
        .order_by(ModelConfig.id.asc())
    )
    if model is not None:
        return model

    model = db.scalar(
        select(ModelConfig)
        .where(
            ModelConfig.is_enabled.is_(True),
            ModelConfig.provider_code.in_(SUPPORTED_RESEARCH_MODEL_PROVIDERS),
        )
        .order_by(ModelConfig.id.asc())
    )
    if model is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No enabled model configuration is available.",
        )
    return model


def write_audit_log(
    db: Session,
    *,
    current_user: CurrentUserContext,
    target_id: str,
    action_type: str,
    action_detail: str,
    request: Request,
) -> None:
    ip_address = request.client.host if request.client is not None else None
    db.add(
        AuditLog(
            user_id=current_user.user.id,
            action_type=action_type,
            target_type="RESEARCH_TASK",
            target_id=target_id,
            action_detail=action_detail,
            ip_address=ip_address,
        )
    )


def load_task(
    db: Session,
    *,
    task_id: int,
    current_user: CurrentUserContext,
) -> ResearchTask:
    statement = (
        select(ResearchTask)
        .options(
            selectinload(ResearchTask.selected_model),
            selectinload(ResearchTask.task_stage_logs),
            selectinload(ResearchTask.materials),
            selectinload(ResearchTask.analysis_results).selectinload(AnalysisResult.model_config),
            selectinload(ResearchTask.reports),
        )
        .where(ResearchTask.id == task_id)
    )
    if not is_admin(current_user):
        statement = statement.where(ResearchTask.user_id == current_user.user.id)

    task = db.scalar(statement)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Research task not found.",
        )
    return task


@router.post("", response_model=ResearchTaskDetailResponse, status_code=status.HTTP_201_CREATED)
def create_research_task(
    payload: ResearchTaskCreateRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchTaskDetailResponse:
    model = resolve_model_config(db, payload.selected_model_id)
    object_label = format_object_type_label(payload.object_type.value)
    task_title = payload.task_title or f"{payload.object_name} {object_label}调研任务"
    source_strategy = payload.source_strategy or "DEFAULT"
    task_no = generate_task_no()
    if {"agent", "_pending_input"}.intersection(payload.task_params):
        raise HTTPException(400, "任务参数包含保留字段。")
    params = payload.task_params
    if spec := payload.evidence:
        if not (payload.research_goal or "").strip() or len(payload.research_goal) > 1000:
            raise HTTPException(400, "请输入 1 到 1000 字的研究问题。")
        expected_names = {
            "apple": {"Apple"},
            "microsoft": {"Microsoft"},
            "apple_vs_microsoft": {"Apple vs Microsoft", "Apple", "Microsoft"},
            "saas_case": {"星云协作 SaaS", "星云协作"},
        }
        if not payload.object_name.strip():
            raise HTTPException(400, "研究对象与资料不符。")
        if spec.source in expected_names and (
            payload.object_type != ObjectType.COMPANY
            or payload.object_name.strip() not in expected_names[spec.source]
        ):
            raise HTTPException(400, "研究对象与资料不符。")
        settings = get_settings()
        if spec.online and not (settings.local_db and settings.local_deepseek):
            raise HTTPException(400, "当前是离线服务。请使用 deepseek.cmd 启动后再试。")
        source_strategy = "OFFICIAL_FIRST" if spec.source in {"live_us", "live_cn"} else "EVIDENCE"
        params = {
            "agent": spec.model_dump(exclude={"documents"}), "report_type": "FULL",
            "_pending_input": [doc.model_dump() for doc in spec.documents],
        }

    task = ResearchTask(
        task_no=task_no,
        user_id=current_user.user.id,
        object_type=payload.object_type.value,
        object_name=payload.object_name,
        task_title=task_title,
        research_goal=payload.research_goal,
        time_range=payload.time_range,
        selected_model_id=model.id,
        source_strategy=source_strategy,
        task_params=params,
        status=TaskStatus.QUEUED.value,
        current_stage=TaskStatus.QUEUED.value,
        progress_percent=5,
    )

    append_stage_log(
        task,
        stage_code=TaskStatus.CREATED.value,
        log_status=StageLogStatus.COMPLETED.value,
        message="研究任务已创建。",
        operator_type=resolve_operator_type(current_user),
        detail_data={
            "task_no": task_no,
            "object_type": payload.object_type.value,
            "object_name": payload.object_name,
        },
    )
    append_stage_log(
        task,
        stage_code=TaskStatus.QUEUED.value,
        log_status=StageLogStatus.COMPLETED.value,
        message="任务已进入分析队列。",
        operator_type=OperatorType.SYSTEM.value,
        detail_data={
            "task_no": task_no,
            "selected_model_id": model.id,
            "progress_percent": 5,
            "source_strategy": source_strategy,
        },
    )

    db.add(task)
    db.flush()

    write_audit_log(
        db,
        current_user=current_user,
        target_id=str(task.id),
        action_type="CREATE_RESEARCH_TASK",
        action_detail=(
            f"创建调研任务 {task.task_no}，对象："
            f"{format_object_type_label(payload.object_type.value)} / {payload.object_name}，已进入队列。"
        ),
        request=request,
    )

    db.commit()
    task = load_task(db, task_id=task.id, current_user=current_user)
    return serialize_task_detail(task)


@router.get("", response_model=ResearchTaskListResponse)
def list_research_tasks(
    object_type: ObjectType | None = Query(default=None),
    status_filter: TaskStatus | None = Query(default=None, alias="status"),
    selected_model_id: int | None = Query(default=None, ge=1),
    keyword: str | None = Query(default=None, min_length=1, max_length=255),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchTaskListResponse:
    conditions = []
    if not is_admin(current_user):
        conditions.append(ResearchTask.user_id == current_user.user.id)
    if object_type is not None:
        conditions.append(ResearchTask.object_type == object_type.value)
    if status_filter is not None:
        conditions.append(ResearchTask.status == status_filter.value)
    if selected_model_id is not None:
        conditions.append(ResearchTask.selected_model_id == selected_model_id)
    if keyword is not None:
        like_keyword = f"%{keyword.strip()}%"
        conditions.append(
            (ResearchTask.object_name.ilike(like_keyword))
            | (ResearchTask.task_title.ilike(like_keyword))
        )
    if created_from is not None:
        conditions.append(ResearchTask.created_at >= created_from)
    if created_to is not None:
        conditions.append(ResearchTask.created_at <= created_to)

    total = db.scalar(select(func.count()).select_from(ResearchTask).where(*conditions)) or 0
    tasks = db.scalars(
        select(ResearchTask)
        .options(selectinload(ResearchTask.selected_model))
        .where(*conditions)
        .order_by(ResearchTask.created_at.desc(), ResearchTask.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return ResearchTaskListResponse(
        items=[serialize_task_summary(task) for task in tasks],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{task_id}/status", response_model=ResearchTaskStatusResponse)
def get_research_task_status(
    task_id: int,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchTaskStatusResponse:
    task = load_task(db, task_id=task_id, current_user=current_user)
    return serialize_task_status(task)


@router.get("/{task_id}", response_model=ResearchTaskDetailResponse)
def get_research_task_detail(
    task_id: int,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchTaskDetailResponse:
    task = load_task(db, task_id=task_id, current_user=current_user)
    return serialize_task_detail(task)


@router.post("/{task_id}/questions", response_model=ResearchQuestionResponse)
def ask_research_report_question(
    task_id: int,
    payload: ResearchQuestionRequest,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchQuestionResponse:
    task = load_task(db, task_id=task_id, current_user=current_user)
    latest_report = resolve_latest_report(task.reports)
    if latest_report is None or not latest_report.markdown_content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前任务还没有可追问的报告。",
        )
    if task.selected_model is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="当前任务没有绑定模型配置。",
        )

    if plan := getattr(task, "task_params", {}).get("agent"):
        history_items = [
            {"question": str(log.detail_data.get("question") or "")}
            for log in sort_stage_logs(task.task_stage_logs)
            if isinstance(log.detail_data, dict) and log.detail_data.get("question")
        ][-3:]
        engine = EvidenceRun(
            task.materials,
            plan["metrics"],
            payload.question,
            plan["depth"],
            conversation_history=history_items,
            chunk_meta=plan.get("chunk_meta"),
            allow_live_search=bool(plan.get("allow_live_search")),
            live_market=str(plan.get("live_market") or "us"),
            settings=get_settings(),
        )
        run = engine.run(
            get_settings(), task.selected_model, plan["online"], payload.selected_text,
        )
        for mat in engine.new_materials:
            task.materials.append(
                Material(
                    task_id=task.id,
                    source_config_id=None,
                    title=str(mat["title"]),
                    summary=str(mat["summary"]) if mat.get("summary") else None,
                    content_text=str(mat["content_text"]) if mat.get("content_text") else None,
                    source_name=str(mat["source_name"]),
                    source_url=str(mat["source_url"]) if mat.get("source_url") else None,
                    source_type=str(mat["source_type"]),
                    authority_level=str(mat["authority_level"]),
                    published_at=mat.get("published_at"),
                    topic_tag=str(mat["topic_tag"]),
                    relevance_score=float(mat.get("relevance_score") or 8.5),
                    dedup_key=str(mat["dedup_key"]) if mat.get("dedup_key") else None,
                    is_selected=True,
                )
            )
        answer = render_answer(run)
        cited = select_citations(answer, task.materials) if run["claims"] else []
        response = ResearchQuestionResponse(
            answer=answer, model=run["model"], provider=run["mode"], run=run,
            citations=[ResearchQuestionCitationResponse(**vars(c)) for c in cited],
        )
        append_stage_log(task, stage_code=TaskStatus.COMPLETED.value,
                         log_status=StageLogStatus.COMPLETED.value,
                         message="报告追问已记录。", operator_type=resolve_operator_type(current_user),
                         detail_data={"question": payload.question, "response": response.model_dump()})
        db.commit()
        return response

    try:
        result = answer_report_question(
            settings=get_settings(),
            model=task.selected_model,
            report=latest_report,
            materials=sort_materials(task.materials),
            question=payload.question,
            selected_text=payload.selected_text,
        )
    except Exception as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="报告追问生成失败，请检查模型配置或稍后重试。",
        ) from error

    return ResearchQuestionResponse(
        answer=result.answer,
        model=result.model,
        provider=result.provider,
        citations=[
            ResearchQuestionCitationResponse(
                source_id=item.source_id,
                title=item.title,
                source_name=item.source_name,
                source_url=item.source_url,
                authority_level=item.authority_level,
            )
            for item in result.citations
        ],
    )


@router.delete("/{task_id}")
def delete_research_task(
    task_id: int,
    request: Request,
    current_user: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    task = load_task(db, task_id=task_id, current_user=current_user)
    task_no = task.task_no
    db.delete(task)
    write_audit_log(
        db,
        current_user=current_user,
        target_id=str(task_id),
        action_type="DELETE_RESEARCH_TASK",
        action_detail=f"删除调研任务 {task_no}。",
        request=request,
    )
    db.commit()
    return {"ok": True, "deleted_id": task_id}
