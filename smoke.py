"""Exercise the local offline server via HTTP. Adds five sample tasks."""
import json
import time
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

client = build_opener(ProxyHandler({}))


def call(path, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    data = json.dumps(payload).encode() if payload is not None else None
    request = Request("http://127.0.0.1:8000" + path, data=data, headers=headers)
    with client.open(request, timeout=10) as response:
        return json.load(response)


def login(account):
    return call("/auth/login", {"account": account, "password": account + "-local"})["access_token"]


def main():
    if call("/health/live")["environment"] != "offline":
        raise SystemExit("Requires the offline demo. No requests sent to a model.")
    assert call("/health/ready")["database"] == "ready"
    for port, path in [(5173, "/workspace"), (5174, "/login")]:
        with client.open(f"http://127.0.0.1:{port}{path}", timeout=5) as page:
            assert b'id="root"' in page.read()
    user = login("demo")
    admin = login("admin")
    for path in ("overview", "models", "sources", "users", "audit-logs"):
        call("/admin/" + path, token=admin)
    try:
        call("/admin/overview", token=user)
    except HTTPError as exc:
        assert exc.code == 403
    else:
        raise AssertionError("User can access admin overview")
    assert call("/chat/options", token=user)["default_model"] == "local:sample-rules"
    chat = call("/chat/completions", {"messages": [{"role": "user", "content": "有哪些风险？"}]}, user)
    assert chat["citations"][0]["source_id"] == "SRC_002"
    for kind, name in [("COMPANY", "星桥科技"), ("STOCK", "样例股票"), ("COMMODITY", "样例铜")]:
        model = call("/research/models?object_type=" + kind, token=user)["items"][0]
        task = call("/research/tasks", {
            "object_type": kind, "object_name": name, "selected_model_id": model["id"],
            "research_goal": "对比表现与风险", "task_params": {"report_type": "BRIEF" if kind == "STOCK" else "FULL"},
        }, user)
        base = f"/research/tasks/{task['id']}"
        for _ in range(60):
            status = call(base + "/status", token=user)
            if status["status"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.25)
        task = call(base, token=user)
        assert task["status"] == "COMPLETED", (task["status"], task["error_message"])
        assert task["progress_percent"] == 100 and len(task["materials"]) == 3
        assert task["latest_analysis_result"]["structured_payload"]["provider_code"] == "local"
        assert "SRC_002" in task["latest_report"]["markdown_content"]
        question = call(base + "/questions", {"question": "最主要的风险是什么？"}, user)
        assert [c["source_id"] for c in question["citations"]] == ["SRC_002"]
        unknown = call(base + "/questions", {"question": "SRC_999"}, user)
        assert not unknown["citations"]
        stages = list(dict.fromkeys(log["stage_code"] for log in task["stage_logs"]))
        assert stages == ["CREATED", "QUEUED", "COLLECTING", "ANALYZING", "REPORTING", "COMPLETED"], stages
        print(kind, task["id"], " -> ".join(stages))
    assert not call("/research/evidence", token=user)["online"]
    for source in ("apple", "documents"):
        spec = {"source": source}
        if source == "documents":
            spec["documents"] = [{"title": "试点", "text": "工单用时 42 分钟。"}]
        task = call("/research/tasks", {
            "object_type": "COMPANY", "object_name": "Apple" if source == "apple" else "试点",
            "research_goal": "FY2026 iPhone 和服务收入" if source == "apple" else "工单用时",
            "evidence": spec,
        }, user)
        assert "_pending_input" not in task["task_params"]
        base = f"/research/tasks/{task['id']}"
        for _ in range(60):
            status = call(base + "/status", token=user)
            if status["status"] in ("COMPLETED", "FAILED"):
                break
            time.sleep(0.25)
        assert status["status"] == "COMPLETED", status["error_message"]
        run = status["latest_analysis_result"]["structured_payload"]["run"]
        assert run["mode"] == "local" and run["usage"]["calls"] == 0
        if source == "apple":
            assert set(run["read_ids"]) == {"SRC_003", "SRC_004"}
            assert "21.24%" in status["latest_report"]["markdown_content"]
            follow = call(base + "/questions", {"question": "FY2026 员工人数是多少？"}, user)
            assert follow["run"]["reason"] == "no_match"
        else:
            assert "42 分钟" in run["claims"][0]["text"]
        print(source, task["id"], run["mode"], run["read_ids"])
    print("Offline smoke test passed")


if __name__ == "__main__":
    main()
