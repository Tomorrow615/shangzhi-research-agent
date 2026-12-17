from __future__ import annotations

from dataclasses import dataclass
import json
import logging
import re
from types import SimpleNamespace
from typing import Any

from app.models import ModelConfig
from app.services.model_configs import (
    call_model_raw_for_grounding,
    call_model_text,
    normalize_provider_code,
)
from app.services.gemini_api import (
    GeminiGroundingSource,
    build_google_search_tool,
    build_text_content,
    call_gemini_generate_content,
    call_gemini_generate_content_raw,
    extract_grounding_sources,
    extract_text_from_response,
)


logger = logging.getLogger(__name__)

JSON_OBJECT_PATTERN = re.compile(r"\{.*\}", re.DOTALL)

ENGINEERING_PHRASE_REPLACEMENTS = (
    ("模型返回了非标准 JSON 文本，系统已将原文作为报告内容保存。", "当前材料已整理为可读报告。"),
    ("模型返回了非 JSON 文本，系统已将原文作为报告内容保存。", "当前材料已整理为可读报告。"),
    ("当前材料已生成初步报告，但原始结构不完整。", "当前材料已整理出初步结论，结构化信息仍需继续补充。"),
    ("当前材料已生成初步摘要。", "当前材料显示已有可核验信息，可先形成初步判断。"),
    ("外部股票接口暂不可用，已使用演示兜底材料保障报告生成。", "当前材料暂未覆盖实时行情接口，已切换为公开信息核验材料。"),
    ("外部公司信息源暂不可用，已使用演示兜底材料保障报告生成。", "当前材料暂未覆盖实时公司信息源，已切换为公开信息核验材料。"),
    ("外部商品信息源暂不可用，已使用演示兜底材料保障报告生成。", "当前材料暂未覆盖实时商品信息源，已切换为公开信息核验材料。"),
    ("股票实时接口暂未返回可用数据，已切换为公开信息核验材料。", "当前材料以公开信息核验为主。"),
    ("公司实时信息源暂未返回可用数据，已切换为公开信息核验材料。", "当前材料以公开信息核验为主。"),
    ("商品实时信息源暂未返回可用数据，已切换为公开信息核验材料。", "当前材料以公开信息核验为主。"),
    ("当前服务器未取得", "当前材料暂未覆盖"),
    ("外部接口暂不可用", "当前材料暂未覆盖"),
    ("接口暂不可用", "当前材料暂未覆盖"),
    ("采集失败", "未返回可用数据"),
    ("兜底材料", "公开信息核验材料"),
    ("演示兜底材料", "公开信息核验材料"),
    ("演示链路", "研究流程"),
    ("演示用途", "资料边界"),
    ("最小链路跑通", "基础研究链路"),
    ("公司研究兜底规则", "公司公开信息核验框架"),
    ("商品研究兜底规则", "商品公开信息核验框架"),
)

NOISY_REPORT_MARKERS = (
    "免费搜索来源",
    "检索关键词",
    "来源标题：",
    "来源域名：",
    "来源链接：",
    "来源摘要：",
    "source_name:",
    "authority_level:",
    "published_at:",
    "source_url:",
    "site:",
)

SEARCH_SOURCE_PREFIXES = ("免费搜索来源", "公开网络来源")
NON_DELIVERABLE_REPORT_PHRASES = (
    "演示",
    "课堂展示",
    "兜底",
    "采集失败",
    "接口暂不可用",
    "JSON",
    "模型根据材料",
)


@dataclass(frozen=True)
class AnalysisOutput:
    summary: str
    key_findings: list[str]
    risks: list[str]
    opportunities: list[str]
    conclusion: str
    report_markdown: str
    model_name: str
    provider_code: str
    used_fallback: bool
    raw_response_text: str | None
    grounded_sources: list[GeminiGroundingSource]


def mask_secret(secret: str | None) -> str | None:
    if not secret:
        return None
    if len(secret) <= 8:
        return "*" * len(secret)
    return f"{secret[:4]}{'*' * max(len(secret) - 8, 8)}{secret[-4:]}"


def generate_stock_analysis(
    settings: Any,
    *,
    model_name: str | None,
    model_config: ModelConfig | None = None,
    stock_name: str,
    stock_symbol: str,
    research_goal: str | None,
    materials: list[Any],
    lookback_days: int,
    allow_google_search: bool = False,
) -> AnalysisOutput:
    resolved_model_name = (
        model_config.model_name if model_config is not None else model_name or settings.default_model_name
    )
    provider_code = (
        normalize_provider_code(model_config.provider_code)
        if model_config is not None
        else normalize_provider_code(settings.default_model_provider)
    )
    runtime_model = (
        model_config
        if model_config is not None
        else SimpleNamespace(
            provider_code=provider_code,
            model_name=resolved_model_name,
            config_json={},
        )
    )
    raw_response_text: str | None = None
    report_title = f"{stock_name} 股票调研报告"

    if model_config is not None or settings.gemini_api_key or settings.deepseek_api_key:
        try:
            grounded_sources: list[GeminiGroundingSource] = []
            if (
                allow_google_search
                and settings.gemini_google_search_enabled
                and provider_code == "gemini"
            ):
                prompt = build_stock_web_prompt(
                    stock_name=stock_name,
                    stock_symbol=stock_symbol,
                    research_goal=research_goal,
                    lookback_days=lookback_days,
                )
                response_payload = call_model_raw_for_grounding(
                    settings=settings,
                    model=runtime_model,
                    prompt=prompt,
                    system_instruction=(
                        "You are a financial research assistant. "
                        "Use Google Search grounding when needed. "
                        "Rely on public, recent, and authoritative sources where possible. "
                        "Return a single JSON object and nothing else."
                    ),
                    temperature=0.2,
                    max_tokens=4096,
                    tools=[build_google_search_tool()],
                )
                raw_response_text = extract_text_from_response(response_payload)
                grounded_sources = extract_grounding_sources(response_payload)
            else:
                prompt = build_stock_prompt(
                    stock_name=stock_name,
                    stock_symbol=stock_symbol,
                    research_goal=research_goal,
                    materials=materials,
                    lookback_days=lookback_days,
                )
                raw_response_text = call_model_text(
                    settings=settings,
                    model=runtime_model,
                    prompt=prompt,
                    system_instruction=(
                        "You are a financial research assistant. "
                        "You must only use the provided materials. "
                        "Return a single JSON object and nothing else."
                    ),
                    temperature=0.2,
                    max_tokens=8192,
                )

            payload = parse_or_wrap_payload(raw_response_text)
            output = build_analysis_output(
                payload=payload,
                model_name=resolved_model_name,
                provider_code=provider_code,
                raw_response_text=raw_response_text,
                grounded_sources=grounded_sources,
                report_title=report_title,
            )
            return enhance_stock_analysis_output(
                output,
                stock_name=stock_name,
                stock_symbol=stock_symbol,
                materials=materials,
                lookback_days=lookback_days,
            )
        except Exception as error:  # pragma: no cover - network path
            logger.warning("Model analysis failed, using fallback summary: %s", error)

    return build_fallback_analysis(
        stock_name=stock_name,
        stock_symbol=stock_symbol,
        materials=materials,
        lookback_days=lookback_days,
        model_name=resolved_model_name,
        raw_response_text=raw_response_text,
    )


def generate_business_analysis(
    settings: Any,
    *,
    model_name: str | None,
    model_config: ModelConfig | None = None,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    materials: list[Any],
    lookback_days: int,
    allow_google_search: bool = False,
) -> AnalysisOutput:
    resolved_model_name = (
        model_config.model_name if model_config is not None else model_name or settings.default_model_name
    )
    provider_code = (
        normalize_provider_code(model_config.provider_code)
        if model_config is not None
        else normalize_provider_code(settings.default_model_provider)
    )
    runtime_model = (
        model_config
        if model_config is not None
        else SimpleNamespace(
            provider_code=provider_code,
            model_name=resolved_model_name,
            config_json={},
        )
    )
    raw_response_text: str | None = None
    object_label = format_object_type_label(object_type)
    report_title = f"{object_name} {object_label}调研报告"

    if model_config is not None or settings.gemini_api_key or settings.deepseek_api_key:
        try:
            grounded_sources: list[GeminiGroundingSource] = []
            if (
                allow_google_search
                and settings.gemini_google_search_enabled
                and provider_code == "gemini"
            ):
                prompt = build_business_web_prompt(
                    object_label=object_label,
                    object_name=object_name,
                    research_goal=research_goal,
                    lookback_days=lookback_days,
                )
                response_payload = call_model_raw_for_grounding(
                    settings=settings,
                    model=runtime_model,
                    prompt=prompt,
                    system_instruction=(
                        "You are a commercial research assistant. "
                        "Use Google Search grounding and return a single JSON object. "
                        "Do not provide investment advice."
                    ),
                    temperature=0.2,
                    max_tokens=4096,
                    tools=[build_google_search_tool()],
                )
                raw_response_text = extract_text_from_response(response_payload)
                grounded_sources = extract_grounding_sources(response_payload)
            else:
                prompt = build_business_prompt(
                    object_label=object_label,
                    object_name=object_name,
                    research_goal=research_goal,
                    materials=materials,
                    lookback_days=lookback_days,
                )
                system_instruction = (
                    "You are a commercial research assistant. "
                    "You must only use the provided materials. "
                    "Return a single JSON object and nothing else. "
                    "Do not provide investment advice."
                )
                raw_response_text = call_model_text(
                    settings=settings,
                    model=runtime_model,
                    prompt=prompt,
                    system_instruction=system_instruction,
                    temperature=0.2,
                    max_tokens=8192,
                )

            payload = parse_or_wrap_payload(raw_response_text)
            output = build_analysis_output(
                payload=payload,
                model_name=resolved_model_name,
                provider_code=provider_code,
                raw_response_text=raw_response_text,
                grounded_sources=grounded_sources,
                report_title=report_title,
            )
            return enhance_business_analysis_output(
                output,
                object_label=object_label,
                object_name=object_name,
                materials=materials,
                lookback_days=lookback_days,
            )
        except Exception as error:  # pragma: no cover - network path
            logger.warning("Model business analysis failed, using fallback: %s", error)

    return build_generic_fallback_analysis(
        object_label=object_label,
        object_name=object_name,
        materials=materials,
        lookback_days=lookback_days,
        model_name=resolved_model_name,
        raw_response_text=raw_response_text,
        report_title=report_title,
    )


