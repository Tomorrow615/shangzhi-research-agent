from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from app.core.config import Settings
from app.models import Material, ModelConfig, Report
from app.services.model_configs import call_model_text, normalize_provider_code


CITATION_PATTERN = re.compile(r"\[(SRC_\d{3}|WEB_\d{3})\]")


@dataclass(frozen=True)
class ReportQuestionCitation:
    source_id: str
    title: str
    source_name: str
    source_url: str | None
    authority_level: str


@dataclass(frozen=True)
class ReportQuestionAnswer:
    answer: str
    model: str
    provider: str
    citations: list[ReportQuestionCitation]


def build_material_context(materials: list[Material]) -> str:
    blocks: list[str] = []
    for item in materials[:18]:
        source_id = item.topic_tag or f"SRC_{item.id:03d}"
        blocks.append(
            "\n".join(
                [
                    f"[{source_id}] {item.title}",
                    f"source_name: {item.source_name}",
                    f"authority_level: {item.authority_level}",
                    f"source_url: {item.source_url or 'unknown'}",
                    f"summary: {item.summary or 'N/A'}",
                    f"content: {(item.content_text or '')[:1200] or 'N/A'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def select_citations(answer: str, materials: list[Material]) -> list[ReportQuestionCitation]:
    cited_ids = []
    for match in CITATION_PATTERN.finditer(answer):
        source_id = match.group(1)
        if source_id not in cited_ids:
            cited_ids.append(source_id)
    if not cited_ids:
        cited_ids = [item.topic_tag for item in materials[:3] if item.topic_tag]
    material_by_tag = {item.topic_tag: item for item in materials if item.topic_tag}
    result: list[ReportQuestionCitation] = []
    for source_id in cited_ids:
        item = material_by_tag.get(source_id)
        if item is None:
            continue
        result.append(
            ReportQuestionCitation(
                source_id=source_id,
                title=item.title,
                source_name=item.source_name,
                source_url=item.source_url,
                authority_level=item.authority_level,
            )
        )
    return result


def answer_report_question(
    *,
    settings: Settings,
    model: ModelConfig,
    report: Report,
    materials: list[Material],
    question: str,
    selected_text: str | None = None,
) -> ReportQuestionAnswer:
    if model.provider_code == "local":
        from app.services.local_demo import sample_answer

        answer, cited = sample_answer(question, materials, selected_text)
        return ReportQuestionAnswer(
            answer=answer, model=model.model_name, provider="local",
            citations=select_citations(answer, cited),
        )

    if getattr(settings, "local_deepseek", False):
        from app.services.evidence_tool import ask_with_evidence

        answer, cited = ask_with_evidence(settings, model, report, materials, question, selected_text)
        return ReportQuestionAnswer(
            answer=answer, model=model.model_name, provider=model.provider_code,
            citations=select_citations(answer, cited),
        )

    report_markdown = report.markdown_content or ""
    material_context = build_material_context(materials)
    selected_text_block = selected_text.strip() if selected_text and selected_text.strip() else "未指定段落"
    prompt = f"""
请基于“当前报告”和“已采集材料”回答用户追问。不得编造材料以外的事实。

回答要求：
1. 使用中文回答。
2. 直接给出 2-4 条要点，每条尽量包含一个明确判断 + 依据来源编号，例如 [SRC_001]。
3. 优先引用官方、交易所、公司官网、行情接口等高权威材料；DeepSeek 搜索线索只作为补充来源。
4. 不要反复使用“可能、待核验、不确定”等描述；如材料不足，只在末尾用一句话说明“当前材料不足，仅供参考”。
5. 回答要简洁、有演示感，避免泛泛而谈，禁止写成投资建议。

用户选中段落：
{selected_text_block}

用户问题：
{question.strip()}

当前报告：
{report_markdown[:8000]}

已采集材料：
{material_context}
""".strip()
    system_instruction = "You are a report QA assistant. Use only provided report and materials."
    answer = call_model_text(
        settings=settings,
        model=model,
        prompt=prompt,
        system_instruction=system_instruction,
        temperature=0.2,
        max_tokens=2048,
    )
    return ReportQuestionAnswer(
        answer=answer,
        model=model.model_name,
        provider=normalize_provider_code(model.provider_code),
        citations=select_citations(answer, materials),
    )
