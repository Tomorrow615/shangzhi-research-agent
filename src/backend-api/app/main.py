from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import get_settings
from app.core.logging import configure_logging


configure_logging()
settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.is_debug,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def protect_local_configuration(request: Request, call_next):
    if (settings.local_db and request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.url.path.startswith("/admin/models")):
        return JSONResponse({"detail": "本地演示模型由启动参数管理，不能在网页修改。"}, status_code=403)
    return await call_next(request)


app.include_router(api_router)


@app.get("/", tags=["system"])
def root() -> dict[str, str]:
    return {
        "message": f"{settings.app_name} is running",
        "environment": settings.app_env,
    }
