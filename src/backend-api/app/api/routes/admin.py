from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps.auth import CurrentUserContext, require_roles
from app.db.session import get_db
from app.models import AuditLog, ModelConfig, ResearchTask, Role, SourceConfig, User, UserRole
from app.core.config import get_settings
from app.models.enums import TaskStatus, UserStatus
from app.schemas.admin import (
    AdminAuditActorResponse,
    AdminAuditLogListResponse,
    AdminAuditLogResponse,
    AdminModelConfigListResponse,
    AdminModelConfigResponse,
    AdminModelConfigUpsertRequest,
    AdminModelStatusRequest,
    AdminOverviewMetricsResponse,
    AdminOverviewResponse,
    AdminRecentTaskResponse,
    AdminSourceConfigListResponse,
    AdminSourceConfigResponse,
    AdminSourceConfigUpdateRequest,
    AdminSourceStatusRequest,
    AdminUserListResponse,
    AdminUserSummaryResponse,
)
from app.services.model_configs import (
    default_base_url_for_provider,
    ensure_single_default,
    normalize_provider_code,
    set_model_api_key,
)

router = APIRouter(prefix="/admin", tags=["admin"])


def write_admin_audit_log(
    db: Session,
    *,
    current_user: CurrentUserContext,
    action_type: str,
    target_type: str,
    target_id: str | None,
    action_detail: str,
    request: Request | None = None,
) -> None:
    db.add(
        AuditLog(
            user_id=current_user.user.id,
            action_type=action_type,
            target_type=target_type,
            target_id=target_id,
            action_detail=action_detail,
            ip_address=request.client.host if request and request.client else None,
        )
    )


def serialize_model_config(model: ModelConfig) -> AdminModelConfigResponse:
    return AdminModelConfigResponse(
        id=model.id,
        provider_code=model.provider_code,
        model_name=model.model_name,
        display_name=model.display_name,
        scene_type=model.scene_type,
        api_base_url=model.api_base_url,
        api_key_masked=model.api_key_masked,
        is_enabled=model.is_enabled,
        is_default=model.is_default,
        config_json=model.config_json,
        created_at=model.created_at,
        updated_at=model.updated_at,
    )


def serialize_source_config(source: SourceConfig) -> AdminSourceConfigResponse:
    return AdminSourceConfigResponse(
        id=source.id,
        source_code=source.source_code,
        source_name=source.source_name,
        object_type=source.object_type,
        source_type=source.source_type,
        base_url=source.base_url,
        authority_level=source.authority_level,
        priority_weight=float(source.priority_weight),
        is_enabled=source.is_enabled,
        strategy_json=source.strategy_json,
        created_at=source.created_at,
        updated_at=source.updated_at,
    )


def serialize_user(user: User, *, research_task_count: int) -> AdminUserSummaryResponse:
    role_codes = [user_role.role.role_code for user_role in user.user_roles if user_role.role is not None]
    return AdminUserSummaryResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        display_name=user.display_name,
        status=user.status,
        roles=role_codes,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
        research_task_count=research_task_count,
    )


def serialize_audit_log(log: AuditLog) -> AdminAuditLogResponse:
    actor = None
    if log.user is not None:
        actor = AdminAuditActorResponse(
            id=log.user.id,
            username=log.user.username,
            display_name=log.user.display_name,
        )

    return AdminAuditLogResponse(
        id=log.id,
        action_type=log.action_type,
        target_type=log.target_type,
        target_id=log.target_id,
        action_detail=log.action_detail,
        ip_address=log.ip_address,
        created_at=log.created_at,
        user=actor,
    )


def serialize_recent_task(task: ResearchTask) -> AdminRecentTaskResponse:
    return AdminRecentTaskResponse(
        id=task.id,
        task_no=task.task_no,
        object_type=task.object_type,
        object_name=task.object_name,
        task_title=task.task_title,
        status=task.status,
        current_stage=task.current_stage,
        progress_percent=task.progress_percent,
        created_at=task.created_at,
        selected_model_name=task.selected_model.display_name if task.selected_model is not None else None,
    )


