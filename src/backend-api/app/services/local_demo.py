"""Deterministic evidence for the laptop demo. Never fetch external data here."""
import re
from dataclasses import replace
from types import SimpleNamespace

from app.services.ai_research import AnalysisOutput, build_markdown_from_payload
from app.services.business_sources import (
    CollectedResearchMaterials, apply_authority_strategy, apply_source_config_metadata,
    build_material_payload, deduplicate_materials, rank_materials, reindex_materials,
)

LABELS = {"COMPANY": "公司", "STOCK": "股票", "COMMODITY": "商品"}
SAMPLES = {
    "COMPANY": (
        "样例企业季度收入从 100 万增至 112 万，同比增长 12%。",
        "同期应收账款由 20 万增至 35 万，增速超过收入，需要核对账龄及回款。",
        "续约率从 80% 升至 85%，可按客户分组核对增长能否持续。",
    ),
    "STOCK": (
        "样例区间收盘价从 10 元升至 10.5 元，区间涨幅 5%。",
        "区间高点为 12 元，期末较高点回落 12.5%，只看首尾价格会遗漏波动。",
        "日均成交量从 10 万股升至 13 万股，可进一步核对放量集中在哪些交易日。",
    ),
    "COMMODITY": (
        "样例现货价格从每吨 500 元升至 525 元，涨幅 5%。",
        "同期库存由 100 吨增至 120 吨，价格上涨未必来自终端需求增长。",
        "运输周期由 8 天缩短至 6 天，可核对到货节奏对库存的影响。",
    ),
}
TOPICS = ("表现", "风险", "机会")


def sample_materials(kind, name, days, strategy, authority, configs):
    source_name = f"{LABELS[kind]}模拟材料"
    if configs is not None and not any(c.source_name == source_name and c.is_enabled for c in configs):
        raise RuntimeError(f"{source_name}已停用，请在管理端启用后新建任务。")
    rows = [
        build_material_payload(
            title=f"模拟{topic} · {name}", summary=sentence, content_text=sentence,
            source_name=source_name, source_url=None, source_type="MANUAL",
            authority_level="MEDIUM", published_at=None, relevance_score=95-i,
            dedup_key=f"sample-{kind}-{i}",
        )
        for i, (topic, sentence) in enumerate(zip(TOPICS, SAMPLES[kind]))
    ]
    rows = apply_source_config_metadata(rows, configs)
    rows = apply_authority_strategy(rows, authority)
    rows = reindex_materials(rank_materials(deduplicate_materials(rows), source_strategy=strategy))
    if not rows:
        raise RuntimeError("当前策略未选中任何样例，请检查来源配置。")
    return CollectedResearchMaterials(
        object_type=kind, object_name=name, display_name=name, symbol=None, lookback_days=days,
        materials=rows, collection_mode="LOCAL_SAMPLE",
        warnings=["数据为固定虚构样例，与输入对象及时间范围无关。"],
    )


def sample_analysis(task, reason="离线规则生成"):
    rows = sorted(task.materials, key=lambda item: item.topic_tag)
    def facts(topic):
        return [f"{m.summary} [{m.topic_tag}]" for m in rows if m.title.startswith("模拟" + topic)]

    summary = f"【{reason}】{task.object_name} 仅为演示标签，数字均为虚构样例，不代表实际情况。"
    fields = dict(
        summary=summary, key_findings=facts("表现"), risks=facts("风险"), opportunities=facts("机会"),
        conclusion="现有样例只能演示分析流程。请核对原始记录、时间口径和独立来源后再作判断。",
    )
    markdown = build_markdown_from_payload(
        title=f"{task.object_name} · 模拟调研报告", **fields,
        reference_lines=[f"[{m.topic_tag}] {m.title}" for m in rows],
    )
    return AnalysisOutput(
        **fields, report_markdown=markdown, model_name="sample-rules", provider_code="local",
        used_fallback=True, raw_response_text=None, grounded_sources=[],
    )


def label_model_report(analysis, task):
    refs = set(re.findall(r"\[((?:SRC|WEB)_\d+)\]", analysis.report_markdown))
    if analysis.used_fallback:
        reason = "模型输出未通过质量检查" if analysis.raw_response_text else "模型请求失败"
        return sample_analysis(task, f"{reason}，使用样例模板")
    if not refs or not refs.issubset({m.topic_tag for m in task.materials}):
        return sample_analysis(task, "引用校验未通过，使用样例模板")
    notice = "【DeepSeek · 虚构样例】未查询实时数据，数字与输入对象无关。"
    return replace(analysis, summary=notice + analysis.summary,
                   report_markdown=notice + "\n\n" + analysis.report_markdown)


def sample_answer(question, materials, selected_text=None):
    query = question + " " + (selected_text or "")
    ids = set(re.findall(r"SRC_\d{3}", query.upper()))
    if ids:
        matches = [m for m in materials if m.topic_tag in ids]
    else:
        topics = [topic for topic, keys in zip(TOPICS, (
            ("表现", "走势", "涨幅", "收入", "价格", "增长"),
            ("风险", "库存", "回款", "应收", "波动", "回落"),
            ("机会", "核对", "续约", "运输", "成交量"),
        )) if any(k in query for k in keys)]
        matches = [m for m in materials if any(m.title.startswith("模拟" + t) for t in topics)]
        if not topics and any(k in query for k in ("总结", "概括", "依据", "来源", "摘要")):
            matches = materials
    if not matches:
        return "离线样例中没有匹配依据。可以询问“主要风险是什么？”或输入 SRC_001。", []
    lines = [f"- {m.summary} [{m.topic_tag}]" for m in matches]
    return "离线检索 · 以下仅为虚构样例\n\n" + "\n".join(lines), matches


def sample_chat(question, mode, object_type, include_citations):
    from app.services.chat_orchestrator import OrchestratedChatResult, build_citations

    kind = object_type or "STOCK"
    rows = sample_materials(kind, LABELS[kind], 30, None, None, None).materials
    reply, cited = sample_answer(question, [SimpleNamespace(**row) for row in rows])
    return OrchestratedChatResult(
        reply=reply, model="sample-rules", provider="local", answer_mode=mode,
        grounding_status="LOCAL_SAMPLE",
        citations=build_citations([vars(item) for item in cited]) if include_citations else [],
        used_source_codes=[f"sample_{kind.lower()}"] if cited else [],
        note="本地关键词匹配，未调用大模型。",
    )
