"""Offline integration check with a fresh DB and a simulated DeepSeek transport."""
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from run import configure, initialize


def response(message):
    return BytesIO(json.dumps({"choices": [{"message": message}]}).encode())


def check(db):
    from sqlalchemy import select
    from starlette.requests import Request
    from app.api.routes.research import create_research_task, ask_research_report_question, load_task
    from app.api.routes.chat import create_chat_completion
    from app.schemas.chat import ChatCompletionRequest
    from app.schemas.research import ResearchTaskCreateRequest, ResearchQuestionRequest
    from app.models import User
    from research_worker.runner import run_worker

    report = {
        "summary": "收入增加 [SRC_001]", "key_findings": ["增长 [SRC_001]"],
        "risks": ["回款 [SRC_002]"], "opportunities": ["续约 [SRC_003]"], "conclusion": "注意回款 [SRC_002]",
    }
    tool = {"type": "function", "id": "lookup1", "function": {
        "name": "read_materials", "arguments": json.dumps({"source_ids": ["SRC_002"]}),
    }}
    replies = [
        response({"content": json.dumps(report)}), response({"tool_calls": [tool]}),
        response({"content": "注意回款 [SRC_002]"}), response({"content": "你好"}),
    ]
    with patch("app.services.model_configs.urlopen", side_effect=replies) as http:
        ctx = SimpleNamespace(user=db.scalar(select(User).filter_by(username="demo")), role_codes=["user"])
        task = create_research_task(
            ResearchTaskCreateRequest(object_type="COMPANY", object_name="星桥"),
            Request({"type": "http", "headers": []}), ctx, db,
        )
        run_worker(worker_name="mock", once=True, max_tasks=1, poll_interval=1, stage_delay=0)
        db.expire_all()
        saved = load_task(db, task_id=task.id, current_user=ctx)
        assert saved.status == "COMPLETED" and "DeepSeek" in saved.result_summary
        answer = ask_research_report_question(task.id, ResearchQuestionRequest(question="风险"), ctx, db)
        assert answer.citations[0].source_id == "SRC_002"
        chat = create_chat_completion(ChatCompletionRequest(messages=[dict(role="user", content="问候")]), ctx, db)
        assert "你好" in chat.reply and http.call_count == 4
        print("Mock DeepSeek flow passed")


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