@router.get("/overview", response_model=AdminOverviewResponse)
def get_admin_overview(
    _: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminOverviewResponse:
    running_statuses = [
        TaskStatus.COLLECTING.value,
        TaskStatus.PROCESSING.value,
        TaskStatus.ANALYZING.value,
        TaskStatus.REPORTING.value,
    ]

    total_users = db.scalar(select(func.count()).select_from(User)) or 0
    active_users = (
        db.scalar(
            select(func.count())
            .select_from(User)
            .where(User.status == UserStatus.ACTIVE.value)
        )
        or 0
    )
    admin_users = (
        db.scalar(
            select(func.count(func.distinct(UserRole.user_id)))
            .select_from(UserRole)
            .join(Role, Role.id == UserRole.role_id)
            .where(Role.role_code == "admin")
        )
        or 0
    )
    total_tasks = db.scalar(select(func.count()).select_from(ResearchTask)) or 0
    queued_tasks = (
        db.scalar(
            select(func.count())
            .select_from(ResearchTask)
            .where(ResearchTask.status == TaskStatus.QUEUED.value)
        )
        or 0
    )
    running_tasks = (
        db.scalar(
            select(func.count())
            .select_from(ResearchTask)
            .where(ResearchTask.status.in_(running_statuses))
        )
        or 0
    )
    completed_tasks = (
        db.scalar(
            select(func.count())
            .select_from(ResearchTask)
            .where(ResearchTask.status == TaskStatus.COMPLETED.value)
        )
        or 0
    )
    failed_tasks = (
        db.scalar(
            select(func.count())
            .select_from(ResearchTask)
            .where(ResearchTask.status == TaskStatus.FAILED.value)
        )
        or 0
    )
    enabled_models = (
        db.scalar(
            select(func.count())
            .select_from(ModelConfig)
            .where(ModelConfig.is_enabled.is_(True))
        )
        or 0
    )
    enabled_sources = (
        db.scalar(
            select(func.count())
            .select_from(SourceConfig)
            .where(SourceConfig.is_enabled.is_(True))
        )
        or 0
    )
    total_audit_logs = db.scalar(select(func.count()).select_from(AuditLog)) or 0

    recent_tasks = db.scalars(
        select(ResearchTask)
        .options(selectinload(ResearchTask.selected_model))
        .order_by(ResearchTask.created_at.desc(), ResearchTask.id.desc())
        .limit(6)
    ).all()
    recent_logs = db.scalars(
        select(AuditLog)
        .options(selectinload(AuditLog.user))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(8)
    ).all()

    return AdminOverviewResponse(
        metrics=AdminOverviewMetricsResponse(
            total_users=total_users,
            active_users=active_users,
            admin_users=admin_users,
            total_tasks=total_tasks,
            queued_tasks=queued_tasks,
            running_tasks=running_tasks,
            completed_tasks=completed_tasks,
            failed_tasks=failed_tasks,
            enabled_models=enabled_models,
            enabled_sources=enabled_sources,
            total_audit_logs=total_audit_logs,
        ),
        recent_tasks=[serialize_recent_task(task) for task in recent_tasks],
        recent_audit_logs=[serialize_audit_log(log) for log in recent_logs],
    )


@router.get("/models", response_model=AdminModelConfigListResponse)
def list_admin_models(
    keyword: str | None = Query(default=None, min_length=1, max_length=120),
    enabled_only: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigListResponse:
    conditions = []
    if enabled_only:
        conditions.append(ModelConfig.is_enabled.is_(True))
    if keyword is not None:
        like_keyword = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                ModelConfig.display_name.ilike(like_keyword),
                ModelConfig.model_name.ilike(like_keyword),
                ModelConfig.provider_code.ilike(like_keyword),
            )
        )

    total = db.scalar(select(func.count()).select_from(ModelConfig).where(*conditions)) or 0
    items = db.scalars(
        select(ModelConfig)
        .where(*conditions)
        .order_by(ModelConfig.updated_at.desc(), ModelConfig.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return AdminModelConfigListResponse(
        items=[serialize_model_config(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/models",
    response_model=AdminModelConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_admin_model(
    payload: AdminModelConfigUpsertRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigResponse:
    settings = get_settings()
    provider_code = normalize_provider_code(payload.provider_code)
    existing = db.scalar(
        select(ModelConfig).where(
            ModelConfig.provider_code == provider_code,
            ModelConfig.model_name == payload.model_name.strip(),
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="同一提供方下已存在该模型名称。",
        )

    model = ModelConfig(
        provider_code=provider_code,
        model_name=payload.model_name.strip(),
        display_name=payload.display_name.strip(),
        api_base_url=payload.api_base_url
        or default_base_url_for_provider(provider_code, settings),
        scene_type=payload.scene_type.strip() or "GENERAL",
        is_enabled=payload.is_enabled,
        is_default=payload.is_default,
        config_json=payload.config_json,
    )
    set_model_api_key(model, payload.api_key, settings)
    db.add(model)
    db.flush()
    ensure_single_default(db, model)
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="CREATE_MODEL_CONFIG",
        target_type="MODEL_CONFIG",
        target_id=str(model.id),
        action_detail=f"新增模型配置 {model.display_name} ({model.provider_code}/{model.model_name})。",
        request=request,
    )
    db.commit()
    db.refresh(model)
    return serialize_model_config(model)


@router.put("/models/{model_id}", response_model=AdminModelConfigResponse)
def update_admin_model(
    model_id: int,
    payload: AdminModelConfigUpsertRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigResponse:
    settings = get_settings()
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模型不存在。")

    provider_code = normalize_provider_code(payload.provider_code)
    duplicate = db.scalar(
        select(ModelConfig).where(
            ModelConfig.id != model_id,
            ModelConfig.provider_code == provider_code,
            ModelConfig.model_name == payload.model_name.strip(),
        )
    )
    if duplicate is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="同一提供方下已存在该模型名称。",
        )

    model.provider_code = provider_code
    model.model_name = payload.model_name.strip()
    model.display_name = payload.display_name.strip()
    model.api_base_url = payload.api_base_url or default_base_url_for_provider(provider_code, settings)
    model.scene_type = payload.scene_type.strip() or "GENERAL"
    model.is_enabled = payload.is_enabled
    model.is_default = payload.is_default
    model.config_json = payload.config_json
    set_model_api_key(model, payload.api_key, settings)
    db.flush()
    ensure_single_default(db, model)
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="UPDATE_MODEL_CONFIG",
        target_type="MODEL_CONFIG",
        target_id=str(model.id),
        action_detail=f"更新模型配置 {model.display_name}。",
        request=request,
    )
    db.commit()
    db.refresh(model)
    return serialize_model_config(model)


@router.patch("/models/{model_id}/status", response_model=AdminModelConfigResponse)
def update_admin_model_status(
    model_id: int,
    payload: AdminModelStatusRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigResponse:
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模型不存在。")
    model.is_enabled = payload.is_enabled
    if not model.is_enabled:
        model.is_default = False
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="UPDATE_MODEL_STATUS",
        target_type="MODEL_CONFIG",
        target_id=str(model.id),
        action_detail=f"{'启用' if model.is_enabled else '禁用'}模型 {model.display_name}。",
        request=request,
    )
    db.commit()
    db.refresh(model)
    return serialize_model_config(model)


@router.patch("/models/{model_id}/default", response_model=AdminModelConfigResponse)
def set_admin_model_default(
    model_id: int,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigResponse:
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模型不存在。")
    model.is_enabled = True
    model.is_default = True
    db.flush()
    ensure_single_default(db, model)
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="SET_DEFAULT_MODEL",
        target_type="MODEL_CONFIG",
        target_id=str(model.id),
        action_detail=f"设置默认模型 {model.display_name}。",
        request=request,
    )
    db.commit()
    db.refresh(model)
    return serialize_model_config(model)


@router.delete("/models/{model_id}", response_model=AdminModelConfigResponse)
def disable_admin_model(
    model_id: int,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminModelConfigResponse:
    model = db.get(ModelConfig, model_id)
    if model is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="模型不存在。")
    model.is_enabled = False
    model.is_default = False
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="DISABLE_MODEL_CONFIG",
        target_type="MODEL_CONFIG",
        target_id=str(model.id),
        action_detail=f"禁用模型配置 {model.display_name}。",
        request=request,
    )
    db.commit()
    db.refresh(model)
    return serialize_model_config(model)


@router.get("/sources", response_model=AdminSourceConfigListResponse)
def list_admin_sources(
    keyword: str | None = Query(default=None, min_length=1, max_length=120),
    object_type: str | None = Query(default=None, min_length=1, max_length=20),
    authority_level: str | None = Query(default=None, min_length=1, max_length=20),
    enabled_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminSourceConfigListResponse:
    conditions = []
    if enabled_only:
        conditions.append(SourceConfig.is_enabled.is_(True))
    if object_type:
        conditions.append(SourceConfig.object_type == object_type.strip().upper())
    if authority_level:
        conditions.append(SourceConfig.authority_level == authority_level.strip().upper())
    if keyword:
        like_keyword = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                SourceConfig.source_name.ilike(like_keyword),
                SourceConfig.source_code.ilike(like_keyword),
                SourceConfig.base_url.ilike(like_keyword),
            )
        )

    total = db.scalar(select(func.count()).select_from(SourceConfig).where(*conditions)) or 0
    items = db.scalars(
        select(SourceConfig)
        .where(*conditions)
        .order_by(
            SourceConfig.is_enabled.desc(),
            SourceConfig.object_type.asc(),
            SourceConfig.priority_weight.desc(),
            SourceConfig.id.asc(),
        )
        .offset(offset)
        .limit(limit)
    ).all()
    return AdminSourceConfigListResponse(
        items=[serialize_source_config(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.put("/sources/{source_id}", response_model=AdminSourceConfigResponse)
def update_admin_source(
    source_id: int,
    payload: AdminSourceConfigUpdateRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminSourceConfigResponse:
    source = db.get(SourceConfig, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在。")
    source.source_name = payload.source_name.strip()
    source.object_type = payload.object_type.strip().upper()
    source.source_type = payload.source_type.strip().upper()
    source.base_url = payload.base_url
    source.authority_level = payload.authority_level.strip().upper()
    source.priority_weight = payload.priority_weight
    source.is_enabled = payload.is_enabled
    source.strategy_json = payload.strategy_json
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="UPDATE_SOURCE_CONFIG",
        target_type="SOURCE_CONFIG",
        target_id=str(source.id),
        action_detail=f"更新信息源 {source.source_name}。",
        request=request,
    )
    db.commit()
    db.refresh(source)
    return serialize_source_config(source)


@router.patch("/sources/{source_id}/status", response_model=AdminSourceConfigResponse)
def update_admin_source_status(
    source_id: int,
    payload: AdminSourceStatusRequest,
    request: Request,
    current_user: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminSourceConfigResponse:
    source = db.get(SourceConfig, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="信息源不存在。")
    source.is_enabled = payload.is_enabled
    write_admin_audit_log(
        db,
        current_user=current_user,
        action_type="UPDATE_SOURCE_STATUS",
        target_type="SOURCE_CONFIG",
        target_id=str(source.id),
        action_detail=f"{'启用' if source.is_enabled else '禁用'}信息源 {source.source_name}。",
        request=request,
    )
    db.commit()
    db.refresh(source)
    return serialize_source_config(source)


@router.get("/users", response_model=AdminUserListResponse)
def list_admin_users(
    keyword: str | None = Query(default=None, min_length=1, max_length=255),
    status_filter: UserStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminUserListResponse:
    conditions = []
    if keyword is not None:
        like_keyword = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                User.username.ilike(like_keyword),
                User.email.ilike(like_keyword),
                User.display_name.ilike(like_keyword),
            )
        )
    if status_filter is not None:
        conditions.append(User.status == status_filter.value)

    total = db.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = db.scalars(
        select(User)
        .options(selectinload(User.user_roles).selectinload(UserRole.role))
        .where(*conditions)
        .order_by(User.created_at.desc(), User.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    task_count_map: dict[int, int] = {}
    if users:
        task_count_rows = db.execute(
            select(ResearchTask.user_id, func.count(ResearchTask.id))
            .where(ResearchTask.user_id.in_([user.id for user in users]))
            .group_by(ResearchTask.user_id)
        ).all()
        task_count_map = {user_id: count for user_id, count in task_count_rows}

    return AdminUserListResponse(
        items=[
            serialize_user(
                user,
                research_task_count=task_count_map.get(user.id, 0),
            )
            for user in users
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/audit-logs", response_model=AdminAuditLogListResponse)
def list_admin_audit_logs(
    keyword: str | None = Query(default=None, min_length=1, max_length=255),
    action_type: str | None = Query(default=None, min_length=1, max_length=100),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    _: CurrentUserContext = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminAuditLogListResponse:
    conditions = []
    if keyword is not None:
        like_keyword = f"%{keyword.strip()}%"
        conditions.append(
            or_(
                AuditLog.action_detail.ilike(like_keyword),
                AuditLog.target_id.ilike(like_keyword),
                AuditLog.target_type.ilike(like_keyword),
            )
        )
    if action_type is not None:
        conditions.append(AuditLog.action_type == action_type)

    total = db.scalar(select(func.count()).select_from(AuditLog).where(*conditions)) or 0
    items = db.scalars(
        select(AuditLog)
        .options(selectinload(AuditLog.user))
        .where(*conditions)
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()

    return AdminAuditLogListResponse(
        items=[serialize_audit_log(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
