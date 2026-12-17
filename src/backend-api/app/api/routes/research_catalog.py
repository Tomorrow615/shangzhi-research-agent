from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps.auth import CurrentUserContext, get_current_user
from app.db.session import get_db
from app.agent.corpus import extract_pdf_text, public_catalog
from app.agent.security import scan_untrusted_text
from app.core.config import get_settings
from app.models import ModelConfig
from app.models.enums import ObjectType, SceneType
from app.schemas.research import (
    ResearchModelOptionListResponse,
    ResearchModelOptionResponse,
)

router = APIRouter(prefix="/research", tags=["research"])


OBJECT_TYPE_TO_SCENE = {
    ObjectType.COMPANY: SceneType.COMPANY_RESEARCH.value,
    ObjectType.STOCK: SceneType.STOCK_RESEARCH.value,
    ObjectType.COMMODITY: SceneType.COMMODITY_RESEARCH.value,
}


@router.get("/evidence")
def get_evidence_catalog(_: CurrentUserContext = Depends(get_current_user)):
    settings = get_settings()
    capabilities = {
        "sec_live": True,
        "cn_market_live": True,
        "fred_macro": bool(str(settings.fred_api_key or "").strip()),
        "authoritative_search": bool(str(settings.tavily_api_key or "").strip()),
        "bocha_configured": bool(str(settings.bocha_api_key or "").strip()),
    }
    return {
        **public_catalog(),
        "online": bool(settings.local_db and settings.local_deepseek),
        "model": settings.deepseek_model_name if settings.local_deepseek else None,
        "capabilities": capabilities,
    }


@router.post("/parse-file")
async def parse_uploaded_file(
    file: UploadFile = File(...),
    _: CurrentUserContext = Depends(get_current_user),
):
    filename = (file.filename or "untitled.txt").strip()
    lower_name = filename.lower()
    if not lower_name.endswith((".pdf", ".md", ".txt")):
        raise HTTPException(status_code=400, detail="仅支持 PDF、Markdown (.md) 或 TXT (.txt) 文件。")

    raw = await file.read()
    if lower_name.endswith(".pdf"):
        if len(raw) > 5 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="单个 PDF 文件不能超过 5 MB。")
        try:
            parsed = extract_pdf_text(raw, filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        if len(raw) > 200 * 1024:
            raise HTTPException(status_code=400, detail="单个文本文件不能超过 200 KB。")
        try:
            text = raw.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            raise HTTPException(status_code=400, detail="无法解码文本文件，请使用 UTF-8 编码保存后上传。") from exc
        if not text or "\0" in text:
            raise HTTPException(status_code=400, detail="文件内容为空或包含非法二进制字符。")
        truncated = len(text) > 24000
        if truncated:
            text = text[:24000].rstrip()
        parsed = {
            "title": filename[:120],
            "text": text,
            "page_count": None,
            "extracted_pages": None,
            "char_count": len(text),
            "truncated": truncated,
        }

    alerts = scan_untrusted_text(parsed["text"])
    return {**parsed, "security_alerts": alerts}


def serialize_model_option(model: ModelConfig) -> ResearchModelOptionResponse:
    return ResearchModelOptionResponse(
        id=model.id,
        provider_code=model.provider_code,
        model_name=model.model_name,
        display_name=model.display_name,
        scene_type=model.scene_type,
        is_default=model.is_default,
    )


@router.get("/models", response_model=ResearchModelOptionListResponse)
def list_research_models(
    object_type: ObjectType | None = Query(default=None),
    _: CurrentUserContext = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResearchModelOptionListResponse:
    statement = select(ModelConfig).where(
        ModelConfig.is_enabled.is_(True),
    )

    if object_type is not None:
        scene_type = OBJECT_TYPE_TO_SCENE[object_type]
        statement = statement.where(
            ModelConfig.scene_type.in_([SceneType.GENERAL.value, scene_type])
        )

    items = db.scalars(
        statement.order_by(
            ModelConfig.is_default.desc(),
            ModelConfig.updated_at.desc(),
            ModelConfig.id.desc(),
        )
    ).all()

    return ResearchModelOptionListResponse(
        items=[serialize_model_option(item) for item in items],
        total=len(items),
    )
