"""Start both React builds, FastAPI and one worker on loopback only."""
import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
API = SRC / "backend-api"
LOCAL = ROOT / ".local"
STOP = LOCAL / "stop.request"
HOST = "127.0.0.1"
FRONTS = {5173: SRC / "frontend-user", 5174: SRC / "frontend-admin"}


def prepare():
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        subprocess.run([sys.executable, "-m", "venv", str(ROOT / ".venv")], check=True)
    subprocess.run([python, "-m", "pip", "install", "-r", API / "requirements.txt"], check=True)
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm:
        raise SystemExit("Install Node.js with npm first.")
    for folder in FRONTS.values():
        subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=folder, check=True)
        subprocess.run([npm, "run", "build"], cwd=folder, check=True)


def configure(folder, deepseek):
    folder.mkdir(exist_ok=True, parents=True)
    mode = "deepseek" if deepseek else "offline"
    secret = folder / (mode + ".secret")
    if not secret.exists():
        secret.write_text(secrets.token_urlsafe(48), encoding="ascii")
    os.environ.update(
        LOCAL_DB=str(folder / (mode + ".sqlite3")), LOCAL_DEEPSEEK=str(deepseek),
        APP_ENV=mode, JWT_SECRET=secret.read_text(encoding="ascii"),
        GEMINI_GOOGLE_SEARCH_ENABLED="false", FREE_WEB_SEARCH_ENABLED="false",
    )
    sys.path[:0] = [str(API), str(SRC / "backend-worker")]
    from app.core.config import get_settings
    settings = get_settings()
    if deepseek and not (settings.deepseek_api_key or "").strip():
        raise SystemExit("Set DEEPSEEK_API_KEY in src/.env.local first.")
    return settings


def initialize(settings):
    from sqlalchemy import select
    from app.core.security import hash_password
    from app.db.base import Base
    from app.db.session import engine, SessionLocal
    from app.models import ModelConfig, Role, SourceConfig, User, UserRole, ResearchTask
    from app.services.local_demo import LABELS
    from research_worker.runner import mark_task_failed

    assert engine.dialect.name == "sqlite"
    Base.metadata.create_all(engine)
    with SessionLocal.begin() as db:
        for username, code, name in (("demo", "user", "演示用户"), ("admin", "admin", "管理员")):
            if db.scalar(select(User).filter_by(username=username)) is None:
                user = User(username=username, display_name=name, email=username + "@example.test",
                            password_hash=hash_password(username + "-local"))
                role = Role(role_code=code, role_name=name)
                db.add(UserRole(user=user, role=role))

        model = db.scalar(select(ModelConfig))
        if model is None:
            model = ModelConfig(is_default=True, is_enabled=True)
            db.add(model)
        if settings.local_deepseek:
            model.provider_code = "openai-compatible"
            model.model_name = settings.deepseek_model_name
            model.api_base_url = settings.deepseek_base_url
            is_deepseek = "deepseek.com" in (model.api_base_url or "")
            model.display_name = (
                f"DeepSeek · {model.model_name}" if is_deepseek else f"OpenAI 兼容 · {model.model_name}"
            )
            model.config_json = {"max_output_tokens": 3072}
        else:
            model.provider_code = "local"
            model.model_name = "sample-rules"
            model.display_name = "离线规则 · 虚构样例"

        model.config_json = {**(model.config_json or {}), "managed_locally": True}
        for kind, label in LABELS.items():
            source_code = f"sample_{kind.lower()}"
            if db.scalar(select(SourceConfig).filter_by(source_code=source_code)) is None:
                db.add(SourceConfig(source_code=source_code, source_name=f"{label}模拟材料",
                                    object_type=kind, source_type="MANUAL"))
        interrupted = db.scalars(select(ResearchTask.id).where(
            ResearchTask.status.in_(["COLLECTING", "ANALYZING", "REPORTING"])
        )).all()
    for task_id in interrupted:
        mark_task_failed(task_id, "local", RuntimeError("上次运行被中断，请重新创建任务。"))


class Frontend(SimpleHTTPRequestHandler):
    def send_head(self):
        if not urlsplit(self.path).path.startswith("/assets/"):
            self.path = "/index.html"
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404)

    def log_message(self, *args):
        pass


def watch_stop(server):
    while not server.should_exit:
        if STOP.exists():
            server.should_exit = True
            return
        time.sleep(0.5)


def serve(deepseek):
    import uvicorn
    settings = configure(LOCAL, deepseek)
    from app.main import app
    from research_worker.runner import run_worker

    servers = []
    running = []
    try:
        for port, folder in FRONTS.items():
            dist = folder / "dist"
            if not (dist / "index.html").exists():
                raise SystemExit("Run python run.py --setup first.")
            servers.append(ThreadingHTTPServer((HOST, port), partial(Frontend, directory=str(dist))))
        STOP.unlink(missing_ok=True)
        initialize(settings)
        for server in servers:
            Thread(target=server.serve_forever, daemon=True).start()
            running.append(server)
        Thread(target=run_worker, daemon=True, kwargs=dict(
            worker_name="local", once=False, max_tasks=None, poll_interval=1, stage_delay=0.5
        )).start()
        print(f"Mode: {settings.app_env} | Local evidence workspace | Ctrl+C to stop")
        print("User  http://127.0.0.1:5173   demo / demo-local")
        print("Admin http://127.0.0.1:5174   admin / admin-local")
        api = uvicorn.Server(uvicorn.Config(app, host=HOST, port=8000))
        Thread(target=watch_stop, args=(api,), daemon=True).start()
        api.run()
    finally:
        for server in running:
            server.shutdown()
        for server in servers:
            server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--setup", action="store_true", help="Install dependencies and build both UIs")
    parser.add_argument("--stop", action="store_true", help="Ask the local instance to exit")
    parser.add_argument("--deepseek", action="store_true", help="Enable optional DeepSeek tools and classic chat")
    args = parser.parse_args()
    if args.stop:
        if LOCAL.exists():
            STOP.touch()
    elif args.setup:
        prepare()
    else:
        serve(args.deepseek)