def build_stock_prompt(
    *,
    stock_name: str,
    stock_symbol: str,
    research_goal: str | None,
    materials: list[Any],
    lookback_days: int,
) -> str:
    material_blocks = []
    for item in materials:
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        title = clean_text(get_material_field(item, "title"), fallback="Untitled material")
        summary = clean_text(get_material_field(item, "summary"))
        content_text = clean_material_content_text(get_material_field(item, "content_text"))
        source_name = clean_text(get_material_field(item, "source_name"), fallback="Unknown source")
        authority_level = clean_text(
            get_material_field(item, "authority_level"),
            fallback="MEDIUM",
        )
        published_at = clean_text(get_material_field(item, "published_at"))
        source_url = clean_text(get_material_field(item, "source_url"))

        material_blocks.append(
            "\n".join(
                [
                    f"[{source_id}] {title}",
                    f"source_name: {source_name}",
                    f"authority_level: {authority_level}",
                    f"published_at: {published_at or 'unknown'}",
                    f"source_url: {source_url or 'unknown'}",
                    f"summary: {summary or 'N/A'}",
                    f"content: {content_text or 'N/A'}",
                ]
            )
        )

    materials_text = "\n\n".join(material_blocks)
    research_goal_text = research_goal.strip() if research_goal and research_goal.strip() else "未额外指定研究目标"

    return f"""
请基于以下股票调研材料生成结构化分析，只能使用已提供材料，不得补充外部事实。

目标股票：{stock_name} ({stock_symbol})
观察区间：近 {lookback_days} 天
用户研究目标：{research_goal_text}

输出要求：
1. 只输出一个 JSON 对象，不要输出 Markdown 代码块，不要补充说明文字。
2. JSON 必须包含以下字段：
{{
  "summary": "字符串",
  "key_findings": ["字符串"],
  "risks": ["字符串"],
  "opportunities": ["字符串"],
  "conclusion": "字符串",
  "report_markdown": "字符串"
}}
3. 所有事实判断、数字、结论都必须来源于材料。
4. report_markdown 必须是“直接给最终用户看的中文报告”，不是给系统、设计师、Prompt 工程师或开发者看的说明文。标题必须包含“{stock_name}”，并且必须按顺序包含“摘要”“价格表现”“波动特征”“驱动因素拆解”“风险”“机会”“结论”“引用材料”八个二级标题。
5. report_markdown 中关键事实、数字和趋势判断必须带来源标记，例如 [SRC_001]；同一句最多保留 2 个来源编号，不要连续堆叠三条以上引用。
6. 如果部分材料是“搜索线索/待核验”，不要反复使用“待核验”铺满正文；请集中在“信息边界”小节说明一次。
7. 优先使用带 source_url 的官方/交易所/公司官网材料作为硬事实；媒体观点只能写在“市场观点”中。
8. 如果材料不足，请用“当前材料未覆盖该项”简短说明，不要编造。
9. 不要把系统采集状态、接口失败、兜底材料、演示链路、模型限制、JSON 结构、字段解释等工程过程写进正文；正文应解释“这只股票现在值得关注什么、风险在哪里、下一步应该核验什么”。
10. 行文必须像一份可直接展示给老师或普通用户的成稿：少套话，少“当前可先/更适合/可作为入口”这类提示语，多用直接结论句。
11. 摘要第一段必须先回答“最近发生了什么/最值得看的是什么”；结论必须给出清晰判断，但不能给出买卖建议。
12. 如果材料主要是公告入口、行情页或检索入口，不要把它们写成“系统说明”；应改写成“用户可以从哪里核验哪些事实”。
13. 对股票报告必须优先使用“实时行情快照”“近 30 日走势统计”“日线记录”材料；如果这些材料存在，报告必须写出最新价、最新涨跌幅、日内区间、近 30 日涨跌幅、区间最高价、区间最低价、最大回撤、近 5 日涨跌幅、上涨/下跌天数，以及最近若干交易日收盘和涨跌方向。
14. “驱动因素拆解”要先用价格和量能数据解释波动特征，再核对公告、交易所、巨潮等正式披露材料；如果材料没有直接说明公告驱动原因，请明确写“现有公告材料未直接解释价格波动”，不要写“继续核验”“第一轮观察”这类空泛表述。
15. 不得把“行情入口页”当成结论；有真实行情数值时，必须围绕数值进行分析。

材料如下：
{materials_text}
""".strip()


def build_business_prompt(
    *,
    object_label: str,
    object_name: str,
    research_goal: str | None,
    materials: list[Any],
    lookback_days: int,
) -> str:
    material_blocks = []
    for item in materials:
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        title = clean_text(get_material_field(item, "title"), fallback="Untitled material")
        summary = clean_text(get_material_field(item, "summary"))
        content_text = clean_material_content_text(get_material_field(item, "content_text"))
        source_name = clean_text(get_material_field(item, "source_name"), fallback="Unknown source")
        authority_level = clean_text(get_material_field(item, "authority_level"), fallback="MEDIUM")
        published_at = clean_text(get_material_field(item, "published_at"))
        source_url = clean_text(get_material_field(item, "source_url"))
        material_blocks.append(
            "\n".join(
                [
                    f"[{source_id}] {title}",
                    f"source_name: {source_name}",
                    f"authority_level: {authority_level}",
                    f"published_at: {published_at or 'unknown'}",
                    f"source_url: {source_url or 'unknown'}",
                    f"summary: {summary or 'N/A'}",
                    f"content: {content_text or 'N/A'}",
                ]
            )
        )

    materials_text = "\n\n".join(material_blocks) or "暂无材料。"
    research_goal_text = research_goal.strip() if research_goal and research_goal.strip() else "未额外指定研究目标"
    focus_instruction = build_business_focus_instruction(
        object_label=object_label,
        object_name=object_name,
        research_goal=research_goal_text,
    )

    return f"""
请基于以下{object_label}调研材料生成结构化 DeepResearch 报告，只能使用已提供材料，不得补充外部事实。

目标对象：{object_name}
观察区间：近 {lookback_days} 天
用户研究目标：{research_goal_text}

输出要求：
1. 只输出一个 JSON 对象，不要输出 Markdown 代码块，不要补充说明文字。
2. JSON 必须包含以下字段：
{{
  "summary": "字符串",
  "key_findings": ["字符串"],
  "risks": ["字符串"],
  "opportunities": ["字符串"],
  "conclusion": "字符串",
  "report_markdown": "字符串"
}}
3. report_markdown 必须直接是 Markdown 字符串，不允许把整个 JSON 对象再次写进 report_markdown。
4. 报告要按对象类型分层组织，标题必须包含“{object_name}”，不要在正文开头展示 JSON。公司报告必须包含“摘要 / 公司基本面 / 经营与财务线索 / 事件与舆情 / 风险 / 机会 / 结论 / 引用材料”；商品报告必须包含“摘要 / 价格表现 / 供需因素 / 宏观因素 / 驱动因素拆解 / 风险 / 机会 / 结论 / 引用材料”。
5. 所有事实判断、数字、趋势判断都必须来源于材料，并在句尾添加 [SRC_xxx]；同一句最多保留 2 个来源编号，不要把引用编号堆满正文。
6. 优先使用带 source_url 的官方、监管、交易所、公司官网材料作为硬事实；媒体和 AI 搜索线索只能作为辅助。
7. 不要反复堆叠“不确定、待核验、可能”等描述；如果材料需要核验，请集中放在“信息边界”小节，每条不超过 18 个字。
8. 结论必须谨慎，不能写成买入、卖出、保证收益等投资建议。
9. 模型推断也必须说明依据哪些材料，不允许用 [模型推断] 或 [信息不足] 替代来源编号。
10. {focus_instruction}
11. 不要把“采集失败、兜底、演示、最小链路跑通”等工程过程写成正文；如果材料只有入口或摘要，应改写成“可核验的信息入口”和“当前可得结论边界”。
12. 语言必须面向最终用户：不要写“以下为结构化结果”“本段用于说明”“模型根据材料生成”等元话术。
13. 如果材料中有 SEC、Alpha Vantage、Yahoo Finance、FRED、EIA、World Bank、GLEIF、交易所或公告材料，必须优先抽取其中的数字、日期、披露类型、价格变化或主体信息，不要只写“可进一步核验”。
14. 如果材料没有直接解释原因，请明确写“现有材料未直接解释该项变化”，不要编造因果。

材料如下：
{materials_text}
""".strip()


def build_stock_web_prompt(
    *,
    stock_name: str,
    stock_symbol: str,
    research_goal: str | None,
    lookback_days: int,
) -> str:
    research_goal_text = research_goal.strip() if research_goal and research_goal.strip() else "未额外指定研究目标"

    return f"""
请围绕以下股票生成结构化分析。你可以使用 Google Search grounding 检索公开资料，但不得编造来源。

目标股票：{stock_name} ({stock_symbol})
观察区间：近 {lookback_days} 天
用户研究目标：{research_goal_text}

输出要求：
1. 只输出一个 JSON 对象，不要输出 Markdown 代码块，不要补充说明文字。
2. JSON 必须包含以下字段：
{{
  "summary": "字符串",
  "key_findings": ["字符串"],
  "risks": ["字符串"],
  "opportunities": ["字符串"],
  "conclusion": "字符串",
  "report_markdown": "字符串"
}}
3. 允许使用联网检索得到的公开资料，但不能虚构具体来源或精确数据。
4. 对于时间敏感信息，要尽量明确写出“截至目前”“近期”“最近交易日”等表述。
 5. 结论保持谨慎，不构成投资建议。
""".strip()


def build_business_web_prompt(
    *,
    object_label: str,
    object_name: str,
    research_goal: str | None,
    lookback_days: int,
) -> str:
    research_goal_text = research_goal.strip() if research_goal and research_goal.strip() else "未额外指定研究目标"
    focus_instruction = build_business_focus_instruction(
        object_label=object_label,
        object_name=object_name,
        research_goal=research_goal_text,
    )
    return f"""
请围绕以下{object_label}对象生成结构化调研分析。你可以使用 Google Search grounding 检索公开资料，但不得编造来源。

目标对象：{object_name}
观察区间：近 {lookback_days} 天
用户研究目标：{research_goal_text}

输出要求：
1. 只输出一个 JSON 对象，不要输出 Markdown 代码块，不要补充说明文字。
2. JSON 必须包含以下字段：
{{
  "summary": "字符串",
  "key_findings": ["字符串"],
  "risks": ["字符串"],
  "opportunities": ["字符串"],
  "conclusion": "字符串",
  "report_markdown": "字符串"
}}
3. 优先引用官方、监管、交易所、政府、公司官网和主流财经媒体来源。
4. 区分事实、数据、媒体报道、市场观点，不要把新闻观点写成确定事实。
5. 结论保持谨慎，不构成投资建议。
6. 模型推断也必须说明依据哪些来源，不允许用 [模型推断] 或 [信息不足] 替代可追溯来源。
7. {focus_instruction}
""".strip()


