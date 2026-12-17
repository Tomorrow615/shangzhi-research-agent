"""Offline integration replay. Rebuild calls from public, validated observations only."""
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from run import configure, initialize, ROOT


def replies(run):
    """Reconstruct the two public messages, excluding authentication and internal prompts."""
    tools = [step for step in run["events"] if step["name"] == "compare_metrics"]
    assert len(tools) == 1
    selection = {"name": "compare_metrics", "arguments": json.dumps({"source_ids": tools[0]["ids"]})}
    messages = [
        {"tool_calls": [{"type": "function", "id": "replay", "function": selection}]},
        {"content": json.dumps({"claims": run["claims"]})},
    ]
    for message in messages:
        yield BytesIO(json.dumps({"choices": [{"message": message}]}).encode())


def check(db):
    from fastapi import HTTPException
    from sqlalchemy import select
    from starlette.requests import Request
    from app.api.routes.research import (
        ask_research_report_question, create_research_task, load_task, serialize_task_detail,
    )
    from app.models import User
    from app.schemas.research import ResearchTaskCreateRequest, ResearchQuestionRequest
    from research_worker.runner import run_worker

    example = json.loads((ROOT / "examples/live_run.json").read_text(encoding="utf-8"))
    first, second = example["items"]
    ctx = SimpleNamespace(user=db.scalar(select(User).filter_by(username="demo")), role_codes=["user"])
    request = Request({"type": "http", "headers": []})

    def create(question, spec):
        task = create_research_task(ResearchTaskCreateRequest(
            object_type="COMPANY", object_name="Apple" if spec["source"] == "apple" else "工单示例",
            research_goal=question, evidence=spec,
        ), request, ctx, db)
        assert "_pending_input" not in task.task_params
        run_worker(worker_name="replay", once=True, max_tasks=1, poll_interval=1, stage_delay=0)
        db.expire_all()
        saved = load_task(db, task_id=task.id, current_user=ctx)
        assert saved.status == "COMPLETED", saved.error_message
        assert "_pending_input" not in saved.task_params
        return serialize_task_detail(saved)

    def verify(actual, expected):
        for field in ("mode", "claims", "calculations", "read_ids"):
            assert actual[field] == expected[field], field
        assert actual["usage"]["calls"] == 2

    quick = json.loads((ROOT / "examples/quick_run.json").read_text(encoding="utf-8"))
    latest, negative = quick["items"]
    messages = [*replies(first["run"]), *replies(second["run"]), *replies(latest["run"])]
    with patch("app.services.model_configs.urlopen", side_effect=messages) as http:
        task = create(first["question"], {"source": "apple", "online": True, "depth": "deep"})
        verify(task.latest_analysis_result.structured_payload["run"], first["run"])
        assert "SRC_004" in task.latest_report.markdown_content
        follow = ResearchQuestionRequest(question=second["question"])
        answer = ask_research_report_question(task.id, follow, ctx, db)
        verify(answer.run, second["run"])
        assert {c.source_id for c in answer.citations} == {"SRC_008", "SRC_001"}
        db.expire_all()
        saved = load_task(db, task_id=task.id, current_user=ctx)
        assert any((log.detail_data or {}).get("question") == follow.question for log in saved.task_stage_logs)

        no_match = ask_research_report_question(
            task.id, ResearchQuestionRequest(question="FY2026 员工人数是多少？"), ctx, db)
        assert no_match.run["reason"] == "no_match" and no_match.run["usage"]["calls"] == 0
        other = SimpleNamespace(user=SimpleNamespace(id=9999), role_codes=["user"])
        try:
            ask_research_report_question(task.id, follow, other, db)
        except HTTPException as exc:
            assert exc.status_code == 404
        else:
            raise AssertionError("A different user could read this task")

        for reserved in ("agent", "_pending_input"):
            try:
                create_research_task(ResearchTaskCreateRequest(
                    object_type="COMPANY", object_name="test", task_params={reserved: {}}
                ), request, ctx, db)
            except HTTPException as exc:
                assert exc.status_code == 400
            else:
                raise AssertionError("Internal field accepted")

        text = "公司名称：虚构示例。\n\n工单  处理时长 42 分钟。"
        local = create("工单处理时长？", {"source": "documents", "documents": [{"title": "试点", "text": text}]})
        assert local.materials[0].content_text == text
        assert "42 分钟" in local.latest_report.markdown_content
        assert local.latest_analysis_result.structured_payload["run"]["usage"]["calls"] == 0
        assert http.call_count == 4

        report = create(latest["question"], {"source": "apple", "online": True, "depth": "quick"})
        verify(report.latest_analysis_result.structured_payload["run"], latest["run"])
        assert "| 研发费用 |" in report.latest_report.markdown_content
        rejected = ask_research_report_question(
            report.id, ResearchQuestionRequest(question=negative["question"]), ctx, db)
        assert rejected.run["mode"] == negative["run"]["mode"] == "abstain"
        assert not rejected.run["usage"]["calls"]
        assert http.call_count == 6
    print("Replay passed: 3 reports, follow-ups, access control, abstention, verbatim document. No network.")


if __name__ == "__main__":
    os.environ["DEEPSEEK_API_KEY"] = "dummy-offline"
    with TemporaryDirectory() as temp:
        settings = configure(Path(temp), True)
        from app.db.session import SessionLocal, engine
        try:
            initialize(settings)
            with SessionLocal() as session:
                check(session)
        finally:
            engine.dispose()