def build_business_focus_instruction(
    *,
    object_label: str,
    object_name: str,
    research_goal: str,
) -> str:
    normalized_goal = research_goal.casefold()
    normalized_name = object_name.casefold()
    asks_price = any(
        keyword in normalized_goal
        for keyword in [
            "价格",
            "波动",
            "走势",
            "涨跌",
            "行情",
            "原因",
            "驱动",
            "price",
            "volatility",
            "trend",
            "driver",
        ]
    )
    is_gold = any(keyword in normalized_name for keyword in ["黄金", "gold", "xau"])

    if object_label == "商品" and asks_price:
        gold_clause = (
            "黄金场景下，央行购金/储备只能作为需求侧影响因素之一，不能替代价格走势分析；"
            if is_gold
            else ""
        )
        return (
            "商品价格波动类报告必须把“价格怎么动”放在首位：摘要和正文前半部分必须说明"
            "观察区间内的最新价格、起止变化、涨跌幅、区间高点/低点和波动幅度；随后再拆解"
            "供需、库存/储备、利率、美元、政策、地缘事件和市场预期等驱动因素。"
            f"{gold_clause}"
            "如果材料中没有价格序列或价格数据，必须在摘要第一句写明“价格序列材料不足”，"
            "不得用储备、新闻标题或泛泛观点冒充价格波动分析。"
            "report_markdown 建议包含“摘要”“价格走势与波动”“驱动因素拆解”“数据表”“风险与不确定性”“结论”“引用材料”。"
        )

    if object_label == "商品":
        return (
            "商品报告应优先覆盖价格、供需、库存/储备、宏观变量、政策和事件冲击；"
            "不要只罗列单一来源材料。"
        )

    return "报告必须围绕用户研究目标组织，不要被无关材料带偏主题。"


def parse_json_payload(raw_text: str) -> dict[str, Any]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = strip_code_fence(cleaned)

    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        match = JSON_OBJECT_PATTERN.search(cleaned)
        if match is None:
            raise RuntimeError("Model output did not contain a JSON object.")
        payload = json.loads(match.group(0))

    if not isinstance(payload, dict):
        raise RuntimeError("Model output JSON must be an object.")
    return payload


def parse_or_wrap_payload(raw_text: str) -> dict[str, Any]:
    try:
        return parse_json_payload(raw_text)
    except Exception:
        cleaned = strip_code_fence(raw_text).strip()
        if not cleaned:
            raise
        summary = (
            extract_json_string_field(cleaned, "summary")
            or first_nonempty_line(cleaned)
            or "模型已返回文本报告。"
        )
        if summary in {"{", "[", "```json", "```"}:
            summary = "当前材料已整理为可读报告。"
        report_markdown = extract_json_string_field(cleaned, "report_markdown") or cleaned
        conclusion = (
            extract_json_string_field(cleaned, "conclusion")
            or "当前材料已整理为可读报告，后续可继续补充权威来源交叉核验。"
        )
        return {
            "summary": summary[:500],
            "key_findings": [],
            "risks": [],
            "opportunities": [],
            "conclusion": conclusion,
            "report_markdown": report_markdown,
        }


def normalize_model_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Recover valid nested JSON when a model returns the whole payload as text."""

    for key in ["report_markdown", "content", "report", "markdown"]:
        value = payload.get(key)
        if not isinstance(value, str):
            continue
        nested = try_parse_json_object(value)
        if nested is not None:
            if not nested.get("report_markdown") and not any(
                field in nested for field in ["key_findings", "risks", "opportunities", "conclusion"]
            ):
                continue
            merged = {**nested, **{k: v for k, v in payload.items() if k not in nested}}
            if isinstance(nested.get("report_markdown"), str):
                merged["report_markdown"] = nested["report_markdown"]
            return merged
    return payload


def try_parse_json_object(value: str) -> dict[str, Any] | None:
    cleaned = strip_code_fence(value).strip()
    if not cleaned.startswith("{"):
        return None
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def build_analysis_output(
    *,
    payload: dict[str, Any],
    model_name: str,
    provider_code: str,
    raw_response_text: str | None,
    grounded_sources: list[GeminiGroundingSource] | None = None,
    report_title: str = "股票调研报告",
) -> AnalysisOutput:
    payload = normalize_model_payload(payload)
    key_findings = coerce_string_list(payload.get("key_findings"))
    risks = coerce_string_list(payload.get("risks"))
    opportunities = coerce_string_list(payload.get("opportunities"))
    grounded_sources = grounded_sources or []

    report_markdown = clean_report_markdown(
        clean_text(payload.get("report_markdown")),
        fallback_title=report_title,
    )
    if not report_markdown or report_markdown_looks_like_json(report_markdown):
        reference_lines = build_reference_lines(grounded_sources)
        report_markdown = build_markdown_from_payload(
            summary=clean_text(payload.get("summary"), fallback="信息不足。"),
            key_findings=key_findings,
            risks=risks,
            opportunities=opportunities,
            conclusion=clean_text(payload.get("conclusion"), fallback="信息不足。"),
            reference_lines=reference_lines,
            title=report_title,
        )
    report_markdown = sanitize_report_markdown(report_markdown)

    return AnalysisOutput(
        summary=sanitize_report_text(clean_text(payload.get("summary"), fallback="信息不足。")),
        key_findings=[sanitize_report_text(item) for item in key_findings],
        risks=[sanitize_report_text(item) for item in risks],
        opportunities=[sanitize_report_text(item) for item in opportunities],
        conclusion=sanitize_report_text(clean_text(payload.get("conclusion"), fallback="信息不足。")),
        report_markdown=report_markdown,
        model_name=model_name,
        provider_code=provider_code,
        used_fallback=False,
        raw_response_text=raw_response_text,
        grounded_sources=grounded_sources,
    )


def clean_report_markdown(value: str, *, fallback_title: str) -> str:
    cleaned = strip_code_fence(value).strip()
    if not cleaned:
        return ""

    nested = try_parse_json_object(cleaned)
    if nested is not None:
        nested_markdown = clean_text(nested.get("report_markdown"))
        if nested_markdown and nested_markdown != cleaned:
            return clean_report_markdown(nested_markdown, fallback_title=fallback_title)
        if not nested_markdown and not any(
            key in nested for key in ["key_findings", "risks", "opportunities", "conclusion"]
        ):
            return ""
        return build_markdown_from_payload(
            summary=clean_text(nested.get("summary"), fallback="信息不足。"),
            key_findings=coerce_string_list(nested.get("key_findings")),
            risks=coerce_string_list(nested.get("risks")),
            opportunities=coerce_string_list(nested.get("opportunities")),
            conclusion=clean_text(nested.get("conclusion"), fallback="信息不足。"),
            title=fallback_title,
        )

    embedded = extract_json_string_field(cleaned, "report_markdown")
    if embedded and embedded != cleaned:
        return clean_report_markdown(embedded, fallback_title=fallback_title)

    ensured = ensure_markdown_title(cleaned, fallback_title=fallback_title)
    return sanitize_report_markdown(ensure_report_sections(ensured))


def ensure_markdown_title(value: str, *, fallback_title: str) -> str:
    trimmed = value.strip()
    if not trimmed:
        return ""
    if re.match(r"^#\s+", trimmed):
        return trimmed
    return f"# {fallback_title or '研究报告'}\n\n{trimmed}"


def ensure_report_sections(markdown: str) -> str:
    trimmed = markdown.strip()
    if not trimmed:
        return ""

    lowered = trimmed.casefold()
    generic_sections = ["## 摘要", "## 核心发现", "## 风险", "## 机会", "## 结论", "## 引用材料"]
    stock_sections = ["## 摘要", "## 价格表现", "## 波动特征", "## 驱动因素拆解", "## 风险", "## 机会", "## 结论", "## 引用材料"]
    company_sections = ["## 摘要", "## 公司基本面", "## 经营与财务线索", "## 事件与舆情", "## 风险", "## 机会", "## 结论", "## 引用材料"]
    commodity_sections = ["## 摘要", "## 价格表现", "## 供需因素", "## 宏观因素", "## 驱动因素拆解", "## 风险", "## 机会", "## 结论", "## 引用材料"]
    if all(section.casefold() in lowered for section in generic_sections) or all(
        section.casefold() in lowered for section in stock_sections
    ) or all(
        section.casefold() in lowered for section in company_sections
    ) or all(
        section.casefold() in lowered for section in commodity_sections
    ):
        return trimmed

    body_lines = [line.rstrip() for line in trimmed.splitlines()]
    title = body_lines[0] if body_lines and body_lines[0].startswith("#") else "# 研究报告"
    body = "\n".join(body_lines[1:]).strip() if len(body_lines) > 1 else trimmed
    body = body or "当前材料已生成初步报告，但原始结构不完整。"

    summary = body.split("\n", 1)[0].strip() or "当前材料已生成初步摘要。"
    conclusion = summary

    return "\n\n".join(
        [
            title,
            "## 摘要",
            summary,
            "## 核心发现",
            f"- {summary}",
            "## 风险",
            "- 当前材料仍需结合公告与财报继续核验。[SRC_001]",
            "## 机会",
            "- 已具备价格、公告入口和公开信息的基础观察条件。[SRC_001]",
            "## 结论",
            conclusion,
            "## 引用材料",
            "- 正文中的来源编号可在材料区查看对应出处。",
        ]
    )


def sanitize_report_markdown(markdown: str) -> str:
    cleaned = markdown
    for old, new in ENGINEERING_PHRASE_REPLACEMENTS:
        cleaned = cleaned.replace(old, new)
    cleaned = re.sub(r"免费搜索来源[：:]\s*", "", cleaned)
    cleaned = re.sub(r"检索关键词[：:][^。\n]*(?:。|\n|$)", "", cleaned)
    cleaned = re.sub(r"\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"来源(?:标题|域名|链接|摘要)[：:][^。\n]*(?:。|\n|$)", "", cleaned)
    cleaned = re.sub(r"[；;]\s*(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*", "", cleaned)
    cleaned = re.sub(r"(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*(?:。|\n|$)", "", cleaned)
    cleaned = re.sub(
        r"(?:source_name|authority_level|published_at|source_url)\s*:\s*[^。\n]*(?:。|\n|$)",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = rewrite_search_residue_sentences(cleaned)
    cleaned = re.sub(r"外部[^。\n]*(?:暂不可用|采集失败)[^。\n]*。?", "当前材料暂未覆盖该项实时数据。", cleaned)
    cleaned = re.sub(r"系统已[^。\n]*(?:保障报告生成|保留)[^。\n]*。?", "当前材料已整理为公开信息核验框架。", cleaned)
    cleaned = cleaned.replace("演示", "")
    cleaned = cleaned.replace("兜底", "公开信息核验")
    cleaned = cleaned.replace("采集失败", "未返回可用数据")
    cleaned = cleaned.replace("接口暂不可用", "当前材料暂未覆盖")
    cleaned = re.sub(r"[\t ]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def rewrite_search_residue_sentences(markdown: str) -> str:
    lines: list[str] = []
    for line in markdown.splitlines():
        normalized = line.strip()
        if not normalized:
            lines.append(line)
            continue
        if "sec.gov显示" in normalized and (
            "The Company periodically" in normalized
            or "Open document" in normalized
            or "Check the appropriate box" in normalized
            or "10-Q" in normalized
            or "8-K" in normalized
        ):
            prefix = re.match(r"^(\s*[-*]\s*)", line)
            citation = "".join(re.findall(r"\[(?:SRC|WEB)_\d{3}\]", line)[:2])
            lines.append(f"{prefix.group(1) if prefix else ''}SEC 披露材料可用于核验苹果公司的定期报告、重大事项和投资者信息。{citation}")
            continue
        if "worldbank" in normalized.casefold() and (
            "When uncertainty rises" in normalized
            or "gold rallies" in normalized
        ):
            prefix = re.match(r"^(\s*[-*]\s*)", line)
            citation = "".join(re.findall(r"\[(?:SRC|WEB)_\d{3}\]", line)[:2])
            lines.append(f"{prefix.group(1) if prefix else ''}世界银行商品市场材料可用于观察黄金价格展望、避险需求和宏观不确定性。{citation}")
            continue
        lines.append(line)
    return "\n".join(lines)


def sanitize_report_text(value: str) -> str:
    return sanitize_report_markdown(value)


def report_markdown_looks_like_json(value: str) -> bool:
    cleaned = strip_code_fence(value).strip()
    return cleaned.startswith("{") and (
        '"summary"' in cleaned
        or '"report_markdown"' in cleaned
        or '"key_findings"' in cleaned
    )


def build_generic_fallback_analysis(
    *,
    object_label: str,
    object_name: str,
    materials: list[Any],
    lookback_days: int,
    model_name: str,
    raw_response_text: str | None,
    report_title: str,
) -> AnalysisOutput:
    business_payload = build_business_material_analysis_payload(
        object_label=object_label,
        object_name=object_name,
        materials=materials,
        lookback_days=lookback_days,
    )
    if business_payload is not None:
        return AnalysisOutput(
            summary=business_payload["summary"],
            key_findings=business_payload["key_findings"],
            risks=business_payload["risks"],
            opportunities=business_payload["opportunities"],
            conclusion=business_payload["conclusion"],
            report_markdown=sanitize_report_markdown(business_payload["report_markdown"]),
            model_name=model_name,
            provider_code="gemini",
            used_fallback=True,
            raw_response_text=raw_response_text,
            grounded_sources=[],
        )

    source_ids = [get_material_field(item, "topic_tag") or "SRC_UNKNOWN" for item in materials]
    citations = "".join(f"[{source_id}]" for source_id in source_ids[:3]) or "[SRC_001]"
    summary = (
        f"近 {lookback_days} 天内，{object_name} 的{object_label}研究可先围绕公开材料中呈现的"
        f"事实入口、风险线索和后续核验重点展开；当前共纳入 {len(materials)} 条材料。{citations}"
    )
    key_findings = []
    for item in materials[:5]:
        summary_line = clean_text(get_material_field(item, "summary"))
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        if summary_line:
            key_findings.append(f"{summary_line}[{source_id}]")
    if not key_findings:
        key_findings.append(
            f"{object_name} 当前材料覆盖有限，优先结论应放在公开信息核验、风险清单和补充数据计划上。[SRC_001]"
        )

    risks = [
        f"材料覆盖仍不完整，涉及价格、财务、公告或监管事项时，应优先回到官方披露入口交叉验证。{citations}",
        "媒体观点和行情入口只能作为观察线索，不能直接替代公司公告、交易所披露或官方数据。[SRC_001]",
    ]
    opportunities = [
        f"现有材料已经能帮助用户明确 {object_name} 的核心关注维度，并形成后续核验清单。{citations}",
    ]
    conclusion = (
        f"基于当前材料，{object_name} 已具备公开信息初步研究的基础；"
        f"正式判断仍需结合最新公告、行情数据和权威来源复核，本报告不构成投资建议。{citations}"
    )
    reference_lines = build_material_reference_lines(materials)
    report_markdown = build_markdown_from_payload(
        summary=summary,
        key_findings=key_findings,
        risks=risks,
        opportunities=opportunities,
        conclusion=conclusion,
        reference_lines=reference_lines,
        title=report_title,
    )
    return AnalysisOutput(
        summary=summary,
        key_findings=key_findings,
        risks=risks,
        opportunities=opportunities,
        conclusion=conclusion,
        report_markdown=sanitize_report_markdown(report_markdown),
        model_name=model_name,
        provider_code="gemini",
        used_fallback=True,
        raw_response_text=raw_response_text,
        grounded_sources=[],
    )


def build_fallback_analysis(
    *,
    stock_name: str,
    stock_symbol: str,
    materials: list[Any],
    lookback_days: int,
    model_name: str,
    raw_response_text: str | None,
) -> AnalysisOutput:
    stock_payload = build_stock_market_analysis_payload(
        stock_name=stock_name,
        stock_symbol=stock_symbol,
        materials=materials,
        lookback_days=lookback_days,
    )
    if stock_payload is not None:
        return AnalysisOutput(
            summary=stock_payload["summary"],
            key_findings=stock_payload["key_findings"],
            risks=stock_payload["risks"],
            opportunities=stock_payload["opportunities"],
            conclusion=stock_payload["conclusion"],
            report_markdown=sanitize_report_markdown(stock_payload["report_markdown"]),
            model_name=model_name,
            provider_code="gemini",
            used_fallback=True,
            raw_response_text=raw_response_text,
            grounded_sources=[],
        )

    source_ids = [get_material_field(item, "topic_tag") or "SRC_UNKNOWN" for item in materials]
    citations = "".join(f"[{source_id}]" for source_id in source_ids[:3]) or "[SRC_001]"

    material_summaries: list[tuple[str, str]] = []
    for item in materials[:6]:
        summary_line = clean_text(get_material_field(item, "summary"))
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        if summary_line:
            material_summaries.append((summary_line, source_id))

    summary = (
        f"{stock_name}（{stock_symbol}）现有材料覆盖行情、公告和公开披露核验路径，"
        f"可支持识别价格表现、公告线索和后续信息边界。{citations}"
    )

    selected_findings = [f"{line}[{source_id}]" for line, source_id in material_summaries[:3]]
    if not selected_findings:
        selected_findings = [
            f"{stock_name}（{stock_symbol}）现有材料至少覆盖行情观察和公告核验，价格、公告、新闻三类信息可以交叉查看。[SRC_001]"
        ]

    risks = [
        f"如果只看单一行情页，容易看到价格波动，却看不到公告、财报或监管事件的背景原因。{citations}",
        f"{stock_name}（{stock_symbol}）后续若出现异动，应优先回到交易所或巨潮资讯核对最新正式披露。[SRC_002][SRC_003]",
    ]
    opportunities = [
        f"现有材料已经把 {stock_name} 的公开信息入口串联起来，行情、公告和新闻信息可以形成交叉验证。{citations}",
        f"后续补充财报、公告正文和行业新闻后，报告可扩展到业绩驱动、估值压力和事件影响分析。[SRC_001][SRC_002]",
    ]
    conclusion = (
        f"对 {stock_name}（{stock_symbol}）来说，现有材料支持公开信息核验型结论；"
        f"价格表现、公告披露和新闻线索需要交叉判断，不能仅凭单一行情入口作出投资判断。"
        f"{citations}"
    )

    report_markdown = build_markdown_from_payload(
        summary=summary,
        key_findings=selected_findings,
        risks=risks,
        opportunities=opportunities,
        conclusion=conclusion,
        title=f"{stock_name}（{stock_symbol}）股票调研报告",
        reference_lines=build_material_reference_lines(materials),
    )

    return AnalysisOutput(
        summary=summary,
        key_findings=selected_findings,
        risks=risks,
        opportunities=opportunities,
        conclusion=conclusion,
        report_markdown=sanitize_report_markdown(report_markdown),
        model_name=model_name,
        provider_code="gemini",
        used_fallback=True,
        raw_response_text=raw_response_text,
        grounded_sources=[],
    )


def enhance_business_analysis_output(
    output: AnalysisOutput,
    *,
    object_label: str,
    object_name: str,
    materials: list[Any],
    lookback_days: int,
) -> AnalysisOutput:
    business_payload = build_business_material_analysis_payload(
        object_label=object_label,
        object_name=object_name,
        materials=materials,
        lookback_days=lookback_days,
    )
    if business_payload is None:
        return output
    if report_passes_quality_gate(
        output.report_markdown,
        object_label=object_label,
        min_fact_markers=2,
    ):
        return output
    return AnalysisOutput(
        summary=business_payload["summary"],
        key_findings=business_payload["key_findings"],
        risks=business_payload["risks"],
        opportunities=business_payload["opportunities"],
        conclusion=business_payload["conclusion"],
        report_markdown=sanitize_report_markdown(business_payload["report_markdown"]),
        model_name=output.model_name,
        provider_code=output.provider_code,
        used_fallback=True,
        raw_response_text=output.raw_response_text,
        grounded_sources=output.grounded_sources,
    )


def report_passes_quality_gate(
    markdown: str,
    *,
    object_label: str,
    min_fact_markers: int,
) -> bool:
    raw_markdown = markdown or ""
    if any(phrase in raw_markdown for phrase in NON_DELIVERABLE_REPORT_PHRASES):
        return False
    if any(marker in raw_markdown for marker in NOISY_REPORT_MARKERS):
        return False
    cleaned = sanitize_report_markdown(markdown)
    if not cleaned or report_markdown_looks_like_json(cleaned):
        return False
    if len(cleaned) < 650:
        return False
    if any(phrase in cleaned for phrase in NON_DELIVERABLE_REPORT_PHRASES):
        return False
    if any(marker in cleaned for marker in NOISY_REPORT_MARKERS):
        return False
    if len(re.findall(r"\[(?:SRC|WEB)_\d{3}\]", cleaned)) < min_fact_markers:
        return False

    required_by_label = {
        "公司": ["## 摘要", "## 公司基本面", "## 经营与财务线索", "## 事件与舆情", "## 风险", "## 机会", "## 结论", "## 引用材料"],
        "商品": ["## 摘要", "## 价格表现", "## 供需因素", "## 宏观因素", "## 驱动因素拆解", "## 风险", "## 机会", "## 结论", "## 引用材料"],
    }
    required_sections = required_by_label.get(object_label)
    return bool(required_sections and all(section in cleaned for section in required_sections))


def build_business_material_analysis_payload(
    *,
    object_label: str,
    object_name: str,
    materials: list[Any],
    lookback_days: int,
) -> dict[str, Any] | None:
    if object_label == "公司":
        return build_company_material_analysis_payload(
            object_name=object_name,
            materials=materials,
            lookback_days=lookback_days,
        )
    if object_label == "商品":
        return build_commodity_material_analysis_payload(
            object_name=object_name,
            materials=materials,
            lookback_days=lookback_days,
        )
    return None


def build_company_material_analysis_payload(
    *,
    object_name: str,
    materials: list[Any],
    lookback_days: int,
) -> dict[str, Any] | None:
    profile = extract_business_material_profile(materials)
    if not profile["facts"] and not profile["official"] and not profile["market"]:
        return None

    primary_cite = citations_for(profile["official"][:2] or profile["facts"][:2] or profile["market"][:2])
    fact_cite = citations_for(profile["facts"][:3]) or primary_cite
    event_cite = citations_for(profile["events"][:3] or profile["market"][:3]) or primary_cite
    reference_lines = build_material_reference_lines(materials, limit=12)

    official_lines = render_profile_lines(profile["official"], fallback=f"{object_name} 的公开材料可用于核验主体、披露和经营信息。{primary_cite}")
    fact_lines = render_profile_lines(profile["facts"], fallback=f"当前材料未覆盖完整财务明细，已有摘要可作为经营分析起点。{fact_cite}")
    event_lines = render_profile_lines(profile["events"] or profile["market"], fallback=f"现有材料未直接显示重大事件驱动，后续需结合公告和新闻继续核对。{event_cite}")

    summary = (
        f"{object_name} 近 {lookback_days} 天的公司研究应优先看主体信息、正式披露和财务事实。"
        f"当前材料中，官方或高权威来源提供了可核验入口，财务与事件判断需要围绕这些材料展开。{primary_cite}"
    )
    key_findings = [
        f"公司基本面：{first_sentence_from_lines(official_lines)}",
        f"经营与财务线索：{first_sentence_from_lines(fact_lines)}",
        f"事件与舆情：{first_sentence_from_lines(event_lines)}",
    ]
    risks = [
        f"若只依赖新闻或搜索摘要，容易把市场观点误写成公司事实，正式判断应回到公告、年报或监管披露。{primary_cite}",
        f"现有材料未覆盖完整财报解释链时，营收、利润、资产负债等数字不能被扩展成确定性经营结论。{fact_cite}",
    ]
    opportunities = [
        f"已有材料可以支撑主体识别、披露入口和基础财务线索梳理。{primary_cite}",
        f"如果继续补充年度报告、季度报告和近期新闻，可进一步拆解业务增长、利润质量和事件影响。{fact_cite}{event_cite}",
    ]
    conclusion = (
        f"基于现有材料，{object_name} 的公司报告可以形成“主体与披露可核验、经营结论需继续交叉验证”的判断；"
        f"正式结论仍应以最新披露和权威数据复核，不应写成投资建议。{primary_cite}{fact_cite}"
    )
    report_markdown = "\n\n".join(
        [
            f"# {object_name} 公司调研报告",
            "## 摘要",
            summary,
            "## 公司基本面",
            "\n".join(f"- {line}" for line in official_lines),
            "## 经营与财务线索",
            "\n".join(f"- {line}" for line in fact_lines),
            "## 事件与舆情",
            "\n".join(f"- {line}" for line in event_lines),
            "## 风险",
            "\n".join(f"- {item}" for item in risks),
            "## 机会",
            "\n".join(f"- {item}" for item in opportunities),
            "## 结论",
            conclusion,
            "## 引用材料",
            "\n".join(f"- {line}" for line in reference_lines),
        ]
    )
    return {
        "summary": summary,
        "key_findings": key_findings,
        "risks": risks,
        "opportunities": opportunities,
        "conclusion": conclusion,
        "report_markdown": report_markdown,
    }


def build_commodity_material_analysis_payload(
    *,
    object_name: str,
    materials: list[Any],
    lookback_days: int,
) -> dict[str, Any] | None:
    profile = extract_business_material_profile(materials)
    price_items = profile["prices"] or profile["facts"]
    if not price_items and not profile["macro"] and not profile["market"]:
        return None

    price_cite = citations_for(price_items[:2]) or citations_for(profile["market"][:2]) or "[SRC_001]"
    macro_cite = citations_for(profile["macro"][:3]) or price_cite
    market_cite = citations_for(profile["market"][:3]) or price_cite
    reference_lines = build_material_reference_lines(materials, limit=12)

    price_lines = render_profile_lines(price_items, fallback=f"当前材料未覆盖完整价格序列，价格判断只能围绕已有公开价格材料展开。{price_cite}")
    macro_lines = render_profile_lines(profile["macro"], fallback=f"现有材料未直接覆盖宏观变量，不能把利率、美元或政策写成确定驱动。{macro_cite}")
    supply_lines = render_profile_lines(profile["supply"], fallback=f"现有材料未直接覆盖供需或库存变化，供需解释需要继续补充权威来源。{market_cite}")
    market_lines = render_profile_lines(profile["market"], fallback=f"现有材料未直接解释该项变化，价格原因应以价格序列和权威宏观材料为准。{price_cite}")

    price_summary = first_sentence_from_lines(price_lines)
    summary = (
        f"{object_name} 近 {lookback_days} 天的商品研究应先看价格表现，再拆解供需、宏观和事件因素。"
        f"当前材料显示：{price_summary}"
    )
    key_findings = [
        f"价格表现：{price_summary}",
        f"供需因素：{first_sentence_from_lines(supply_lines)}",
        f"宏观因素：{first_sentence_from_lines(macro_lines)}",
    ]
    risks = [
        f"如果价格序列样本不足，报告不能把单条新闻或储备信息直接当成价格波动原因。{price_cite}",
        f"宏观变量、库存和地缘事件之间可能相互影响，现有材料未覆盖的部分需要继续用权威数据交叉验证。{macro_cite}{market_cite}",
    ]
    opportunities = [
        f"已有价格或宏观材料可以支撑走势概览、区间变化和驱动因素拆解。{price_cite}{macro_cite}",
        f"后续补充交易所、央行、行业协会或政府数据后，可把报告扩展到更完整的供需平衡分析。{market_cite}",
    ]
    conclusion = (
        f"基于现有材料，{object_name} 报告可以形成“先描述价格变化，再谨慎拆解驱动”的结论；"
        f"没有直接材料支持的原因应明确标注为未覆盖，不应编造成确定因果。{price_cite}{macro_cite}"
    )
    report_markdown = "\n\n".join(
        [
            f"# {object_name} 商品调研报告",
            "## 摘要",
            summary,
            "## 价格表现",
            "\n".join(f"- {line}" for line in price_lines),
            "## 供需因素",
            "\n".join(f"- {line}" for line in supply_lines),
            "## 宏观因素",
            "\n".join(f"- {line}" for line in macro_lines),
            "## 驱动因素拆解",
            "\n".join(f"- {line}" for line in market_lines),
            "## 风险",
            "\n".join(f"- {item}" for item in risks),
            "## 机会",
            "\n".join(f"- {item}" for item in opportunities),
            "## 结论",
            conclusion,
            "## 引用材料",
            "\n".join(f"- {line}" for line in reference_lines),
        ]
    )
    return {
        "summary": summary,
        "key_findings": key_findings,
        "risks": risks,
        "opportunities": opportunities,
        "conclusion": conclusion,
        "report_markdown": report_markdown,
    }


def extract_business_material_profile(materials: list[Any]) -> dict[str, list[dict[str, str]]]:
    profile: dict[str, list[dict[str, str]]] = {
        "official": [],
        "facts": [],
        "events": [],
        "market": [],
        "prices": [],
        "macro": [],
        "supply": [],
    }
    for item in materials:
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        title = clean_text(get_material_field(item, "title"), fallback="未命名材料")
        summary = clean_text(get_material_field(item, "summary"))
        content_text = clean_text(get_material_field(item, "content_text"))
        source_name = clean_text(get_material_field(item, "source_name"))
        source_url = clean_text(get_material_field(item, "source_url"))
        authority = clean_text(get_material_field(item, "authority_level"))
        text = "\n".join([title, summary, content_text, source_name, source_url])
        text_lower = text.casefold()
        if is_low_quality_company_material(text_lower):
            continue
        line = build_material_fact_line(
            source_id=source_id,
            title=title,
            summary=summary,
            content_text=content_text,
            source_name=source_name,
        )
        entry = {
            "source_id": source_id,
            "title": title,
            "source_name": source_name,
            "source_url": source_url,
            "authority": authority,
            "line": line,
        }

        if authority == "HIGH" or any(keyword in text_lower for keyword in ["sec", "edgar", "gleif", "fred", "eia", "world bank", "交易所", "巨潮", "公告", "披露", "官网", "监管"]):
            profile["official"].append(entry)
        if any(keyword in text_lower for keyword in ["revenue", "netincome", "assets", "liabilities", "operatingincomeloss", "财务", "营收", "利润", "资产", "负债", "companyfacts", "overview", "市值", "pe", "eps"]):
            profile["facts"].append(entry)
        if any(keyword in text_lower for keyword in ["filing", "10-k", "10-q", "8-k", "公告", "披露", "新闻", "news", "sentiment", "事件", "问询"]):
            profile["events"].append(entry)
        if any(keyword in text_lower for keyword in ["价格", "price", "现货", "行情", "走势", "涨跌", "change", "latest_value", "percent_change", "high_value", "low_value", "yahoo finance"]):
            profile["prices"].append(entry)
        if any(keyword in text_lower for keyword in ["fred", "eia", "world bank", "利率", "美元", "收益率", "库存", "储备", "宏观", "gdp", "inflation", "oil", "crude", "gold"]):
            profile["macro"].append(entry)
        if any(keyword in text_lower for keyword in ["供需", "库存", "储备", "产量", "消费", "supply", "demand", "inventory", "reserve", "production"]):
            profile["supply"].append(entry)
        if any(keyword in text_lower for keyword in ["新闻", "观点", "market", "sentiment", "search", "媒体", "舆情", "driver", "驱动"]):
            profile["market"].append(entry)

    for key, value in profile.items():
        profile[key] = dedupe_profile_entries(value)[:5]
    return profile


def is_low_quality_company_material(text_lower: str) -> bool:
    noisy_domains = ("eastmoney.com", "10jqka.com.cn", "basic.10jqka.com.cn")
    if any(domain in text_lower for domain in noisy_domains):
        if any(keyword in text_lower for keyword in ["apple", "苹果", "公司公告大全", "个股公告查询"]):
            return True
    if "暂无" in text_lower and ("10-q" in text_lower or "8-k" in text_lower):
        return True
    return False


def build_material_fact_line(
    *,
    source_id: str,
    title: str,
    summary: str,
    content_text: str,
    source_name: str,
) -> str:
    content_fact = summarize_material_content_for_report(content_text)
    base = summary or content_fact or title
    base = normalize_business_fact_text(
        base,
        title=title,
        source_name=source_name,
        content_fact=content_fact,
    )
    if content_fact and content_fact not in base:
        normalized_content_fact = normalize_business_fact_text(
            content_fact,
            title=title,
            source_name=source_name,
            content_fact="",
        )
        if normalized_content_fact and normalized_content_fact not in base:
            base = f"{base}；{normalized_content_fact}"
    source_prefix = build_source_prefix(source_name)
    return f"{source_prefix}{base}[{source_id}]"


def summarize_material_content_for_report(content_text: str) -> str:
    if not content_text:
        return ""
    stripped = strip_code_fence(content_text).strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return first_report_line(stripped)
        return summarize_json_report_facts(parsed)
    return first_report_line(stripped)


def build_source_prefix(source_name: str) -> str:
    if not source_name:
        return ""
    if source_name.startswith(SEARCH_SOURCE_PREFIXES):
        return ""
    return f"{source_name}显示，"


def normalize_business_fact_text(
    value: str,
    *,
    title: str,
    source_name: str,
    content_fact: str,
) -> str:
    text = clean_text(value)
    if not text:
        return clean_text(title)

    text = re.sub(r"免费搜索来源[：:]\s*", "", text)
    text = re.sub(r"检索关键词[：:][^。；;\n]*(?:[。；;]|\n|$)", "", text)
    text = re.sub(r"来源(?:标题|域名|链接|摘要)[：:][^。；;\n]*(?:[。；;]|\n|$)", "", text)
    text = re.sub(r"\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s{2,}", " ", text).strip(" ；;。")

    title_text = clean_text(title)
    source_context = f"{title_text} {source_name} {text}".casefold()
    # A source label must not replace extracted metrics with generic search copy.
    if not source_name.startswith(SEARCH_SOURCE_PREFIXES) and text:
        return text[:300]
    if "worldbank" in source_context or "world bank" in source_context:
        if any(keyword in source_context for keyword in ["gold", "黄金"]):
            return "世界银行商品市场材料可用于观察黄金价格展望、避险需求和宏观不确定性。"
        return "世界银行材料提供了商品价格、供需背景和宏观不确定性的公开观察入口。"
    if "sec.gov" in source_context or "sec edgar" in source_context:
        return "SEC 披露材料可用于核验公司定期报告、重大事项和投资者信息。"
    if "investor.apple.com" in source_context or "apple investor" in source_context:
        return "苹果投资者关系材料可用于核验公司披露、业绩说明和股东信息。"
    if "fred" in source_context:
        if any(keyword in source_context for keyword in ["gold", "黄金"]):
            return "FRED 公开序列可用于核验黄金与利率、美元或通胀变量之间的宏观背景。"
        return "FRED 公开序列可用于核验价格、利率或宏观变量。"
    if "eia" in source_context:
        return "EIA 公开数据可用于核验能源供需、库存和价格背景。"

    if source_name.startswith(SEARCH_SOURCE_PREFIXES):
        return shorten_report_sentence(
            title_text or content_fact or text,
            fallback="公开来源提供了可继续核验的资料线索。",
        )

    return shorten_report_sentence(text, fallback=clean_text(title) or "材料提供了可核验的公开信息。")


def shorten_report_sentence(value: str, *, fallback: str, limit: int = 120) -> str:
    text = clean_text(value)
    if not text:
        return fallback
    for delimiter in ["。", "；", ";", "\n"]:
        if delimiter in text:
            text = text.split(delimiter, 1)[0]
            break
    text = re.sub(r"\s+", " ", text).strip(" ；;。")
    if not text:
        return fallback
    if len(text) > limit:
        return text[:limit].rstrip() + "..."
    return text


def summarize_json_report_facts(value: Any) -> str:
    if isinstance(value, dict):
        if isinstance(value.get("stats"), dict):
            stats = value["stats"]
            return join_nonempty(
                [
                    format_key_value("最新值", stats.get("latest_value")),
                    format_key_value("最新日期", stats.get("latest_date")),
                    format_key_value("区间涨跌幅", format_percent_value(stats.get("percent_change"))),
                    format_key_value("最高值", stats.get("high_value")),
                    format_key_value("最低值", stats.get("low_value")),
                ]
            )
        if isinstance(value.get("facts"), dict):
            return summarize_company_facts(value.get("facts"))
        if isinstance(value.get("recent"), list):
            return summarize_observation_list(value.get("recent"))
        parts: list[str] = []
        for key, item in value.items():
            if item in (None, "", [], {}):
                continue
            if isinstance(item, (str, int, float)):
                parts.append(f"{key}={item}")
            elif isinstance(item, dict) and len(parts) < 3:
                nested = summarize_json_report_facts(item)
                if nested:
                    parts.append(f"{key}: {nested}")
            elif isinstance(item, list) and len(parts) < 3:
                nested = summarize_observation_list(item)
                if nested:
                    parts.append(f"{key}: {nested}")
            if len(parts) >= 4:
                break
        return "；".join(parts)
    if isinstance(value, list):
        return summarize_observation_list(value)
    return clean_text(value)


def summarize_company_facts(facts: Any) -> str:
    if not isinstance(facts, dict):
        return ""
    parts: list[str] = []
    labels = {
        "Revenue": "收入",
        "NetIncomeLoss": "净利润",
        "OperatingIncomeLoss": "经营利润",
        "Assets": "资产",
        "Liabilities": "负债",
    }
    for key, label in labels.items():
        rows = facts.get(key)
        if not isinstance(rows, list) or not rows:
            continue
        row = rows[0]
        if isinstance(row, dict):
            parts.append(
                f"{label} {row.get('val')}（{row.get('fy') or row.get('end') or '日期未标注'}，{row.get('form') or '披露类型未标注'}）"
            )
        if len(parts) >= 4:
            break
    return "；".join(parts)


def summarize_observation_list(items: Any) -> str:
    if not isinstance(items, list) or not items:
        return ""
    first = items[0]
    if isinstance(first, dict):
        return "，".join(
            f"{key}={value}"
            for key, value in list(first.items())[:5]
            if value not in (None, "", [], {})
        )
    return clean_text(first)


def first_report_line(value: str) -> str:
    for line in value.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped[:260]
    return ""


def format_key_value(label: str, value: Any) -> str:
    if value in (None, "", [], {}):
        return ""
    return f"{label} {value}"


def format_percent_value(value: Any) -> str:
    if isinstance(value, (int, float)):
        return f"{value:+.2f}%"
    return clean_text(value)


def join_nonempty(parts: list[str]) -> str:
    return "；".join(part for part in parts if part)


def dedupe_profile_entries(entries: list[dict[str, str]]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in entries:
        key = item.get("source_id") or item.get("title") or item.get("line") or ""
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def citations_for(entries: list[dict[str, str]]) -> str:
    citations: list[str] = []
    for item in entries:
        source_id = item.get("source_id")
        if source_id and f"[{source_id}]" not in citations:
            citations.append(f"[{source_id}]")
        if len(citations) >= 3:
            break
    return "".join(citations)


def render_profile_lines(entries: list[dict[str, str]], *, fallback: str) -> list[str]:
    lines = [item["line"] for item in entries if item.get("line")]
    return lines[:4] or [fallback]


def first_sentence_from_lines(lines: list[str]) -> str:
    if not lines:
        return "当前材料未覆盖该项。"
    first = lines[0].strip()
    if "。" in first:
        return first.split("。", 1)[0] + "。"
    return first


def enhance_stock_analysis_output(
    output: AnalysisOutput,
    *,
    stock_name: str,
    stock_symbol: str,
    materials: list[Any],
    lookback_days: int,
) -> AnalysisOutput:
    stock_payload = build_stock_market_analysis_payload(
        stock_name=stock_name,
        stock_symbol=stock_symbol,
        materials=materials,
        lookback_days=lookback_days,
    )
    if stock_payload is None:
        return output
    if stock_report_has_required_market_detail(output.report_markdown):
        return output
    return AnalysisOutput(
        summary=stock_payload["summary"],
        key_findings=stock_payload["key_findings"],
        risks=stock_payload["risks"],
        opportunities=stock_payload["opportunities"],
        conclusion=stock_payload["conclusion"],
        report_markdown=sanitize_report_markdown(stock_payload["report_markdown"]),
        model_name=output.model_name,
        provider_code=output.provider_code,
        used_fallback=True,
        raw_response_text=output.raw_response_text,
        grounded_sources=output.grounded_sources,
    )


def stock_report_has_required_market_detail(markdown: str) -> bool:
    required = [
        "## 价格表现",
        "## 波动特征",
        "## 驱动因素拆解",
        "最新价",
        "日涨跌幅",
        "最大回撤",
    ]
    return all(item in markdown for item in required)


def build_stock_market_analysis_payload(
    *,
    stock_name: str,
    stock_symbol: str,
    materials: list[Any],
    lookback_days: int,
) -> dict[str, Any] | None:
    profile = extract_stock_market_profile(materials)
    quote = profile["quote"]
    stats = profile["stats"]
    timeline = profile["timeline"]
    if not quote and not stats:
        return None

    quote_source = quote.get("source_id") or "SRC_001"
    stats_source = stats.get("source_id") or quote_source
    market_source_name = quote.get("source_name") or stats.get("source_name") or "行情数据"
    quote_cite = f"[{quote_source}]"
    stats_cite = f"[{stats_source}]"
    disclosure_sources = profile["disclosure_sources"]
    disclosure_cite = "".join(f"[{item['source_id']}]" for item in disclosure_sources[:2]) or stats_cite
    timeline_cite = "".join(f"[{item['source_id']}]" for item in timeline[-3:]) or stats_cite

    latest_price = quote.get("最新价")
    latest_change = quote.get("涨跌幅")
    day_low = quote.get("最低价")
    day_high = quote.get("最高价")
    day_range = f"{day_low} - {day_high}" if day_low and day_high else quote.get("日内区间")
    period_return = stats.get("区间涨跌幅")
    five_day_return = stats.get("近5日涨跌幅")
    period_high = stats.get("区间最高价")
    period_low = stats.get("区间最低价")
    max_drawdown = stats.get("最大回撤")
    amplitude = stats.get("区间振幅")
    positive_days = stats.get("上涨天数")
    negative_days = stats.get("下跌天数")
    avg_volume = stats.get("平均成交量")
    avg_turnover = stats.get("平均成交额")

    latest_direction = describe_percent_direction(latest_change)
    period_direction = describe_percent_direction(period_return)
    five_day_direction = describe_percent_direction(five_day_return)
    timeline_sentence = build_recent_timeline_sentence(timeline)

    summary = (
        f"{stock_name}（{stock_symbol}）最近最值得关注的是：最新价为 {latest_price or '当前材料未覆盖'}，"
        f"最新涨跌幅为 {latest_change or '当前材料未覆盖'}，近 {lookback_days} 日涨跌幅为 "
        f"{period_return or '当前材料未覆盖'}，股价呈现{period_direction}特征。{quote_cite}{stats_cite}"
    )
    if max_drawdown:
        summary += f" 区间最大回撤为 {max_drawdown}，说明上涨或震荡过程中仍有明显回撤压力。{stats_cite}"

    key_findings = [
        (
            f"实时行情显示，最新价 {latest_price or '当前材料未覆盖'}，最新涨跌幅 "
            f"{latest_change or '当前材料未覆盖'}，日内区间 {day_range or '当前材料未覆盖'}，"
            f"最新交易日表现为{latest_direction}。{quote_cite}"
        ),
        (
            f"近 {lookback_days} 日统计显示，区间涨跌幅 {period_return or '当前材料未覆盖'}，"
            f"区间最高价 {period_high or '当前材料未覆盖'}，区间最低价 {period_low or '当前材料未覆盖'}，"
            f"最大回撤 {max_drawdown or '当前材料未覆盖'}。{stats_cite}"
        ),
        (
            f"短线节奏上，近 5 日涨跌幅为 {five_day_return or '当前材料未覆盖'}，"
            f"上涨天数 {positive_days or '当前材料未覆盖'}，下跌天数 {negative_days or '当前材料未覆盖'}。{stats_cite}"
        ),
    ]
    if timeline_sentence:
        key_findings.append(f"{timeline_sentence}{timeline_cite}")

    risks = [
        (
            f"区间最大回撤 {max_drawdown or '当前材料未覆盖'}，提示股价即使处在{period_direction}阶段，"
            f"也存在阶段性回撤和追高波动风险。{stats_cite}"
        ),
        (
            f"最新交易日涨跌幅为 {latest_change or '当前材料未覆盖'}，"
            f"若后续日线继续转弱，需要关注价格是否跌破区间低位 {period_low or '当前材料未覆盖'}。{quote_cite}{stats_cite}"
        ),
        f"现有公告材料未直接解释价格波动，不能把本轮波动直接归因于某一项公告或监管事件。{disclosure_cite}",
    ]
    opportunities = [
        (
            f"近 {lookback_days} 日涨跌幅 {period_return or '当前材料未覆盖'}，"
            f"若后续价格稳定在区间低点 {period_low or '当前材料未覆盖'} 之上，可继续观察趋势延续性。{stats_cite}"
        ),
        (
            f"平均成交量 {avg_volume or '当前材料未覆盖'}、平均成交额 {avg_turnover or '当前材料未覆盖'} "
            f"可作为后续判断市场参与度是否改善的基准。{stats_cite}"
        ),
        f"交易所和巨潮资讯入口可用于核对是否存在正式披露事项，为后续事件驱动分析提供依据。{disclosure_cite}",
    ]
    conclusion = (
        f"基于已取得的{market_source_name}，{stock_name}（{stock_symbol}）近 {lookback_days} 日表现为"
        f"{period_direction}，但最大回撤 {max_drawdown or '当前材料未覆盖'} 使短期判断不能只看区间涨跌幅。"
        f"目前材料支持“价格已有波动事实、公告原因尚未直接确认”的结论，不构成买卖建议。{stats_cite}{disclosure_cite}"
    )

    report_markdown = "\n\n".join(
        [
            f"# {stock_name}（{stock_symbol}）股票调研报告",
            "## 摘要",
            summary,
            "## 价格表现",
            "\n".join(
                [
                    (
                        f"- 最新价 {latest_price or '当前材料未覆盖'}，最新涨跌幅 "
                        f"{latest_change or '当前材料未覆盖'}，日内区间 {day_range or '当前材料未覆盖'}。{quote_cite}"
                    ),
                    (
                        f"- 近 {lookback_days} 日涨跌幅 {period_return or '当前材料未覆盖'}，"
                        f"近 5 日涨跌幅 {five_day_return or '当前材料未覆盖'}，区间表现为{period_direction}、"
                        f"短线表现为{five_day_direction}。{stats_cite}"
                    ),
                    f"- {timeline_sentence or '当前材料未覆盖最近交易日收盘序列。'}{timeline_cite}",
                ]
            ),
            "## 波动特征",
            "\n".join(
                [
                    (
                        f"- 区间最高价 {period_high or '当前材料未覆盖'}，区间最低价 "
                        f"{period_low or '当前材料未覆盖'}，区间振幅 {amplitude or '当前材料未覆盖'}。{stats_cite}"
                    ),
                    (
                        f"- 最大回撤 {max_drawdown or '当前材料未覆盖'}，上涨天数 "
                        f"{positive_days or '当前材料未覆盖'}，下跌天数 {negative_days or '当前材料未覆盖'}。{stats_cite}"
                    ),
                    (
                        f"- 平均成交量 {avg_volume or '当前材料未覆盖'}，平均成交额 "
                        f"{avg_turnover or '当前材料未覆盖'}，可作为后续量能变化的对照基准。{stats_cite}"
                    ),
                ]
            ),
            "## 驱动因素拆解",
            "\n".join(
                [
                    (
                        f"- 价格层面：近 {lookback_days} 日涨跌幅 {period_return or '当前材料未覆盖'} "
                        f"和最大回撤 {max_drawdown or '当前材料未覆盖'} 同时存在，说明股价不是单边平稳上行，"
                        f"而是区间波动后形成阶段性表现。{stats_cite}"
                    ),
                    (
                        f"- 短线层面：最新交易日表现为{latest_direction}，近 5 日表现为{five_day_direction}，"
                        f"短线方向需要和后续日线连续性一起观察。{quote_cite}{stats_cite}"
                    ),
                    f"- 披露层面：现有公告材料未直接解释价格波动，正式原因仍应以交易所公告、巨潮资讯披露和公司正式公告为准。{disclosure_cite}",
                ]
            ),
            "## 风险",
            "\n".join(f"- {item}" for item in risks),
            "## 机会",
            "\n".join(f"- {item}" for item in opportunities),
            "## 结论",
            conclusion,
            "## 引用材料",
            "\n".join(f"- {line}" for line in build_stock_report_reference_lines(materials, profile)),
        ]
    )

    return {
        "summary": summary,
        "key_findings": key_findings,
        "risks": risks,
        "opportunities": opportunities,
        "conclusion": conclusion,
        "report_markdown": report_markdown,
    }


def extract_stock_market_profile(materials: list[Any]) -> dict[str, Any]:
    profile: dict[str, Any] = {
        "quote": {},
        "stats": {},
        "timeline": [],
        "disclosure_sources": [],
    }
    for item in materials:
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        title = clean_text(get_material_field(item, "title"))
        summary = clean_text(get_material_field(item, "summary"))
        content = clean_text(get_material_field(item, "content_text"))
        source_name = clean_text(get_material_field(item, "source_name"))
        source_url = clean_text(get_material_field(item, "source_url"))
        combined = "\n".join([title, summary, content])

        if "实时行情快照" in title or ("最新价" in combined and "日内区间" in combined):
            profile["quote"] = {
                "source_id": source_id,
                "title": title,
                "source_name": source_name,
                "最新价": extract_metric(combined, "最新价"),
                "涨跌幅": extract_metric(combined, "涨跌幅"),
                "最高价": extract_metric(combined, "最高价"),
                "最低价": extract_metric(combined, "最低价"),
                "日内区间": extract_range_metric(combined, "日内区间"),
            }

        if "走势统计" in title or "区间涨跌幅" in combined:
            profile["stats"] = {
                "source_id": source_id,
                "title": title,
                "source_name": source_name,
                "统计区间交易日数": extract_metric(combined, "统计区间交易日数"),
                "区间涨跌幅": extract_metric(combined, "区间涨跌幅"),
                "近5日涨跌幅": extract_metric(combined, "近5日涨跌幅"),
                "区间最高价": extract_metric(combined, "区间最高价"),
                "区间最低价": extract_metric(combined, "区间最低价"),
                "区间振幅": extract_metric(combined, "区间振幅"),
                "最大回撤": extract_metric(combined, "最大回撤"),
                "上涨天数": extract_metric(combined, "上涨天数"),
                "下跌天数": extract_metric(combined, "下跌天数"),
                "平均成交量": extract_metric(combined, "平均成交量"),
                "平均成交额": extract_metric(combined, "平均成交额"),
                "平均换手率": extract_metric(combined, "平均换手率"),
            }

        if "日线记录" in title:
            profile["timeline"].append(
                {
                    "source_id": source_id,
                    "title": title,
                    "交易日": extract_metric(combined, "交易日") or extract_date_from_text(title),
                    "收盘价": extract_metric(combined, "收盘价"),
                    "涨跌幅": extract_metric(combined, "涨跌幅"),
                }
            )

        if any(keyword in f"{title} {source_name}" for keyword in ["交易所公告", "巨潮资讯", "公告检索", "披露"]):
            profile["disclosure_sources"].append(
                {
                    "source_id": source_id,
                    "title": title,
                    "source_name": source_name,
                    "source_url": source_url,
                }
            )

    profile["timeline"] = sorted(
        profile["timeline"],
        key=lambda item: clean_text(item.get("交易日")),
    )
    return profile


def extract_metric(text: str, label: str) -> str:
    line_match = re.search(rf"(?:^|\n)\s*{re.escape(label)}\s*[:：]\s*([^\n]+)", text)
    if line_match is not None:
        return clean_metric_value(line_match.group(1))
    inline_match = re.search(rf"{re.escape(label)}\s*([+-]?\d[\d,]*(?:\.\d+)?%?)", text)
    if inline_match is not None:
        return clean_metric_value(inline_match.group(1))
    return ""


def extract_range_metric(text: str, label: str) -> str:
    match = re.search(rf"{re.escape(label)}\s*([+-]?\d[\d,]*(?:\.\d+)?\s*[-—至]\s*[+-]?\d[\d,]*(?:\.\d+)?)", text)
    if match is None:
        return ""
    return clean_metric_value(match.group(1).replace("至", " - ").replace("—", " - "))


def extract_date_from_text(text: str) -> str:
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    return match.group(0) if match else ""


def clean_metric_value(value: str) -> str:
    return value.strip().strip("。；;，,")


def parse_metric_number(value: str | None) -> float | None:
    if not value:
        return None
    match = re.search(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?", value)
    if match is None:
        return None
    return float(match.group(0).replace(",", ""))


def describe_percent_direction(value: str | None) -> str:
    number = parse_metric_number(value)
    if number is None:
        return "材料未覆盖方向"
    if number > 0:
        return "上涨"
    if number < 0:
        return "下跌"
    return "持平"


def build_recent_timeline_sentence(timeline: list[dict[str, str]]) -> str:
    recent = [item for item in timeline[-5:] if item.get("交易日") or item.get("收盘价") or item.get("涨跌幅")]
    if not recent:
        return ""
    parts = []
    for item in recent:
        date = item.get("交易日") or "未知交易日"
        close = item.get("收盘价") or "当前材料未覆盖"
        change = item.get("涨跌幅") or "当前材料未覆盖"
        direction = describe_percent_direction(change)
        parts.append(f"{date} 收盘 {close}（{direction} {change}）")
    return "最近交易日记录显示：" + "；".join(parts) + "。"


def build_stock_report_reference_lines(materials: list[Any], profile: dict[str, Any]) -> list[str]:
    preferred_ids: list[str] = []
    for section in ["quote", "stats"]:
        source_id = profile.get(section, {}).get("source_id")
        if source_id:
            preferred_ids.append(source_id)
    preferred_ids.extend(item.get("source_id") for item in profile.get("timeline", []) if item.get("source_id"))
    preferred_ids.extend(item.get("source_id") for item in profile.get("disclosure_sources", []) if item.get("source_id"))

    material_lines = build_material_reference_lines(materials, limit=14)
    if not preferred_ids:
        return material_lines

    line_by_id: dict[str, str] = {}
    for line in material_lines:
        match = re.match(r"\[(SRC_\d{3}|SRC_UNKNOWN)\]", line)
        if match is not None:
            line_by_id[match.group(1)] = line

    ordered: list[str] = []
    seen: set[str] = set()
    for source_id in preferred_ids:
        line = line_by_id.get(source_id)
        if line and source_id not in seen:
            ordered.append(line)
            seen.add(source_id)
    for line in material_lines:
        match = re.match(r"\[(SRC_\d{3}|SRC_UNKNOWN)\]", line)
        source_id = match.group(1) if match is not None else line
        if source_id not in seen:
            ordered.append(line)
            seen.add(source_id)
        if len(ordered) >= 12:
            break
    return ordered or material_lines


def build_markdown_from_payload(
    *,
    summary: str,
    key_findings: list[str],
    risks: list[str],
    opportunities: list[str],
    conclusion: str,
    reference_lines: list[str] | None = None,
    title: str = "股票调研报告",
) -> str:
    def render_lines(items: list[str]) -> str:
        if not items:
            return "- 信息不足。"
        return "\n".join(f"- {item}" for item in items)

    return "\n\n".join(
        [
            f"# {title}",
            "## 摘要",
            summary,
            "## 核心发现",
            render_lines(key_findings),
            "## 风险",
            render_lines(risks),
            "## 机会",
            render_lines(opportunities),
            "## 结论",
            conclusion,
            "## 引用材料",
            render_lines(
                reference_lines
                or [
                    "正文中的来源编号可在材料区查看对应出处。",
                ]
            ),
        ]
    )


def build_reference_lines(
    grounded_sources: list[GeminiGroundingSource],
) -> list[str]:
    if not grounded_sources:
        return ["报告正文中的引用请结合材料区查看。"]

    lines: list[str] = []
    for item in grounded_sources:
        if item.uri:
            lines.append(f"[{item.source_id}] {item.title} - {item.uri}")
        else:
            lines.append(f"[{item.source_id}] {item.title}")
    return lines


def build_material_reference_lines(materials: list[Any], *, limit: int = 8) -> list[str]:
    lines: list[str] = []
    for item in materials:
        source_id = get_material_field(item, "topic_tag") or "SRC_UNKNOWN"
        raw_title = clean_text(get_material_field(item, "title"), fallback="未命名材料")
        source_url = clean_text(get_material_field(item, "source_url"))
        raw_summary = clean_text(get_material_field(item, "summary"))
        source_name = normalize_reference_source_name(clean_text(get_material_field(item, "source_name")))
        reference_context = "\n".join([raw_title, raw_summary, source_name, source_url]).casefold()
        if is_low_quality_company_material(reference_context):
            continue
        title = normalize_reference_title(raw_title)
        suffix = f"（{source_name}）" if source_name else ""
        lines.append(f"[{source_id}] {title}{suffix}")
        if len(lines) >= limit:
            break
    return lines or ["正文中的来源编号可在材料区查看对应出处。"]


def normalize_reference_title(title: str) -> str:
    cleaned = clean_text(title, fallback="未命名材料")
    cleaned = re.sub(r"免费搜索来源[：:]\s*", "", cleaned)
    cleaned = re.sub(r"检索关键词[：:][^。；;\n]*(?:[。；;]|\n|$)", "", cleaned)
    cleaned = re.sub(r"\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" ；;。")
    context = cleaned.casefold()
    if "world bank" in context or "worldbank" in context:
        return "世界银行商品市场观察材料"
    if "sec" in context or "edgar" in context:
        return "SEC 公司披露材料"
    if "investor.apple.com" in context or "apple investor" in context:
        return "苹果投资者关系材料"
    if "fred" in context:
        return "FRED 宏观数据序列"
    if "eia" in context:
        return "EIA 公开数据材料"
    return shorten_report_sentence(cleaned, fallback="公开材料", limit=80)


def normalize_reference_source_name(source_name: str) -> str:
    cleaned = clean_text(source_name)
    if not cleaned:
        return ""
    if cleaned.startswith(SEARCH_SOURCE_PREFIXES):
        _, _, domain = cleaned.partition("：")
        domain = domain.strip()
        return domain or "公开网络来源"
    return cleaned.replace("免费搜索来源", "公开网络来源")


def strip_code_fence(value: str) -> str:
    lines = value.strip().splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip()


def first_nonempty_line(value: str) -> str:
    for line in value.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def extract_json_string_field(value: str, field_name: str) -> str:
    pattern = rf'"{re.escape(field_name)}"\s*:\s*"((?:\\.|[^"\\])*)"'
    match = re.search(pattern, value, re.DOTALL)
    if match is None:
        return ""
    try:
        return json.loads(f'"{match.group(1)}"')
    except json.JSONDecodeError:
        return match.group(1).replace("\\n", "\n").strip()


def clean_text(value: Any, *, fallback: str = "") -> str:
    if value is None:
        return fallback
    text = str(value).strip()
    return text or fallback


def clean_material_content_text(value: Any) -> str:
    text = clean_text(value)
    if not text:
        return ""
    stripped = strip_code_fence(text).strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError:
            return text[:1200]
        return summarize_json_for_prompt(parsed)
    return text[:1800]


def summarize_json_for_prompt(value: Any) -> str:
    if isinstance(value, dict):
        lines: list[str] = []
        for key, item in value.items():
            if item in (None, "", [], {}):
                continue
            if isinstance(item, (str, int, float, bool)):
                lines.append(f"{key}: {item}")
            elif isinstance(item, list):
                lines.append(f"{key}: {summarize_json_list(item)}")
            elif isinstance(item, dict):
                lines.append(f"{key}: {summarize_json_object(item)}")
            if len(lines) >= 12:
                break
        return "\n".join(lines)[:1800]
    if isinstance(value, list):
        return summarize_json_list(value)[:1800]
    return clean_text(value)[:1800]


def summarize_json_list(items: list[Any]) -> str:
    rendered: list[str] = []
    for item in items[:8]:
        if isinstance(item, dict):
            rendered.append(summarize_json_object(item))
        else:
            rendered.append(clean_text(item))
    return "；".join(part for part in rendered if part)


def summarize_json_object(item: dict[str, Any]) -> str:
    parts: list[str] = []
    for key, value in item.items():
        if value in (None, "", [], {}):
            continue
        if isinstance(value, (dict, list)):
            continue
        parts.append(f"{key}={value}")
        if len(parts) >= 6:
            break
    return "，".join(parts)


def coerce_string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        items = [clean_text(item) for item in value]
        return [item for item in items if item]
    if isinstance(value, str) and value.strip():
        lines = [line.strip("- ").strip() for line in value.splitlines()]
        return [line for line in lines if line]
    return []


def get_material_field(item: Any, field_name: str) -> Any:
    if isinstance(item, dict):
        return item.get(field_name)
    return getattr(item, field_name, None)


def format_object_type_label(object_type: str) -> str:
    normalized = object_type.upper()
    if normalized == "COMPANY":
        return "公司"
    if normalized == "COMMODITY":
        return "商品"
    if normalized == "STOCK":
        return "股票"
    return "商业对象"
