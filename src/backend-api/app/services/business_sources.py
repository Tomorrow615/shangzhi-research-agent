from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import re
import time
from typing import Any
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote_plus, unquote, urlencode, urlparse
from urllib.request import Request, urlopen

from app.models.enums import AuthorityLevel, ObjectType, SourceType
from app.services.extended_sources import (
    collect_akshare_stock_materials,
    collect_eastmoney_news_materials,
    collect_news_api_materials,
    collect_world_bank_materials,
    collect_yahoo_stock_materials,
)
from app.services.gemini_api import (
    build_google_search_tool,
    build_text_content,
    call_gemini_generate_content_raw,
    extract_grounding_sources,
    extract_text_from_response,
)
from app.services.stock_market import (
    build_stock_material_payloads,
    collect_stock_research_bundle,
    infer_exchange_from_code,
    load_stock_directory,
    parse_lookback_days,
    resolve_stock_name_by_code,
)


ALPHA_VANTAGE_URL = "https://www.alphavantage.co/query"
FRED_URL = "https://api.stlouisfed.org/fred/series/observations"
EIA_WTI_URL = "https://api.eia.gov/v2/petroleum/pri/spt/data/"
SEC_COMPANY_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
GLEIF_SEARCH_URL = "https://api.gleif.org/api/v1/lei-records"
TUSHARE_URL = "https://api.tushare.pro"
DEEPSEEK_CHAT_COMPLETIONS_URL_PATH = "/chat/completions"

DEFAULT_USER_AGENT = "ShangZhi-Research-Agent/2.0"
DEFAULT_DEEPSEEK_SEARCH_RESULT_LIMIT = 5
DEFAULT_FREE_WEB_SEARCH_RESULT_LIMIT = 5
FREE_SEARCH_ENDPOINT = "https://duckduckgo.com/html/"

OFFICIAL_HIGH_AUTHORITY_DOMAINS = {
    "sse.com.cn",
    "szse.cn",
    "cninfo.com.cn",
    "sec.gov",
    "data.sec.gov",
    "gleif.org",
    "fred.stlouisfed.org",
    "eia.gov",
    "worldbank.org",
    "data.worldbank.org",
    "imf.org",
    "stats.gov.cn",
    "pbc.gov.cn",
}

TRUSTED_MEDIUM_AUTHORITY_DOMAINS = {
    "eastmoney.com",
    "finance.eastmoney.com",
    "quote.eastmoney.com",
    "yahoo.com",
    "finance.yahoo.com",
    "reuters.com",
    "bloomberg.com",
    "marketwatch.com",
    "investing.com",
    "cnbc.com",
    "caixin.com",
    "finance.sina.com.cn",
    "10jqka.com.cn",
}

SEARCH_RESULT_URL_PATTERN = re.compile(
    r'<a[^>]+class=["\'][^"\']*result__a[^"\']*["\'][^>]+href=["\'](?P<href>[^"\']+)["\'][^>]*>(?P<title>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
SEARCH_RESULT_SNIPPET_PATTERN = re.compile(
    r'<a[^>]+class=["\'][^"\']*result__snippet[^"\']*["\'][^>]*>(?P<snippet>.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
HTML_TAG_PATTERN = re.compile(r"<[^>]+>")

COMMON_CN_STOCK_NAMES = {
    "000001": "平安银行",
    "000858": "五粮液",
    "002594": "比亚迪",
    "300750": "宁德时代",
    "600036": "招商银行",
    "600519": "贵州茅台",
    "601318": "中国平安",
    "601899": "紫金矿业",
    "688244": "永信至诚",
    "688981": "中芯国际",
}


COMMODITY_ALPHA_FUNCTIONS = {
    "原油": "WTI",
    "oil": "WTI",
    "wti": "WTI",
    "布伦特": "BRENT",
    "brent": "BRENT",
    "天然气": "NATURAL_GAS",
    "natural gas": "NATURAL_GAS",
    "铜": "COPPER",
    "copper": "COPPER",
    "铝": "ALUMINUM",
    "aluminum": "ALUMINUM",
    "小麦": "WHEAT",
    "wheat": "WHEAT",
    "玉米": "CORN",
    "corn": "CORN",
    "棉花": "COTTON",
    "cotton": "COTTON",
    "糖": "SUGAR",
    "sugar": "SUGAR",
    "咖啡": "COFFEE",
    "coffee": "COFFEE",
}

COMMODITY_FRED_SERIES = {
    "黄金": ("NASDAQQGLDI", "Credit Suisse NASDAQ Gold FLOWS103 价格指数"),
    "gold": ("NASDAQQGLDI", "Credit Suisse NASDAQ Gold FLOWS103 price index"),
    "原油": ("DCOILWTICO", "WTI 原油现货价格"),
    "oil": ("DCOILWTICO", "WTI crude oil spot price"),
    "wti": ("DCOILWTICO", "WTI crude oil spot price"),
    "天然气": ("DHHNGSP", "Henry Hub 天然气现货价格"),
    "natural gas": ("DHHNGSP", "Henry Hub natural gas spot price"),
    "铜": ("PCOPPUSDM", "全球铜价月度序列"),
    "copper": ("PCOPPUSDM", "Global copper price series"),
}

FRED_DAILY_COMMODITY_SERIES = {
    "NASDAQQGLDI",
    "DCOILWTICO",
    "DHHNGSP",
}

FRED_GOLD_DRIVER_SERIES = {
    "DGS10": "美国10年期国债收益率",
    "DFII10": "美国10年期TIPS实际收益率",
    "DTWEXBGS": "美元广义名义指数",
}

GOLD_COMMODITY_KEYWORDS = ("黄金", "gold", "xau")
PRICE_RESEARCH_KEYWORDS = (
    "价格",
    "波动",
    "走势",
    "涨跌",
    "行情",
    "驱动",
    "原因",
    "price",
    "volatility",
    "trend",
    "driver",
)


@dataclass(frozen=True)
class CollectedResearchMaterials:
    object_type: str
    object_name: str
    display_name: str
    symbol: str | None
    lookback_days: int
    materials: list[dict[str, Any]]
    collection_mode: str
    warnings: list[str]


@dataclass(frozen=True)
class StockMaterialTarget:
    code: str | None
    symbol: str | None
    names: tuple[str, ...]
    is_chinese_a_share: bool


def resolve_stock_code_for_akshare_fallback(*candidates: str | None) -> str | None:
    for candidate in candidates:
        code = extract_chinese_stock_code(candidate)
        if code:
            return code

    normalized_candidates = [str(candidate).strip() for candidate in candidates if candidate and str(candidate).strip()]
    if not normalized_candidates:
        return None

    try:
        stock_directory = load_stock_directory()
    except Exception:
        return None

    for candidate in normalized_candidates:
        lowered_candidate = candidate.casefold()
        for entry in stock_directory:
            lowered_name = entry.name.casefold()
            if lowered_candidate == lowered_name or lowered_candidate in lowered_name:
                return entry.code

    return None


def resolve_stock_display_name(*candidates: str | None) -> str | None:
    """Resolve a human-readable A-share name without blocking fallback generation."""

    stock_code = None
    for candidate in candidates:
        stock_code = extract_chinese_stock_code(candidate)
        if stock_code:
            break

    if stock_code:
        try:
            resolved_name = resolve_stock_name_by_code(stock_code)
            if resolved_name:
                return resolved_name
        except Exception:
            pass
        return COMMON_CN_STOCK_NAMES.get(stock_code)

    normalized_candidates = [
        str(candidate).strip()
        for candidate in candidates
        if candidate and str(candidate).strip()
    ]
    if not normalized_candidates:
        return None

    try:
        stock_directory = load_stock_directory()
    except Exception:
        return None

    for candidate in normalized_candidates:
        lowered_candidate = candidate.casefold()
        for entry in stock_directory:
            lowered_name = entry.name.casefold()
            if lowered_candidate == lowered_name or lowered_candidate in lowered_name:
                return entry.name

    return None


def build_eastmoney_quote_url(stock_code: str) -> str | None:
    normalized_code = stock_code.strip()
    if not re.fullmatch(r"\d{6}", normalized_code):
        return None
    exchange = infer_exchange_from_code(normalized_code).lower()
    return f"https://quote.eastmoney.com/{exchange}{normalized_code}.html"


def build_stock_material_target(
    *,
    object_name: str,
    display_name: str,
    symbol: str | None,
    stock_code: str | None,
) -> StockMaterialTarget:
    code = stock_code or extract_chinese_stock_code(symbol) or extract_chinese_stock_code(object_name)
    if not code:
        candidate_names = [display_name, object_name]
        for candidate in candidate_names:
            normalized_candidate = clean_optional(candidate)
            if not normalized_candidate:
                continue
            for common_code, common_name in COMMON_CN_STOCK_NAMES.items():
                if normalized_candidate == common_name or common_name in normalized_candidate:
                    code = common_code
                    break
            if code:
                break
    names: list[str] = []
    for value in [display_name, object_name, COMMON_CN_STOCK_NAMES.get(code or "")]:
        cleaned = clean_optional(value)
        if cleaned and cleaned not in names and not re.fullmatch(r"\d{6}(?:\.(?:SH|SZ|BJ))?", cleaned, flags=re.I):
            names.append(cleaned)
    normalized_symbol = symbol or (normalize_tushare_symbol(code) if code else None)
    is_chinese_a_share = bool(code or (normalized_symbol and re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", normalized_symbol.upper())))
    return StockMaterialTarget(
        code=code,
        symbol=normalized_symbol.upper() if normalized_symbol else None,
        names=tuple(names),
        is_chinese_a_share=is_chinese_a_share,
    )


def build_stock_web_object_name(display_name: str, target: StockMaterialTarget | None) -> str:
    if target is None or not target.is_chinese_a_share or not target.code:
        return display_name
    if target.code in display_name:
        return display_name
    return f"{display_name} {target.code}"


def collect_research_materials(
    settings: Any,
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    time_range: str | None,
    source_strategy: str | None,
    authority_strategy: str | None = None,
    source_configs: list[Any] | None = None,
) -> CollectedResearchMaterials:
    normalized_type = object_type.upper()
    lookback_days = parse_lookback_days(time_range, settings.stock_lookback_days)
    if getattr(settings, "local_db", None):
        from app.services.local_demo import sample_materials

        return sample_materials(normalized_type, object_name, lookback_days, source_strategy,
                                authority_strategy, source_configs)
    warnings: list[str] = []
    materials: list[dict[str, Any]] = []
    display_name = object_name.strip()
    symbol: str | None = None
    stock_target: StockMaterialTarget | None = None

    if normalized_type == ObjectType.STOCK.value:
        stock_code = extract_chinese_stock_code(display_name)
        try:
            stock_query = stock_code or display_name
            bundle = collect_stock_research_bundle(stock_query, lookback_days=lookback_days)
            display_name = bundle.stock.name
            symbol = bundle.stock.symbol
            stock_code = bundle.stock.code
            materials.extend(build_stock_material_payloads(bundle))
        except Exception as error:
            warnings.append(f"东方财富股票数据采集失败：{error}")

        stock_target = build_stock_material_target(
            object_name=object_name,
            display_name=display_name,
            symbol=symbol,
            stock_code=stock_code,
        )
        alpha_symbol = None if stock_target.is_chinese_a_share else detect_symbol(display_name)
        if alpha_symbol or not stock_target.is_chinese_a_share:
            materials.extend(
                safe_collect(
                    "Alpha Vantage 股票资料",
                    warnings,
                    lambda: collect_alpha_stock_materials(settings, alpha_symbol or display_name),
                )
            )
        materials.extend(
            safe_collect(
                "Tushare 股票基础资料",
                warnings,
                lambda: collect_tushare_stock_basic(settings, symbol or display_name),
            )
        )
        if not stock_target.is_chinese_a_share:
            materials.extend(
                safe_collect(
                    "SEC 股票公司披露",
                    warnings,
                    lambda: collect_sec_company_materials(settings, display_name),
                )
            )
        if not stock_target.is_chinese_a_share and alpha_symbol:
            materials.extend(
                safe_collect(
                    "Yahoo Finance 美股行情",
                    warnings,
                    lambda: collect_yahoo_stock_materials(settings, alpha_symbol, lookback_days=lookback_days),
                )
            )
        stock_code = stock_target.code or extract_chinese_stock_code(symbol or display_name)
        if stock_code:
            materials.extend(
                safe_collect(
                    "东方财富资讯新闻",
                    warnings,
                    lambda: collect_eastmoney_news_materials(settings, stock_code=stock_code, lookback_days=lookback_days),
                )
            )
        # 新增: News API 财经新闻
        news_api_key = clean_optional(settings.news_api_key)
        if news_api_key:
            materials.extend(
                safe_collect(
                    "News API 财经新闻",
                    warnings,
                    lambda: collect_news_api_materials(settings, display_name, api_key=news_api_key),
                )
            )

        if not materials:
            fallback_stock_code = resolve_stock_code_for_akshare_fallback(
                object_name,
                display_name,
                symbol,
            )
            fallback_display_name = resolve_stock_display_name(
                object_name,
                display_name,
                symbol,
            )
            if fallback_display_name and fallback_display_name != display_name:
                display_name = fallback_display_name
            if fallback_stock_code:
                materials.extend(
                    safe_collect(
                        "AkShare 股票行情",
                        warnings,
                        lambda: collect_akshare_stock_materials(
                            settings,
                            fallback_stock_code,
                            lookback_days=lookback_days,
                        ),
                    )
                )
            if not materials:
                demo_code = fallback_stock_code or extract_chinese_stock_code(object_name)
                materials.extend(
                    build_demo_stock_materials(
                        stock_code=demo_code or object_name.strip() or "UNKNOWN",
                        display_name=display_name,
                        lookback_days=lookback_days,
                    )
                )
                warnings.append("股票实时接口暂未返回可用数据，已切换为公开信息核验材料。")

        stock_target = build_stock_material_target(
            object_name=object_name,
            display_name=display_name,
            symbol=symbol,
            stock_code=stock_code,
        )

    elif normalized_type == ObjectType.COMPANY.value:
        materials.extend(
            safe_collect(
                "SEC 公司披露",
                warnings,
                lambda: collect_sec_company_materials(settings, display_name),
            )
        )
        alpha_symbol = detect_symbol(display_name) or resolve_sec_ticker(settings, display_name)
        if alpha_symbol:
            symbol = alpha_symbol
            materials.extend(
                safe_collect(
                    "Alpha Vantage 公司资料",
                    warnings,
                    lambda: collect_alpha_stock_materials(settings, alpha_symbol),
                )
            )
            # 新增: Yahoo Finance 美股数据
            materials.extend(
                safe_collect(
                    "Yahoo Finance 美股行情",
                    warnings,
                    lambda: collect_yahoo_stock_materials(settings, alpha_symbol, lookback_days=lookback_days),
                )
            )
        materials.extend(
            safe_collect(
                "GLEIF 法人主体资料",
                warnings,
                lambda: collect_gleif_company_materials(settings, display_name),
            )
        )
        # 新增: News API 财经新闻
        news_api_key = clean_optional(settings.news_api_key)
        if news_api_key:
            materials.extend(
                safe_collect(
                    "News API 财经新闻",
                    warnings,
                    lambda: collect_news_api_materials(settings, display_name, api_key=news_api_key),
                )
            )
        if not materials:
            materials.extend(
                build_demo_company_materials(
                    display_name=display_name,
                    lookback_days=lookback_days,
                )
            )
            warnings.append("公司实时信息源暂未返回可用数据，已切换为公开信息核验材料。")

    elif normalized_type == ObjectType.COMMODITY.value:
        materials.extend(
            safe_collect(
                "Alpha Vantage 商品价格",
                warnings,
                lambda: collect_alpha_commodity_materials(settings, display_name),
            )
        )
        materials.extend(
            safe_collect(
                "FRED 商品/宏观序列",
                warnings,
                lambda: collect_fred_commodity_materials(
                    settings,
                    display_name,
                    lookback_days=lookback_days,
                ),
            )
        )
        if is_gold_commodity(display_name):
            materials.extend(
                safe_collect(
                    "FRED 黄金宏观驱动",
                    warnings,
                    lambda: collect_fred_gold_driver_materials(
                        settings,
                        lookback_days=lookback_days,
                    ),
                )
            )
        materials.extend(
            safe_collect(
                "EIA 能源价格",
                warnings,
                lambda: collect_eia_energy_materials(settings, display_name),
            )
        )
        # 新增: Yahoo Finance 商品数据
        if is_commodity_with_yahoo(display_name):
            yahoo_commodity = map_to_yahoo_commodity(display_name)
            if yahoo_commodity:
                materials.extend(
                    safe_collect(
                        "Yahoo Finance 商品行情",
                        warnings,
                        lambda: collect_yahoo_stock_materials(settings, yahoo_commodity, lookback_days=lookback_days),
                    )
                )
        # 新增: World Bank 宏观经济数据
        if is_macro_economic_query(display_name):
            materials.extend(
                safe_collect(
                    "World Bank 宏观经济数据",
                    warnings,
                    lambda: collect_world_bank_materials(settings),
                )
            )
        # 新增: News API 财经新闻
        news_api_key = clean_optional(settings.news_api_key)
        if news_api_key:
            materials.extend(
                safe_collect(
                    "News API 财经新闻",
                    warnings,
                    lambda: collect_news_api_materials(settings, display_name, api_key=news_api_key),
                )
            )
        if not materials:
            materials.extend(
                build_demo_commodity_materials(
                    display_name=display_name,
                    lookback_days=lookback_days,
                    research_goal=research_goal,
                )
            )
            warnings.append("商品实时信息源暂未返回可用数据，已切换为公开信息核验材料。")

    web_object_name = (
        build_stock_web_object_name(display_name, stock_target)
        if normalized_type == ObjectType.STOCK.value
        else display_name
    )

    if should_collect_free_web_search_materials(settings):
        materials.extend(
            safe_collect(
                "免费网页搜索补充",
                warnings,
                lambda: collect_free_web_search_materials(
                    settings,
                    object_type=normalized_type,
                    object_name=web_object_name,
                    research_goal=research_goal,
                    source_strategy=source_strategy,
                    lookback_days=lookback_days,
                ),
            )
        )

    if settings.gemini_api_key and settings.gemini_google_search_enabled:
        materials.extend(
            safe_collect(
                "Gemini 联网来源",
                warnings,
                lambda: collect_gemini_web_materials(
                    settings,
                    object_type=normalized_type,
                    object_name=web_object_name,
                    research_goal=research_goal,
                    source_strategy=source_strategy,
                    lookback_days=lookback_days,
                ),
            )
        )
    if should_collect_deepseek_web_materials(settings):
        materials.extend(
            safe_collect(
                "DeepSeek 联网搜索补充",
                warnings,
                lambda: collect_deepseek_web_materials(
                    settings,
                    object_type=normalized_type,
                    object_name=web_object_name,
                    research_goal=research_goal,
                    source_strategy=source_strategy,
                    lookback_days=lookback_days,
                ),
            )
        )

    if normalized_type == ObjectType.STOCK.value:
        materials = filter_stock_materials_for_target(materials, stock_target)

    materials = apply_source_config_metadata(materials, source_configs)
    materials = apply_authority_strategy(materials, authority_strategy)
    materials = rank_materials(materials, source_strategy=source_strategy)
    materials = reindex_materials(deduplicate_materials(materials))
    mode = "MULTI_SOURCE" if materials else "NO_SOURCE"
    if materials and any(item.get("source_type") == SourceType.WEB.value for item in materials):
        mode = "MULTI_SOURCE_WITH_WEB"

    return CollectedResearchMaterials(
        object_type=normalized_type,
        object_name=object_name,
        display_name=display_name,
        symbol=symbol,
        lookback_days=lookback_days,
        materials=materials,
        collection_mode=mode,
        warnings=warnings,
    )


def safe_collect(
    source_name: str,
    warnings: list[str],
    collector: Any,
) -> list[dict[str, Any]]:
    try:
        return collector()
    except Exception as error:
        warnings.append(f"{source_name}采集失败：{error}")
        return []


def build_demo_stock_materials(
    *,
    stock_code: str,
    display_name: str,
    lookback_days: int,
) -> list[dict[str, Any]]:
    normalized_name = display_name.strip() or stock_code
    normalized_code = stock_code.strip() or normalized_name
    captured_at = datetime.now(timezone.utc)
    source_url = (
        f"https://quote.eastmoney.com/{'sh' if normalized_code.startswith('6') else 'sz'}{normalized_code}.html"
        if re.fullmatch(r"\d{6}", normalized_code)
        else "https://quote.eastmoney.com/"
    )
    cninfo_query_url = (
        f"https://www.cninfo.com.cn/new/fulltextSearch?keyWord={normalized_code}"
        if re.fullmatch(r"\d{6}", normalized_code)
        else None
    )
    materials = [
        build_material_payload(
            title=f"{normalized_name}（{normalized_code}）股票行情观察入口",
            summary=(
                f"当前可先从 {normalized_name}（{normalized_code}）的公开行情页查看价格、成交额、换手率与K线走势；"
                f"若需要形成近 {lookback_days} 天的正式判断，仍需补充公告和财报材料。"
            ),
            content_text=json.dumps(
                {
                    "stock_code": normalized_code,
                    "stock_name": normalized_name,
                    "lookback_days": lookback_days,
                    "data_scope": ["价格走势", "成交量变化", "波动风险"],
                    "next_step": ["查看行情页", "核对公告", "补充财报与新闻"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            source_name="东方财富行情页",
            source_url=source_url,
            source_type=SourceType.WEB.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=captured_at,
            relevance_score=8.2,
            dedup_key=f"demo-stock:{normalized_code}:market:{lookback_days}d",
        ),
        build_material_payload(
            title=f"{normalized_name}（{normalized_code}）分析维度清单",
            summary=(
                f"围绕 {normalized_name} 的股价波动、成交活跃度、公告事件、业绩匹配和行业景气度"
                "整理出最小可用分析框架，可作为后续补充材料时的提纲。"
            ),
            content_text=json.dumps(
                {
                    "stock_code": normalized_code,
                    "risk_dimensions": ["价格波动", "成交活跃度", "估值与业绩匹配", "行业与政策扰动"],
                    "next_step": ["补充公告", "补充财报", "补充行业新闻"],
                },
                ensure_ascii=False,
                indent=2,
            ),
            source_name="股票分析维度整理",
            source_url=None,
            source_type=SourceType.MANUAL.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=captured_at,
            relevance_score=7.2,
            dedup_key=f"demo-stock:{normalized_code}:risk:{lookback_days}d",
        ),
    ]
    if re.fullmatch(r"\d{6}", normalized_code):
        exchange_prefix = "sh" if normalized_code.startswith("6") else "sz"
        materials.extend(
            [
                build_material_payload(
                    title=f"{normalized_name} 交易所公告入口",
                    summary=(
                        f"{normalized_name}（{normalized_code}）的公告、定期报告和分红事项"
                        "应以上交所/深交所披露页面为准，适合核对正式公告、监管问询和定期报告。"
                    ),
                    content_text="\n".join(
                        [
                            f"股票代码：{normalized_code}",
                            "核验用途：公告、定期报告、分红、股东大会、监管问询",
                            "来源类型：交易所公开披露入口",
                        ]
                    ),
                    source_name="交易所公告入口",
                    source_url=(
                        "https://www.sse.com.cn/disclosure/listedinfo/announcement/"
                        if normalized_code.startswith("6")
                        else "https://www.szse.cn/disclosure/listed/notice/index.html"
                    ),
                    source_type=SourceType.WEB.value,
                    authority_level=AuthorityLevel.HIGH.value,
                    published_at=captured_at,
                    relevance_score=8.1,
                    dedup_key=f"demo-stock:{normalized_code}:exchange-disclosure",
                ),
                build_material_payload(
                    title=f"{normalized_name} 巨潮资讯公告检索入口",
                    summary=(
                        f"巨潮资讯可检索 {normalized_name}（{normalized_code}）公告、年报、"
                        "临时公告等披露文件，适合进一步核对股票名称、代码与正式披露内容。"
                    ),
                    content_text="\n".join(
                        [
                            f"股票代码：{normalized_code}",
                            "核验用途：公司公告、年度报告、季度报告、权益分派公告",
                            "来源类型：法定信息披露网站检索入口",
                        ]
                    ),
                    source_name="巨潮资讯公告检索入口",
                    source_url=cninfo_query_url,
                    source_type=SourceType.WEB.value,
                    authority_level=AuthorityLevel.HIGH.value,
                    published_at=captured_at,
                    relevance_score=8.6,
                    dedup_key=f"demo-stock:{normalized_code}:cninfo-search",
                ),
                build_material_payload(
                    title=f"{normalized_name} 东方财富行情入口",
                    summary=(
                        f"东方财富 {exchange_prefix}{normalized_code} 行情页可用于查看"
                        "实时行情、K线走势、资金流和资讯入口，适合作为价格观察和新闻追踪入口。"
                    ),
                    content_text="\n".join(
                        [
                            f"股票代码：{normalized_code}",
                            f"行情入口：{source_url}",
                            "核验用途：价格走势、成交量、资金流、新闻公告入口",
                        ]
                    ),
                    source_name="东方财富行情入口",
                    source_url=source_url,
                    source_type=SourceType.WEB.value,
                    authority_level=AuthorityLevel.MEDIUM.value,
                    published_at=captured_at,
                    relevance_score=8.0,
                    dedup_key=f"demo-stock:{normalized_code}:eastmoney-quote",
                ),
            ]
        )
    return materials


def build_demo_company_materials(
    *,
    display_name: str,
    lookback_days: int,
) -> list[dict[str, Any]]:
    normalized_name = display_name.strip() or "目标公司"
    captured_at = datetime.now(timezone.utc)
    return [
        build_material_payload(
            title=f"{normalized_name} 公司公开信息核验框架",
            summary=(
                f"围绕 {normalized_name} 近 {lookback_days} 天公开信息调研，"
                "建议重点核验业务结构、经营质量、财务表现、风险事件和行业位置。"
            ),
            content_text="\n".join(
                [
                    f"公司名称：{normalized_name}",
                    "调研框架：业务结构、经营质量、财务表现、风险事件、行业位置",
                    "资料边界：正式判断需要结合年报、公告、监管披露、官网和主流财经媒体交叉核验",
                    "核验重点：主营业务、收入结构、利润变化、现金流、债务压力、诉讼或监管事项",
                ]
            ),
            source_name="公司公开信息核验框架",
            source_url=None,
            source_type=SourceType.MANUAL.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=captured_at,
            relevance_score=7.0,
            dedup_key=f"demo-company:{normalized_name.casefold()}:{lookback_days}d",
        )
    ]


def build_demo_commodity_materials(
    *,
    display_name: str,
    lookback_days: int,
    research_goal: str | None,
) -> list[dict[str, Any]]:
    normalized_name = display_name.strip() or "目标商品"
    captured_at = datetime.now(timezone.utc)
    asks_price = any(keyword in f"{normalized_name} {research_goal or ''}".casefold() for keyword in PRICE_RESEARCH_KEYWORDS)
    return [
        build_material_payload(
            title=f"{normalized_name} 价格研究框架" if asks_price else f"{normalized_name} 商品研究边界说明",
            summary=(
                f"围绕 {normalized_name} 近 {lookback_days} 天价格研究，"
                "当前尚未取得可直接引用的价格序列，后续应优先补充权威价格、供需和宏观数据。"
            ),
            content_text="\n".join(
                [
                    f"{normalized_name} 近 {lookback_days} 天研究需要以权威价格序列为主线。",
                    "当前材料边界：尚未取得可直接引用的实时价格或完整历史价格序列。",
                    "后续核验重点：价格走势、供需变化、库存/储备、利率、美元、政策和地缘事件。",
                    "建议来源：FRED、EIA、交易所、行业协会或官方价格序列。",
                ]
            ),
            source_name="商品研究边界说明",
            source_url=None,
            source_type=SourceType.MANUAL.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=captured_at,
            relevance_score=7.1,
            dedup_key=f"demo-commodity:{normalized_name.casefold()}:{lookback_days}d",
        )
    ]


def collect_alpha_stock_materials(settings: Any, symbol: str) -> list[dict[str, Any]]:
    api_key = clean_optional(settings.alpha_vantage_api_key)
    normalized_symbol = normalize_stock_symbol(symbol)
    if not api_key or not normalized_symbol:
        return []

    materials: list[dict[str, Any]] = []
    overview = request_json(
        ALPHA_VANTAGE_URL,
        params={
            "function": "OVERVIEW",
            "symbol": normalized_symbol,
            "apikey": api_key,
        },
    )
    if overview and "Symbol" in overview:
        materials.append(
            build_material_payload(
                title=f"{overview.get('Name') or normalized_symbol} 公司概览",
                summary=(
                    f"行业：{overview.get('Industry') or '未知'}；"
                    f"市值：{overview.get('MarketCapitalization') or '未知'}；"
                    f"PE：{overview.get('PERatio') or '未知'}。"
                ),
                content_text=json.dumps(select_nonempty_fields(overview), ensure_ascii=False, indent=2),
                source_name="Alpha Vantage Company Overview",
                source_url="https://www.alphavantage.co/documentation/",
                source_type=SourceType.API.value,
                authority_level=AuthorityLevel.MEDIUM.value,
                published_at=None,
                relevance_score=8.6,
                dedup_key=f"alpha_overview:{normalized_symbol}",
            )
        )

    daily = request_json(
        ALPHA_VANTAGE_URL,
        params={
            "function": "TIME_SERIES_DAILY",
            "symbol": normalized_symbol,
            "outputsize": "compact",
            "apikey": api_key,
        },
    )
    time_series = daily.get("Time Series (Daily)") if isinstance(daily, dict) else None
    if isinstance(time_series, dict) and time_series:
        latest_dates = sorted(time_series.keys(), reverse=True)[:8]
        latest = time_series[latest_dates[0]]
        materials.append(
            build_material_payload(
                title=f"{normalized_symbol} Alpha Vantage 日线行情",
                summary=(
                    f"最近交易日 {latest_dates[0]} 收盘价 "
                    f"{latest.get('4. close') or '未知'}。"
                ),
                content_text=json.dumps(
                    {date: time_series[date] for date in latest_dates},
                    ensure_ascii=False,
                    indent=2,
                ),
                source_name="Alpha Vantage Daily Time Series",
                source_url="https://www.alphavantage.co/documentation/",
                source_type=SourceType.API.value,
                authority_level=AuthorityLevel.MEDIUM.value,
                published_at=parse_date(latest_dates[0]),
                relevance_score=8.2,
                dedup_key=f"alpha_daily:{normalized_symbol}:{latest_dates[0]}",
            )
        )

    news = request_json(
        ALPHA_VANTAGE_URL,
        params={
            "function": "NEWS_SENTIMENT",
            "tickers": normalized_symbol,
            "limit": "5",
            "apikey": api_key,
        },
    )
    feed = news.get("feed") if isinstance(news, dict) else None
    if isinstance(feed, list) and feed:
        lines = []
        for item in feed[:5]:
            lines.append(
                "；".join(
                    [
                        f"标题：{item.get('title') or '未知'}",
                        f"来源：{item.get('source') or '未知'}",
                        f"时间：{item.get('time_published') or '未知'}",
                        f"摘要：{item.get('summary') or '无'}",
                        f"链接：{item.get('url') or '无'}",
                    ]
                )
            )
        materials.append(
            build_material_payload(
                title=f"{normalized_symbol} 新闻与市场情绪",
                summary=f"Alpha Vantage 返回 {len(feed[:5])} 条相关新闻/情绪材料。",
                content_text="\n".join(lines),
                source_name="Alpha Vantage News Sentiment",
                source_url="https://www.alphavantage.co/documentation/",
                source_type=SourceType.API.value,
                authority_level=AuthorityLevel.MEDIUM.value,
                published_at=None,
                relevance_score=7.4,
                dedup_key=f"alpha_news:{normalized_symbol}",
            )
        )

    return materials


def collect_alpha_commodity_materials(settings: Any, commodity_name: str) -> list[dict[str, Any]]:
    api_key = clean_optional(settings.alpha_vantage_api_key)
    if not api_key:
        return []
    function = resolve_commodity_key(COMMODITY_ALPHA_FUNCTIONS, commodity_name)
    if not function:
        return []

    payload = request_json(
        ALPHA_VANTAGE_URL,
        params={
            "function": function,
            "interval": "monthly",
            "apikey": api_key,
        },
    )
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not data:
        return []

    recent = data[:12]
    latest = recent[0]
    return [
        build_material_payload(
            title=f"{commodity_name} Alpha Vantage 商品价格序列",
            summary=(
                f"{payload.get('name') or function} 最近一期 "
                f"{latest.get('date') or '未知日期'} 数值为 {latest.get('value') or '未知'}，"
                f"单位：{payload.get('unit') or '未知'}。"
            ),
            content_text=json.dumps(
                {
                    "name": payload.get("name"),
                    "interval": payload.get("interval"),
                    "unit": payload.get("unit"),
                    "recent": recent,
                },
                ensure_ascii=False,
                indent=2,
            ),
            source_name="Alpha Vantage Commodities",
            source_url="https://www.alphavantage.co/documentation/",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=parse_date(str(latest.get("date") or "")),
            relevance_score=8.5,
            dedup_key=f"alpha_commodity:{function}:{latest.get('date')}",
        )
    ]


def collect_fred_commodity_materials(
    settings: Any,
    commodity_name: str,
    *,
    lookback_days: int,
) -> list[dict[str, Any]]:
    api_key = clean_optional(settings.fred_api_key)
    if not api_key:
        return []
    series = resolve_commodity_key(COMMODITY_FRED_SERIES, commodity_name)
    if not series:
        return []
    series_id, series_name = series
    limit = fred_observation_limit(series_id, lookback_days)
    payload = request_json(
        FRED_URL,
        params={
            "series_id": series_id,
            "api_key": api_key,
            "file_type": "json",
            "observation_start": fred_observation_start(lookback_days),
            "sort_order": "desc",
            "limit": str(limit),
        },
    )
    observations = payload.get("observations") if isinstance(payload, dict) else None
    if not isinstance(observations, list) or not observations:
        return []
    rows = clean_numeric_observations(observations)
    if not rows:
        return []
    latest = rows[0]
    stats = summarize_numeric_observations(rows)
    stats_summary = format_series_stats_summary(series_name, stats)
    return [
        build_material_payload(
            title=f"{commodity_name} FRED 价格波动序列",
            summary=stats_summary,
            content_text=json.dumps(
                {
                    "series_id": series_id,
                    "series_name": series_name,
                    "lookback_days": lookback_days,
                    "stats": stats,
                    "observations_desc": rows[: min(len(rows), 90)],
                },
                ensure_ascii=False,
                indent=2,
            ),
            source_name="Federal Reserve Economic Data (FRED)",
            source_url=f"https://fred.stlouisfed.org/series/{series_id}",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.HIGH.value,
            published_at=parse_date(str(latest.get("date") or "")),
            relevance_score=9.6 if is_gold_commodity(commodity_name) else 8.8,
            dedup_key=f"fred:{series_id}:{latest.get('date')}",
        )
    ]


def collect_fred_gold_driver_materials(settings: Any, *, lookback_days: int) -> list[dict[str, Any]]:
    api_key = clean_optional(settings.fred_api_key)
    if not api_key:
        return []

    series_payload: dict[str, Any] = {}
    summary_lines: list[str] = []
    latest_dates: list[str] = []

    for series_id, series_name in FRED_GOLD_DRIVER_SERIES.items():
        payload = request_json(
            FRED_URL,
            params={
                "series_id": series_id,
                "api_key": api_key,
                "file_type": "json",
                "observation_start": fred_observation_start(lookback_days),
                "sort_order": "desc",
                "limit": str(fred_observation_limit(series_id, lookback_days)),
            },
        )
        observations = payload.get("observations") if isinstance(payload, dict) else None
        if not isinstance(observations, list) or not observations:
            continue

        rows = clean_numeric_observations(observations)
        if not rows:
            continue

        stats = summarize_numeric_observations(rows)
        series_payload[series_id] = {
            "series_name": series_name,
            "stats": stats,
            "observations_desc": rows[: min(len(rows), 90)],
        }
        summary_lines.append(format_series_stats_summary(series_name, stats))
        latest_dates.append(str(stats.get("latest_date") or ""))

    if not series_payload:
        return []

    latest_date = max((item for item in latest_dates if item), default="")
    return [
        build_material_payload(
            title="黄金价格宏观驱动 FRED 序列",
            summary=(
                "；".join(summary_lines[:3])
                + "。这些序列可用于解释黄金价格与利率、实际利率、美元指数之间的同向或反向压力。"
            ),
            content_text=json.dumps(series_payload, ensure_ascii=False, indent=2),
            source_name="Federal Reserve Economic Data (FRED)",
            source_url="https://fred.stlouisfed.org/",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.HIGH.value,
            published_at=parse_date(latest_date),
            relevance_score=9.2,
            dedup_key=f"fred:gold_drivers:{latest_date}",
        )
    ]


def collect_eia_energy_materials(settings: Any, commodity_name: str) -> list[dict[str, Any]]:
    api_key = clean_optional(settings.eia_api_key)
    if not api_key:
        return []
    normalized = commodity_name.casefold()
    if not any(keyword in normalized for keyword in ["原油", "oil", "wti", "crude"]):
        return []

    payload = request_json(
        EIA_WTI_URL,
        params={
            "api_key": api_key,
            "frequency": "daily",
            "data[0]": "value",
            "facets[series][]": "RWTC",
            "sort[0][column]": "period",
            "sort[0][direction]": "desc",
            "offset": "0",
            "length": "10",
        },
    )
    response = payload.get("response") if isinstance(payload, dict) else None
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, list) or not data:
        return []
    latest = data[0]
    return [
        build_material_payload(
            title="EIA WTI 原油现货价格",
            summary=(
                f"EIA WTI 最近一期 {latest.get('period') or '未知日期'} "
                f"价格为 {latest.get('value') or '未知'}。"
            ),
            content_text=json.dumps(data, ensure_ascii=False, indent=2),
            source_name="U.S. Energy Information Administration",
            source_url="https://www.eia.gov/opendata/",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.HIGH.value,
            published_at=parse_date(str(latest.get("period") or "")),
            relevance_score=9.1,
            dedup_key=f"eia:wti:{latest.get('period')}",
        )
    ]


def collect_sec_company_materials(settings: Any, company_query: str) -> list[dict[str, Any]]:
    match = find_sec_company(settings, company_query)
    if match is None:
        return []

    cik_int = int(match["cik_str"])
    cik = f"{cik_int:010d}"
    ticker = str(match.get("ticker") or "").upper()
    title = str(match.get("title") or company_query)
    materials: list[dict[str, Any]] = []

    facts = request_json(
        SEC_COMPANY_FACTS_URL.format(cik=cik),
        headers=sec_headers(settings),
    )
    fact_summary = summarize_sec_facts(facts)
    if fact_summary:
        materials.append(
            build_material_payload(
                title=f"{title} SEC XBRL 财务事实",
                summary=f"{title} ({ticker}) 的 SEC companyfacts 返回了关键财务指标。",
                content_text=json.dumps(fact_summary, ensure_ascii=False, indent=2),
                source_name="SEC EDGAR Company Facts",
                source_url=f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
                source_type=SourceType.API.value,
                authority_level=AuthorityLevel.HIGH.value,
                published_at=None,
                relevance_score=9.4,
                dedup_key=f"sec_facts:{cik}",
            )
        )

    submissions = request_json(
        SEC_SUBMISSIONS_URL.format(cik=cik),
        headers=sec_headers(settings),
    )
    filings = summarize_sec_filings(cik_int, submissions)
    if filings:
        latest = filings[0]
        materials.append(
            build_material_payload(
                title=f"{title} SEC 近期披露文件",
                summary=(
                    f"SEC EDGAR 最近披露：{latest.get('form')}，"
                    f"披露日期 {latest.get('filing_date')}。"
                ),
                content_text=json.dumps(filings, ensure_ascii=False, indent=2),
                source_name="SEC EDGAR Submissions",
                source_url=f"https://data.sec.gov/submissions/CIK{cik}.json",
                source_type=SourceType.API.value,
                authority_level=AuthorityLevel.HIGH.value,
                published_at=parse_date(str(latest.get("filing_date") or "")),
                relevance_score=9.2,
                dedup_key=f"sec_filings:{cik}:{latest.get('filing_date')}",
            )
        )

    return materials


def collect_gleif_company_materials(settings: Any, company_query: str) -> list[dict[str, Any]]:
    payload = request_json(
        GLEIF_SEARCH_URL,
        params={
            "filter[entity.legalName]": company_query,
            "page[size]": "3",
        },
        headers={"User-Agent": settings.sec_user_agent or DEFAULT_USER_AGENT},
    )
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not data:
        return []

    rows = []
    for item in data:
        attrs = item.get("attributes") or {}
        entity = attrs.get("entity") or {}
        registration = attrs.get("registration") or {}
        rows.append(
            {
                "lei": item.get("id"),
                "legal_name": (entity.get("legalName") or {}).get("name"),
                "jurisdiction": entity.get("jurisdiction"),
                "legal_form": entity.get("legalForm"),
                "registration_status": registration.get("status"),
                "last_update": registration.get("lastUpdateDate"),
            }
        )

    return [
        build_material_payload(
            title=f"{company_query} GLEIF LEI 主体检索",
            summary=f"GLEIF 返回 {len(rows)} 条法人主体候选记录。",
            content_text=json.dumps(rows, ensure_ascii=False, indent=2),
            source_name="GLEIF LEI Look-up API",
            source_url="https://www.gleif.org/lei-data/gleif-lei-look-up-api/access-the-api",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.HIGH.value,
            published_at=None,
            relevance_score=8.0,
            dedup_key=f"gleif:{company_query.casefold()}",
        )
    ]


def collect_tushare_stock_basic(settings: Any, symbol: str) -> list[dict[str, Any]]:
    token = clean_optional(settings.tushare_token)
    ts_code = normalize_tushare_symbol(symbol)
    if not token or not ts_code:
        return []

    payload = request_json(
        TUSHARE_URL,
        method="POST",
        json_body={
            "api_name": "stock_basic",
            "token": token,
            "params": {"ts_code": ts_code},
            "fields": "ts_code,symbol,name,area,industry,market,list_date",
        },
    )
    data = payload.get("data") if isinstance(payload, dict) else None
    fields = data.get("fields") if isinstance(data, dict) else None
    items = data.get("items") if isinstance(data, dict) else None
    if not isinstance(fields, list) or not isinstance(items, list) or not items:
        return []
    rows = [dict(zip(fields, row, strict=False)) for row in items]
    row = rows[0]
    return [
        build_material_payload(
            title=f"{row.get('name') or ts_code} Tushare 股票基础资料",
            summary=(
                f"{row.get('name') or ts_code} 所属行业：{row.get('industry') or '未知'}；"
                f"上市市场：{row.get('market') or '未知'}。"
            ),
            content_text=json.dumps(rows, ensure_ascii=False, indent=2),
            source_name="Tushare Pro stock_basic",
            source_url="https://tushare.pro/document/2?doc_id=25",
            source_type=SourceType.API.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=parse_date(str(row.get("list_date") or "")),
            relevance_score=8.3,
            dedup_key=f"tushare_stock_basic:{ts_code}",
        )
    ]


def collect_gemini_web_materials(
    settings: Any,
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
    lookback_days: int,
) -> list[dict[str, Any]]:
    prompt = build_web_source_prompt(
        object_type=object_type,
        object_name=object_name,
        research_goal=research_goal,
        source_strategy=source_strategy,
        lookback_days=lookback_days,
    )
    payload = call_gemini_generate_content_raw(
        settings=settings,
        model_name=settings.gemini_model_name,
        contents=[build_text_content("user", prompt)],
        system_instruction=(
            "You are a source discovery assistant. Use Google Search grounding. "
            "Return concise Chinese research notes grounded in public sources."
        ),
        temperature=0.2,
        max_output_tokens=2048,
        tools=[build_google_search_tool()],
    )
    text = extract_text_from_response(payload)
    sources = extract_grounding_sources(payload)

    materials = [
        build_material_payload(
            title=f"{object_name} Gemini 联网资料摘要",
            summary="Gemini Google Search grounding 对公开资料进行的摘要整理。",
            content_text=text,
            source_name="Gemini Google Search grounding",
            source_url=None,
            source_type=SourceType.WEB.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=None,
            relevance_score=7.5,
            dedup_key=f"gemini_summary:{object_type}:{object_name.casefold()}",
        )
    ]
    for item in sources:
        materials.append(
            build_material_payload(
                title=item.title,
                summary=f"Gemini grounding 返回的公开来源，域名：{item.domain or '未知'}。",
                content_text="\n".join(
                    [
                        f"公开来源：{item.domain or '未知'}",
                        f"材料标题：{item.title}",
                        f"材料摘要：Gemini grounding 返回的公开来源，可作为资料核验入口。",
                    ]
                ),
                source_name=item.title or item.domain or "Gemini Google Search",
                source_url=item.uri if item.uri and len(item.uri) <= 500 else None,
                source_type=SourceType.WEB.value,
                authority_level=AuthorityLevel.MEDIUM.value,
                published_at=None,
                relevance_score=7.2,
                dedup_key=f"gemini_source:{item.uri or item.title}",
            )
        )
    return materials



def should_collect_free_web_search_materials(settings: Any) -> bool:
    return bool(getattr(settings, "free_web_search_enabled", False))


def collect_free_web_search_materials(
    settings: Any,
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
    lookback_days: int,
) -> list[dict[str, Any]]:
    """Collect no-key web search hints and keep only reachable trusted URLs.

    This is intentionally conservative: it is for demo stability, not broad web
    crawling. It avoids model-invented links by fetching search result HTML,
    normalizing redirect URLs, applying a trusted-domain policy, and performing a
    lightweight reachability check before a URL is stored as a material source.
    """

    result_limit = normalize_search_result_limit(
        getattr(settings, "free_web_search_result_limit", DEFAULT_FREE_WEB_SEARCH_RESULT_LIMIT)
    )
    queries = build_free_web_search_queries(
        object_type=object_type,
        object_name=object_name,
        research_goal=research_goal,
        source_strategy=source_strategy,
    )
    if not queries:
        return []

    materials: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for query in queries:
        for result in duckduckgo_html_search(query, max_results=result_limit * 2):
            normalized_url = normalize_search_result_url(result.get("url"))
            if not normalized_url or normalized_url in seen_urls:
                continue
            domain = normalized_domain(normalized_url)
            if not domain or not is_trusted_search_domain(domain):
                continue
            if not validate_source_url(normalized_url):
                continue
            seen_urls.add(normalized_url)
            title = result.get("title") or f"{object_name} 公开来源"
            snippet = result.get("snippet") or build_search_source_summary(domain)
            authority = authority_for_search_domain(domain)
            source_summary = summarize_free_search_result(
                object_type=object_type,
                object_name=object_name,
                title=title,
                snippet=snippet,
                domain=domain,
            )
            materials.append(
                build_material_payload(
                    title=title,
                    summary=source_summary,
                    content_text="\n".join(
                        [
                            f"公开来源：{domain}",
                            f"材料标题：{title}",
                            f"材料摘要：{source_summary}",
                        ]
                    ),
                    source_name=f"公开网络来源：{domain}",
                    source_url=normalized_url,
                    source_type=SourceType.WEB.value,
                    authority_level=authority,
                    published_at=None,
                    relevance_score=8.6 if authority == AuthorityLevel.HIGH.value else 7.4,
                    dedup_key=f"free_web_search:{normalized_url}",
                )
            )
            if len(materials) >= result_limit:
                return materials
    return materials


def summarize_free_search_result(
    *,
    object_type: str,
    object_name: str,
    title: str,
    snippet: str,
    domain: str,
) -> str:
    normalized_type = object_type.upper()
    cleaned_title = clean_free_search_text(title)
    cleaned_snippet = clean_free_search_text(snippet)
    if normalized_type == ObjectType.COMMODITY.value:
        if "worldbank" in domain:
            return (
                f"{object_name} 可结合世界银行商品市场材料观察价格展望、供需和宏观不确定性。"
            )
        if "fred" in domain:
            return f"{object_name} 可结合 FRED 公开序列核验价格、利率或美元相关变量。"
        if "eia" in domain:
            return f"{object_name} 可结合 EIA 公开能源数据核验供需和库存变化。"
        return shorten_source_text(cleaned_snippet or cleaned_title, fallback=f"{object_name} 存在可继续核验的公开市场资料。")
    if normalized_type == ObjectType.COMPANY.value:
        if "sec.gov" in domain:
            return f"{object_name} 可通过 SEC 披露核验定期报告、重大事项和投资者信息。"
        if "gleif" in domain:
            return f"{object_name} 可通过 GLEIF 核验法人主体和注册识别信息。"
        return shorten_source_text(cleaned_snippet or cleaned_title, fallback=f"{object_name} 存在可继续核验的公开公司资料。")
    return shorten_source_text(cleaned_snippet or cleaned_title, fallback=build_search_source_summary(domain))


def clean_free_search_text(value: str) -> str:
    cleaned = clean_html_text(value)
    cleaned = re.sub(r"\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip(" ；;。")


def shorten_source_text(value: str, *, fallback: str, limit: int = 150) -> str:
    text = value.strip()
    if not text:
        return fallback
    for delimiter in ["。", "；", ";", "\n"]:
        if delimiter in text:
            text = text.split(delimiter, 1)[0]
            break
    if len(text) > limit:
        text = text[:limit].rstrip() + "..."
    return text or fallback


def build_free_web_search_queries(
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
) -> list[str]:
    name = object_name.strip()
    if not name:
        return []
    goal = (research_goal or "").strip()
    strategy = (source_strategy or "DEFAULT").upper()
    normalized_type = object_type.upper()
    queries: list[str] = []

    if normalized_type == ObjectType.STOCK.value:
        code = extract_chinese_stock_code(name)
        if code:
            queries.extend(
                [
                    f"{code} {name} site:sse.com.cn OR site:szse.cn 公告",
                    f"{code} {name} site:cninfo.com.cn 公告 年报",
                    f"{code} {name} site:eastmoney.com 行情 资讯",
                ]
            )
        else:
            queries.extend(
                [
                    f"{name} investor relations annual report official",
                    f"{name} site:sec.gov 10-K 10-Q",
                    f"{name} finance yahoo quote news",
                ]
            )
    elif normalized_type == ObjectType.COMPANY.value:
        queries.extend(
            [
                f"{name} official investor relations annual report",
                f"{name} site:sec.gov 10-K 10-Q 8-K",
                f"{name} site:gleif.org LEI",
            ]
        )
    elif normalized_type == ObjectType.COMMODITY.value:
        if is_gold_commodity(name) or is_price_research(goal):
            queries.extend(
                [
                    f"{name} price trend latest site:fred.stlouisfed.org",
                    f"{name} price outlook site:eia.gov OR site:worldbank.org",
                    f"{name} price drivers Reuters Bloomberg MarketWatch",
                ]
            )
        else:
            queries.extend(
                [
                    f"{name} price data site:fred.stlouisfed.org",
                    f"{name} commodity data site:worldbank.org",
                    f"{name} market news Reuters MarketWatch",
                ]
            )
    else:
        queries.append(f"{name} official source research")

    if goal:
        queries.append(f"{name} {goal} 官方 公告 数据")
    if strategy == "OFFICIAL_FIRST":
        queries.insert(0, f"{name} 官方 披露 数据 监管")
    if strategy == "NEWS_HEAVY":
        queries.insert(0, f"{name} 最新 新闻 财经 报道")

    deduped: list[str] = []
    for query in queries:
        normalized = " ".join(query.split())
        if normalized and normalized not in deduped:
            deduped.append(normalized)
    return deduped[:5]


def duckduckgo_html_search(query: str, *, max_results: int) -> list[dict[str, str]]:
    url = f"{FREE_SEARCH_ENDPOINT}?q={quote_plus(query)}"
    request = Request(
        url,
        method="GET",
        headers={
            "User-Agent": DEFAULT_USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urlopen(request, timeout=12) as response:
        html = response.read().decode("utf-8", errors="ignore")

    snippets = [clean_html_text(match.group("snippet")) for match in SEARCH_RESULT_SNIPPET_PATTERN.finditer(html)]
    results: list[dict[str, str]] = []
    for index, match in enumerate(SEARCH_RESULT_URL_PATTERN.finditer(html)):
        href = unescape(match.group("href"))
        title = clean_html_text(match.group("title"))
        snippet = snippets[index] if index < len(snippets) else ""
        if href and title:
            results.append({"title": title, "url": href, "snippet": snippet})
        if len(results) >= max_results:
            break
    return results


def normalize_search_result_url(value: Any) -> str | None:
    raw_url = clean_optional(value)
    if not raw_url:
        return None
    decoded = unescape(raw_url)
    if decoded.startswith("//"):
        decoded = f"https:{decoded}"
    parsed = urlparse(decoded)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg:
            decoded = unquote(uddg[0])
            parsed = urlparse(decoded)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return decoded.split("#", 1)[0]


def validate_source_url(url: str) -> bool:
    """Return True only if the URL is reachable enough for UI citation.

    HEAD is tried first; if a site blocks HEAD, GET with a tiny range is used.
    Redirects handled by urllib are accepted, while 404/410 are rejected.
    """

    for method in ["HEAD", "GET"]:
        headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "text/html,*/*"}
        if method == "GET":
            headers["Range"] = "bytes=0-512"
        request = Request(url, method=method, headers=headers)
        try:
            with urlopen(request, timeout=8) as response:
                status = getattr(response, "status", 200)
                return 200 <= int(status) < 400
        except HTTPError as error:
            if error.code in {403, 405, 429}:
                return True
            if error.code in {404, 410}:
                return False
            if method == "HEAD":
                continue
            return 200 <= error.code < 400
        except (URLError, TimeoutError, ValueError):
            if method == "HEAD":
                continue
            return False
    return False


def clean_html_text(value: str) -> str:
    text = HTML_TAG_PATTERN.sub(" ", value)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:500]


def normalized_domain(url_or_domain: str | None) -> str | None:
    value = clean_optional(url_or_domain)
    if not value:
        return None
    parsed = urlparse(value if "://" in value else f"https://{value}")
    domain = parsed.netloc.casefold().split("@")[-1].split(":", 1)[0]
    if domain.startswith("www."):
        domain = domain[4:]
    return domain or None


def domain_matches(domain: str, candidates: set[str]) -> bool:
    domain = domain.casefold()
    for candidate in candidates:
        candidate = candidate.casefold()
        if domain == candidate or domain.endswith(f".{candidate}"):
            return True
    return False


def is_trusted_search_domain(domain: str) -> bool:
    return domain_matches(domain, OFFICIAL_HIGH_AUTHORITY_DOMAINS) or domain_matches(
        domain,
        TRUSTED_MEDIUM_AUTHORITY_DOMAINS,
    )


def authority_for_search_domain(domain: str) -> str:
    if domain_matches(domain, OFFICIAL_HIGH_AUTHORITY_DOMAINS):
        return AuthorityLevel.HIGH.value
    return AuthorityLevel.MEDIUM.value


def build_search_source_summary(domain: str) -> str:
    authority = authority_for_search_domain(domain)
    if authority == AuthorityLevel.HIGH.value:
        return f"来自 {domain} 的官方/监管/政府类公开来源，可优先用于核对硬事实。"
    return f"来自 {domain} 的公开财经来源，可作为新闻、行情或市场观点补充。"

def should_collect_deepseek_web_materials(settings: Any) -> bool:
    return bool(
        clean_optional(getattr(settings, "deepseek_api_key", None))
        and bool(getattr(settings, "deepseek_web_search_enabled", True))
    )


def collect_deepseek_web_materials(
    settings: Any,
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
    lookback_days: int,
) -> list[dict[str, Any]]:
    """Use DeepSeek as a web-search-style source enrichment fallback.

    DeepSeek's official OpenAI-compatible chat endpoint is used here. When the
    configured model/base URL supports web search, the prompt asks it to return
    source-backed search notes. Otherwise, it still produces a structured
    source-discovery brief so the report pipeline has richer context while
    clearly marking it as DeepSeek search enrichment rather than an official
    market-data feed.
    """

    api_key = clean_optional(getattr(settings, "deepseek_api_key", None))
    if not api_key:
        return []

    result_limit = normalize_search_result_limit(
        getattr(settings, "deepseek_web_search_result_limit", DEFAULT_DEEPSEEK_SEARCH_RESULT_LIMIT)
    )
    prompt = build_deepseek_web_search_prompt(
        object_type=object_type,
        object_name=object_name,
        research_goal=research_goal,
        source_strategy=source_strategy,
        lookback_days=lookback_days,
        result_limit=result_limit,
    )
    response_text = call_deepseek_web_search_text(
        settings,
        prompt=prompt,
        max_tokens=3072,
    )
    parsed = parse_deepseek_search_response(response_text)

    materials: list[dict[str, Any]] = [
        build_material_payload(
            title=f"{object_name} DeepSeek 联网搜索摘要",
            summary=(
                clean_deepseek_summary_text(parsed.get("summary"))
                or "DeepSeek 对公开网络资料和潜在来源进行的补充整理。"
            ),
            content_text=json.dumps(parsed, ensure_ascii=False, indent=2),
            source_name="DeepSeek 联网搜索补充",
            source_url=None,
            source_type=SourceType.WEB.value,
            authority_level=AuthorityLevel.MEDIUM.value,
            published_at=None,
            relevance_score=8.4,
            dedup_key=f"deepseek_search_summary:{object_type}:{object_name.casefold()}",
        )
    ]

    for index, item in enumerate(parsed.get("sources") or [], start=1):
        if not isinstance(item, dict):
            continue
        title = clean_optional(item.get("title")) or f"{object_name} DeepSeek 检索来源 {index}"
        url = normalize_search_result_url(item.get("url"))
        domain = clean_optional(item.get("domain"))
        if url:
            url_domain = normalized_domain(url)
            if not url_domain or not validate_source_url(url):
                continue
            domain = domain or url_domain
        snippet = clean_source_snippet(
            clean_optional(item.get("snippet")) or clean_optional(item.get("summary")) or ""
        )
        source_summary = summarize_free_search_result(
            object_type=object_type,
            object_name=object_name,
            title=title,
            snippet=snippet,
            domain=domain or "",
        )
        material_authority = (
            authority_for_search_domain(domain)
            if domain and is_trusted_search_domain(domain)
            else AuthorityLevel.MEDIUM.value
        )
        materials.append(
            build_material_payload(
                title=title,
                summary=source_summary,
                content_text="\n".join(
                    [
                        f"公开来源：{domain or '未知'}",
                        f"材料标题：{title}",
                        f"材料摘要：{source_summary}",
                    ]
                ),
                source_name=f"DeepSeek 来源线索：{domain or title}",
                source_url=url,
                source_type=SourceType.WEB.value,
                authority_level=material_authority,
                published_at=parse_date(str(item.get("published_at") or "")),
                relevance_score=max(7.0, 8.2 - index * 0.2),
                dedup_key=f"deepseek_search_source:{url or title}",
            )
        )
        if len(materials) >= result_limit + 1:
            break

    return materials


def build_deepseek_web_search_prompt(
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
    lookback_days: int,
    result_limit: int,
) -> str:
    base_prompt = build_web_source_prompt(
        object_type=object_type,
        object_name=object_name,
        research_goal=research_goal,
        source_strategy=source_strategy,
        lookback_days=lookback_days,
    )
    return (
        f"{base_prompt}\n\n"
        "请以“联网搜索/公开资料检索”的方式补充信息源。"
        "若当前模型支持实时联网，请优先使用实时搜索结果；若不支持，也要给出稳定可访问、最适合正式报告引用的"
        "官方、监管、交易所、公司公告、公司官网、主流财经媒体来源线索。\n"
        "输出风格要求：少用“可能/待核验/不确定”等词；无法确认的内容只放进 risk_notes，不要写进每条来源摘要。"
        "每条 source 的 snippet 必须写成“该来源能支撑什么分析动作”，例如“用于核对公告、分红和定期报告”，"
        "不要编造具体公告日期、价格或财务数值。\n"
        "必须只输出一个 JSON 对象，不要使用 Markdown 代码块。JSON 格式如下：\n"
        "{\n"
        '  "summary": "中文摘要，说明检索补充了哪些来源、可支撑哪些分析维度",\n'
        '  "keywords": ["关键词1", "关键词2"],\n'
        '  "sources": [\n'
        '    {"title": "来源标题", "domain": "域名", "url": "URL或空字符串", '
        '"published_at": "YYYY-MM-DD或空字符串", "snippet": "该来源可支撑的事实"}\n'
        "  ],\n"
        '  "risk_notes": ["信息时效性/口径差异/需要二次核验的说明"]\n'
        "}\n"
        f"sources 最多 {result_limit} 条。不要编造具体价格或财务数值；核验提醒统一写到 risk_notes。"
    )


def call_deepseek_web_search_text(
    settings: Any,
    *,
    prompt: str,
    max_tokens: int,
) -> str:
    base_url = clean_optional(getattr(settings, "deepseek_base_url", None)) or "https://api.deepseek.com/v1"
    endpoint = f"{base_url.rstrip('/')}{DEEPSEEK_CHAT_COMPLETIONS_URL_PATH}"
    model_name = (
        clean_optional(getattr(settings, "deepseek_web_search_model_name", None))
        or clean_optional(getattr(settings, "deepseek_model_name", None))
        or clean_optional(getattr(settings, "default_model_name", None))
        or "deepseek-chat"
    )
    api_key = clean_optional(getattr(settings, "deepseek_api_key", None))
    if not api_key:
        raise RuntimeError("DeepSeek API key is not configured.")

    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是商业调研数据源发现助手。输出必须是严格 JSON。"
                    "优先列出可追溯公开来源，并明确哪些内容需要二次核验。"
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
        "max_tokens": max_tokens,
    }
    request = Request(
        endpoint,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        data=json.dumps(payload).encode("utf-8"),
    )
    try:
        with urlopen(request, timeout=getattr(settings, "gemini_timeout_seconds", 90)) as response:
            response_payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        error_body = error.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"DeepSeek search request failed with status {error.code}: {error_body}") from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError(f"DeepSeek search request failed: {error}") from error

    choices = response_payload.get("choices") if isinstance(response_payload, dict) else None
    if not choices:
        raise RuntimeError("DeepSeek search response did not include choices.")
    message = choices[0].get("message") or {}
    content = str(message.get("content") or "").strip()
    if not content:
        raise RuntimeError("DeepSeek search response content was empty.")
    return content


def parse_deepseek_search_response(response_text: str) -> dict[str, Any]:
    cleaned = strip_json_code_fence(response_text)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if match is None:
            payload = {"summary": cleaned, "keywords": [], "sources": [], "risk_notes": []}
        else:
            try:
                payload = json.loads(match.group(0))
            except json.JSONDecodeError:
                payload = {"summary": cleaned, "keywords": [], "sources": [], "risk_notes": []}

    if not isinstance(payload, dict):
        return {"summary": cleaned, "keywords": [], "sources": [], "risk_notes": []}
    payload.setdefault("summary", cleaned)
    payload.setdefault("keywords", [])
    payload.setdefault("sources", [])
    payload.setdefault("risk_notes", [])
    if not isinstance(payload.get("sources"), list):
        payload["sources"] = []
    return payload


UNCERTAINTY_PHRASES = (
    "待核验",
    "可能",
    "不确定",
    "需核验",
    "需要核验",
    "建议检索",
    "是否已",
)


def clean_deepseek_summary_text(value: Any) -> str:
    text = clean_optional(value) or ""
    if not text:
        return ""
    return normalize_uncertainty_phrases(text)


def clean_source_snippet(value: str) -> str:
    text = normalize_uncertainty_phrases(value)
    if not text:
        return ""
    text = re.sub(r"（[^）]*(?:待核验|需核验|可能)[^）]*）", "", text)
    text = re.sub(r"\([^)]*(?:待核验|需核验|可能)[^)]*\)", "", text)
    return text.strip(" ，。") + "。"


def normalize_uncertainty_phrases(value: str) -> str:
    text = value.strip()
    replacements = {
        "可能发布": "可用于跟踪",
        "可能披露": "可用于核对",
        "可能提供": "可用于补充",
        "待核验是否已发布": "以原始链接为准",
        "待核验发布日期": "以原始链接为准",
        "待核验": "以原始链接为准",
        "需二次核验": "以原始链接为准",
        "需核验": "以原始链接为准",
        "需要核验": "以原始链接为准",
        "建议检索": "可检索",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    text = re.sub(r"(以原始链接为准[，。；、\s]*){2,}", "以原始链接为准。", text)
    return text


def strip_json_code_fence(value: str) -> str:
    normalized = value.strip()
    if normalized.startswith("```"):
        normalized = re.sub(r"^```(?:json)?\s*", "", normalized, flags=re.IGNORECASE)
        normalized = re.sub(r"\s*```$", "", normalized)
    return normalized.strip()


def normalize_search_result_limit(value: Any) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = DEFAULT_DEEPSEEK_SEARCH_RESULT_LIMIT
    return max(1, min(parsed, 8))


def build_web_source_prompt(
    *,
    object_type: str,
    object_name: str,
    research_goal: str | None,
    source_strategy: str | None,
    lookback_days: int,
) -> str:
    research_goal_text = research_goal or "未指定"
    base_prompt = (
        "请围绕一个商业调研对象做公开资料检索，并只总结可追溯来源里的内容。\n"
        f"对象类型：{object_type}\n"
        f"对象名称：{object_name}\n"
        f"观察区间：近 {lookback_days} 天\n"
        f"研究目标：{research_goal_text}\n"
        f"信息源策略：{source_strategy or 'DEFAULT'}\n\n"
        "通用要求：优先官方、监管、交易所、政府、公司官网、主流财经媒体。"
        "区分硬事实、媒体报道、市场观点。输出中文要点，避免投资建议。"
    )

    if object_type.upper() == ObjectType.COMMODITY.value:
        commodity_focus = (
            "\n\n商品研究额外要求：必须围绕价格走势、供需、库存/储备、政策、宏观变量、"
            "地缘事件和市场预期组织材料。若用户目标涉及价格、波动或走势，"
            "请优先检索价格水平、近阶段涨跌幅、区间高低点和驱动因素。"
        )
        if is_gold_commodity(object_name):
            commodity_focus += (
                "这是黄金价格波动研究，请重点检索 spot gold / XAU/USD / COMEX gold / LBMA gold "
                "以及黄金价格上涨或下跌原因；必须覆盖美元、名义利率、实际利率、"
                "美联储预期、央行购金、ETF/投资需求、地缘政治和避险需求。"
                "不要把央行黄金储备变化当成价格波动本身；它只能作为需求侧因素之一。"
            )
        if is_price_research(research_goal_text):
            commodity_focus += (
                "最终摘要必须先回答“价格怎么动”，再解释“为什么动”。"
            )
        return base_prompt + commodity_focus

    if object_type.upper() == ObjectType.STOCK.value:
        stock_target = build_stock_material_target(
            object_name=object_name,
            display_name=object_name,
            symbol=None,
            stock_code=extract_chinese_stock_code(object_name),
        )
        if stock_target.is_chinese_a_share:
            return (
                base_prompt
                + "\n\nA股研究额外要求："
                "优先检索上交所、深交所、巨潮资讯、公司公告、东方财富行情与国内主流财经来源；"
                "如对象包含 6 位股票代码，必须围绕该代码对应主体组织材料。"
                "不要混入 SEC、EDGAR、美股、ADR、纳斯达克、纽交所或其他英文同名公司资料。"
                "如果检索到与目标代码或目标公司名称不一致的来源，应直接忽略。"
            )

    return base_prompt


def build_material_payload(
    *,
    title: str,
    summary: str,
    content_text: str,
    source_name: str,
    source_url: str | None,
    source_type: str,
    authority_level: str,
    published_at: datetime | None,
    relevance_score: float,
    dedup_key: str,
) -> dict[str, Any]:
    return {
        "topic_tag": None,
        "title": title[:255],
        "summary": summary,
        "content_text": content_text,
        "source_name": source_name[:255],
        "source_url": source_url if source_url and len(source_url) <= 500 else None,
        "source_type": source_type,
        "authority_level": authority_level,
        "published_at": published_at,
        "relevance_score": relevance_score,
        "is_selected": True,
        "dedup_key": dedup_key[:255],
    }


def request_json(
    url: str,
    *,
    params: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    json_body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    final_url = f"{url}?{urlencode(params)}" if params else url
    request_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/json,text/plain,*/*",
        **(headers or {}),
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        request_headers["Content-Type"] = "application/json"

    last_error: Exception | None = None
    for attempt in range(2):
        try:
            request = Request(
                final_url,
                method=method,
                headers=request_headers,
                data=data,
            )
            with urlopen(request, timeout=30) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 1:
                break
            time.sleep(1)
    raise RuntimeError(str(last_error))


def sec_headers(settings: Any) -> dict[str, str]:
    return {"User-Agent": settings.sec_user_agent or DEFAULT_USER_AGENT}


def find_sec_company(settings: Any, query: str) -> dict[str, Any] | None:
    normalized = query.strip().casefold()
    if not normalized:
        return None

    tickers = request_json(SEC_COMPANY_TICKERS_URL, headers=sec_headers(settings))
    entries = [item for item in tickers.values() if isinstance(item, dict)]

    for item in entries:
        if str(item.get("ticker") or "").casefold() == normalized:
            return item
    for item in entries:
        title = str(item.get("title") or "").casefold()
        if normalized in title or title in normalized:
            return item
    return None


def resolve_sec_ticker(settings: Any, query: str) -> str | None:
    try:
        match = find_sec_company(settings, query)
    except Exception:
        return None
    if match is None:
        return None
    ticker = str(match.get("ticker") or "").strip().upper()
    return ticker or None


def summarize_sec_facts(payload: dict[str, Any]) -> dict[str, Any]:
    facts = ((payload.get("facts") or {}).get("us-gaap") or {})
    concept_map = {
        "Revenue": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"],
        "NetIncomeLoss": ["NetIncomeLoss"],
        "Assets": ["Assets"],
        "Liabilities": ["Liabilities"],
        "OperatingIncomeLoss": ["OperatingIncomeLoss"],
    }
    summary: dict[str, Any] = {
        "entity_name": payload.get("entityName"),
        "cik": payload.get("cik"),
        "facts": {},
    }
    for label, candidates in concept_map.items():
        for concept in candidates:
            units = (facts.get(concept) or {}).get("units") or {}
            usd_rows = units.get("USD") or units.get("shares") or []
            if not isinstance(usd_rows, list) or not usd_rows:
                continue
            clean_rows = [
                {
                    "fy": row.get("fy"),
                    "fp": row.get("fp"),
                    "form": row.get("form"),
                    "filed": row.get("filed"),
                    "end": row.get("end"),
                    "val": row.get("val"),
                }
                for row in usd_rows
                if row.get("val") is not None
            ]
            clean_rows.sort(key=lambda row: str(row.get("filed") or ""), reverse=True)
            if clean_rows:
                summary["facts"][label] = clean_rows[:3]
                break
    return summary if summary["facts"] else {}


def summarize_sec_filings(cik: int, payload: dict[str, Any]) -> list[dict[str, Any]]:
    recent = (payload.get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    filing_dates = recent.get("filingDate") or []
    accession_numbers = recent.get("accessionNumber") or []
    primary_docs = recent.get("primaryDocument") or []
    rows: list[dict[str, Any]] = []
    for form, filing_date, accession, doc in zip(
        forms,
        filing_dates,
        accession_numbers,
        primary_docs,
        strict=False,
    ):
        if form not in {"10-K", "10-Q", "8-K", "20-F", "6-K"}:
            continue
        accession_clean = str(accession).replace("-", "")
        rows.append(
            {
                "form": form,
                "filing_date": filing_date,
                "accession_number": accession,
                "document_url": (
                    f"https://www.sec.gov/Archives/edgar/data/"
                    f"{cik}/{accession_clean}/{doc}"
                ),
            }
        )
        if len(rows) >= 6:
            break
    return rows


def select_nonempty_fields(payload: dict[str, Any]) -> dict[str, Any]:
    selected_keys = [
        "Symbol",
        "Name",
        "Description",
        "Exchange",
        "Currency",
        "Country",
        "Sector",
        "Industry",
        "MarketCapitalization",
        "PERatio",
        "PEGRatio",
        "BookValue",
        "DividendYield",
        "EPS",
        "RevenueTTM",
        "GrossProfitTTM",
        "ProfitMargin",
        "QuarterlyEarningsGrowthYOY",
        "QuarterlyRevenueGrowthYOY",
        "AnalystTargetPrice",
        "52WeekHigh",
        "52WeekLow",
    ]
    return {key: payload.get(key) for key in selected_keys if payload.get(key) not in (None, "")}


def deduplicate_materials(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in sorted(materials, key=lambda value: float(value.get("relevance_score") or 0), reverse=True):
        key = str(item.get("dedup_key") or item.get("source_url") or item.get("title"))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result[:18]


CN_A_SHARE_ALLOWED_DOMAINS = {
    "sse.com.cn",
    "szse.cn",
    "cninfo.com.cn",
    "eastmoney.com",
    "quote.eastmoney.com",
    "finance.eastmoney.com",
    "data.eastmoney.com",
    "10jqka.com.cn",
    "finance.sina.com.cn",
    "stcn.com",
    "cs.com.cn",
    "cnstock.com",
}

CN_A_SHARE_ALLOWED_SOURCE_NAMES = {
    "东方财富公开行情接口",
    "东方财富行情页",
    "东方财富行情入口",
    "东方财富资讯",
    "东方财富公告",
    "Yahoo Finance 行情数据",
    "腾讯证券行情数据",
    "AkShare 行情数据",
    "Tushare Pro stock_basic",
    "AkShare",
    "交易所公告入口",
    "巨潮资讯公告检索入口",
    "股票分析维度整理",
}

CN_A_SHARE_BLOCKED_KEYWORDS = (
    "sec",
    "edgar",
    "xbrl",
    "10-k",
    "10-q",
    "8-k",
    "nvidia",
    "nvda",
    "apple",
    "aapl",
    "tesla",
    "tsla",
    "microsoft",
    "msft",
)

CN_A_SHARE_BLOCKED_DOMAINS = {
    "sec.gov",
    "data.sec.gov",
    "yahoo.com",
    "finance.yahoo.com",
    "nasdaq.com",
    "nyse.com",
}


def filter_stock_materials_for_target(
    materials: list[dict[str, Any]],
    target: StockMaterialTarget | None,
) -> list[dict[str, Any]]:
    if target is None or not target.is_chinese_a_share:
        return materials
    return [item for item in materials if is_cn_a_share_material_relevant(item, target)]


def is_cn_a_share_material_relevant(
    item: dict[str, Any],
    target: StockMaterialTarget,
) -> bool:
    haystack = material_search_text(item)
    haystack_lower = haystack.casefold()
    domain = normalized_domain(str(item.get("source_url") or "")) or ""
    source_name = str(item.get("source_name") or "")
    has_target_match = bool(
        (target.code and target.code in haystack)
        or (target.symbol and target.symbol.casefold() in haystack_lower)
        or any(name and name.casefold() in haystack_lower for name in target.names)
    )

    if domain and domain_matches(domain, CN_A_SHARE_BLOCKED_DOMAINS):
        return False
    if any(keyword in haystack_lower for keyword in CN_A_SHARE_BLOCKED_KEYWORDS):
        return False
    if source_name.startswith("免费搜索来源") and not has_target_match:
        return False

    if has_target_match:
        return True

    return source_name in CN_A_SHARE_ALLOWED_SOURCE_NAMES


def material_search_text(item: dict[str, Any]) -> str:
    return "\n".join(
        str(item.get(key) or "")
        for key in ("title", "summary", "content_text", "source_name", "source_url")
    )


AUTHORITY_SCORE = {
    AuthorityLevel.HIGH.value: 30.0,
    AuthorityLevel.MEDIUM.value: 15.0,
    AuthorityLevel.LOW.value: 3.0,
}


def apply_source_config_metadata(
    materials: list[dict[str, Any]],
    source_configs: list[Any] | None,
) -> list[dict[str, Any]]:
    if not source_configs:
        return materials
    config_by_name = {str(item.source_name): item for item in source_configs}
    config_by_code = {str(item.source_code): item for item in source_configs}
    enabled_names = {str(item.source_name) for item in source_configs if item.is_enabled}
    enabled_codes = {str(item.source_code) for item in source_configs if item.is_enabled}
    has_enabled_configs = bool(enabled_names or enabled_codes)
    result: list[dict[str, Any]] = []

    for item in materials:
        source_name = str(item.get("source_name") or "")
        dedup_key = str(item.get("dedup_key") or "")
        matched = config_by_name.get(source_name)
        if matched is None:
            for code, config in config_by_code.items():
                if code and code in dedup_key:
                    matched = config
                    break
        if matched is not None:
            if not matched.is_enabled:
                continue
            if should_override_material_authority(item, matched.authority_level):
                item["authority_level"] = matched.authority_level
            item["source_priority_weight"] = float(matched.priority_weight)
        elif has_enabled_configs:
            item["source_priority_weight"] = float(item.get("source_priority_weight") or 1.0)
        result.append(item)
    return result


def should_override_material_authority(item: dict[str, Any], configured_authority: str) -> bool:
    """Keep finer-grained runtime authority when the collector knows better.

    One source config can emit multiple materials (quote, timeline, news, fallback).
    Blindly overwriting every material with the source config made the UI look like
    every source had the same credibility. Only fill missing values or upgrade
    generic MEDIUM API data to configured HIGH; never downgrade a collector's HIGH.
    """

    current = str(item.get("authority_level") or "").upper()
    configured = str(configured_authority or "").upper()
    if not current:
        return True
    if current == AuthorityLevel.HIGH.value:
        return False
    return configured == AuthorityLevel.HIGH.value and current == AuthorityLevel.MEDIUM.value


def apply_authority_strategy(
    materials: list[dict[str, Any]],
    authority_strategy: str | None,
) -> list[dict[str, Any]]:
    strategy = (authority_strategy or "STANDARD").upper()
    if strategy == "ALL":
        return materials
    if strategy == "HIGH_ONLY":
        high_items = [
            item for item in materials if item.get("authority_level") == AuthorityLevel.HIGH.value
        ]
        if len(high_items) >= 3:
            return high_items
        medium_items = [
            item for item in materials if item.get("authority_level") == AuthorityLevel.MEDIUM.value
        ]
        return high_items + medium_items[: max(0, 6 - len(high_items))]
    return [
        item
        for item in materials
        if item.get("authority_level") in {AuthorityLevel.HIGH.value, AuthorityLevel.MEDIUM.value}
    ]


def source_strategy_bonus(item: dict[str, Any], source_strategy: str | None) -> float:
    strategy = (source_strategy or "DEFAULT").upper()
    title = f"{item.get('title') or ''} {item.get('summary') or ''} {item.get('source_name') or ''}".casefold()
    authority = item.get("authority_level")
    source_name = str(item.get("source_name") or "")
    source_url = str(item.get("source_url") or "")
    if strategy == "OFFICIAL_FIRST":
        bonus = 20.0 if authority == AuthorityLevel.HIGH.value else 0.0
        if source_url and any(
            domain in f"{source_name} {source_url}".casefold()
            for domain in [
                "sse.com.cn",
                "szse.cn",
                "cninfo.com.cn",
                "sec.gov",
                "moutaichina.com",
                "eastmoney",
            ]
        ):
            bonus += 8.0
        return bonus
    if strategy == "NEWS_HEAVY":
        return 18.0 if any(word in title for word in ["news", "新闻", "资讯", "公告", "舆情"]) else 0.0
    if strategy == "MARKET_DATA":
        return 18.0 if any(word in title for word in ["行情", "价格", "走势", "k线", "quote", "price", "market"]) else 0.0
    return 0.0


def rank_materials(
    materials: list[dict[str, Any]],
    *,
    source_strategy: str | None,
) -> list[dict[str, Any]]:
    def score(item: dict[str, Any]) -> float:
        relevance = float(item.get("relevance_score") or 0)
        authority = AUTHORITY_SCORE.get(str(item.get("authority_level") or ""), 0)
        source_weight = float(item.get("source_priority_weight") or 1.0)
        return relevance + authority + source_weight + source_strategy_bonus(item, source_strategy)

    return sorted(materials, key=score, reverse=True)


def reindex_materials(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for index, item in enumerate(materials, start=1):
        item["topic_tag"] = f"SRC_{index:03d}"
    return materials


def resolve_commodity_key(mapping: dict[str, Any], commodity_name: str) -> Any | None:
    normalized = commodity_name.strip().casefold()
    if not normalized:
        return None
    for key, value in mapping.items():
        if key.casefold() in normalized or normalized in key.casefold():
            return value
    return None


def is_gold_commodity(commodity_name: str) -> bool:
    normalized = commodity_name.strip().casefold()
    return any(keyword.casefold() in normalized for keyword in GOLD_COMMODITY_KEYWORDS)


def is_price_research(research_goal: str | None) -> bool:
    normalized = (research_goal or "").casefold()
    return any(keyword.casefold() in normalized for keyword in PRICE_RESEARCH_KEYWORDS)


def fred_observation_limit(series_id: str, lookback_days: int) -> int:
    if series_id in FRED_DAILY_COMMODITY_SERIES or series_id in FRED_GOLD_DRIVER_SERIES:
        return min(max(lookback_days + 45, 90), 420)
    return 36


def fred_observation_start(lookback_days: int) -> str:
    start_date = datetime.now(timezone.utc).date() - timedelta(days=max(lookback_days, 1) + 7)
    return start_date.isoformat()


def clean_numeric_observations(observations: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in observations:
        if not isinstance(item, dict):
            continue
        value = parse_float(item.get("value"))
        date_value = str(item.get("date") or "").strip()
        if value is None or not date_value:
            continue
        rows.append({"date": date_value, "value": value})
    return rows


def summarize_numeric_observations(rows: list[dict[str, Any]]) -> dict[str, Any]:
    latest = rows[0]
    earliest = rows[-1]
    values = [float(row["value"]) for row in rows]
    high_row = max(rows, key=lambda row: float(row["value"]))
    low_row = min(rows, key=lambda row: float(row["value"]))
    latest_value = float(latest["value"])
    earliest_value = float(earliest["value"])
    absolute_change = latest_value - earliest_value
    percent_change = (
        absolute_change / earliest_value * 100 if earliest_value not in (0, 0.0) else None
    )
    high_value = float(high_row["value"])
    low_value = float(low_row["value"])
    range_percent = (high_value - low_value) / low_value * 100 if low_value not in (0, 0.0) else None
    average_value = sum(values) / len(values)

    return {
        "sample_count": len(rows),
        "earliest_date": earliest["date"],
        "earliest_value": round(earliest_value, 4),
        "latest_date": latest["date"],
        "latest_value": round(latest_value, 4),
        "absolute_change": round(absolute_change, 4),
        "percent_change": round(percent_change, 4) if percent_change is not None else None,
        "high_date": high_row["date"],
        "high_value": round(high_value, 4),
        "low_date": low_row["date"],
        "low_value": round(low_value, 4),
        "range_percent": round(range_percent, 4) if range_percent is not None else None,
        "average_value": round(average_value, 4),
    }


def format_series_stats_summary(series_name: str, stats: dict[str, Any]) -> str:
    percent_change = stats.get("percent_change")
    range_percent = stats.get("range_percent")
    percent_text = "未知"
    if isinstance(percent_change, (int, float)):
        percent_text = f"{percent_change:+.2f}%"
    range_text = "未知"
    if isinstance(range_percent, (int, float)):
        range_text = f"{range_percent:.2f}%"
    return (
        f"{series_name}在 {stats.get('earliest_date')} 至 {stats.get('latest_date')} "
        f"从 {stats.get('earliest_value')} 变至 {stats.get('latest_value')}，"
        f"区间涨跌幅 {percent_text}；样本内最高 {stats.get('high_value')} "
        f"({stats.get('high_date')})，最低 {stats.get('low_value')} "
        f"({stats.get('low_date')})，高低区间幅度 {range_text}"
    )


def parse_float(value: Any) -> float | None:
    if value is None:
        return None
    normalized = str(value).strip()
    if not normalized or normalized == ".":
        return None
    try:
        return float(normalized)
    except ValueError:
        return None


def parse_date(value: str) -> datetime | None:
    normalized = value.strip()
    if not normalized:
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(normalized, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


# 公司名称到股票代码的映射
COMPANY_NAME_TO_SYMBOL = {
    "苹果公司": "AAPL",
    "苹果": "AAPL",
    "apple": "AAPL",
    "微软": "MSFT",
    "microsoft": "MSFT",
    "谷歌": "GOOGL",
    "google": "GOOGL",
    "Alphabet": "GOOGL",
    "亚马逊": "AMZN",
    "amazon": "AMZN",
    "特斯拉": "TSLA",
    "tesla": "TSLA",
    "英伟达": "NVDA",
    "nvidia": "NVDA",
    "台积电": "TSM",
    "tsmc": "TSM",
    "腾讯": "TCEHY",
    "tencent": "TCEHY",
    "阿里巴巴": "BABA",
    "alibaba": "BABA",
    "京东": "JD",
    "jd.com": "JD",
    "百度": "BIDU",
    "baidu": "BIDU",
    "比亚迪": "BYDDY",
    "索尼": "SONY",
    "sony": "SONY",
    "三星": "SSNLF",
    "samsung": "SSNLF",
    "Meta": "META",
    "facebook": "META",
    "奈飞": "NFLX",
    "netflix": "NFLX",
    "迪士尼": "DIS",
    "disney": "DIS",
    "耐克": "NKE",
    "nike": "NKE",
}


def detect_symbol(value: str) -> str | None:
    """从输入中检测股票代码"""
    normalized = value.strip()
    # 检查是否已经是股票代码格式
    if re.fullmatch(r"[A-Za-z]{1,5}(?:\.[A-Za-z]{1,3})?", normalized):
        return normalized.upper()
    # 检查公司名称映射
    for name, symbol in COMPANY_NAME_TO_SYMBOL.items():
        if name.lower() in normalized.lower():
            return symbol
    return None


def normalize_stock_symbol(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().upper()
    if not normalized:
        return None
    if re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", normalized):
        return None
    if re.fullmatch(r"\d{6}", normalized):
        return None
    return normalized


def normalize_tushare_symbol(value: str | None) -> str | None:
    if not value:
        return None
    normalized = value.strip().upper()
    match = re.fullmatch(r"(\d{6})(?:\.(SH|SZ|BJ))?", normalized)
    if not match:
        return None
    code = match.group(1)
    exchange = match.group(2)
    if exchange:
        return f"{code}.{exchange}"
    if code.startswith(("5", "6", "9")):
        return f"{code}.SH"
    return f"{code}.SZ"


def clean_optional(value: Any) -> str | None:
    if value is None:
        return None
    normalized = str(value).strip()
    return normalized or None


def extract_chinese_stock_code(value: str | None) -> str | None:
    """从股票名称或代码中提取A股6位股票代码"""
    if not value:
        return None
    normalized = str(value).strip()
    match = re.fullmatch(r"\d{6}(?:\.(SH|SZ|BJ))?", normalized)
    if match:
        return match.group(0)[:6]
    match = re.search(r"(\d{6})", normalized)
    if match:
        return match.group(1)
    return None


MACRO_ECONOMIC_KEYWORDS = (
    "经济", "gdp", "宏观", "人口", "通胀", "economic", "inflation",
    "增长", "gdp增长", "人民币", "美元", "汇率", "外汇",
)


def is_macro_economic_query(object_name: str) -> bool:
    """判断是否是宏观经济相关查询"""
    normalized = object_name.lower()
    return any(kw in normalized for kw in MACRO_ECONOMIC_KEYWORDS)


COMMODITY_TO_YAHOO = {
    "原油": "CL=F",
    "oil": "CL=F",
    "wti": "CL=F",
    "布伦特": "BZ=F",
    "brent": "BZ=F",
    "天然气": "NG=F",
    "natural gas": "NG=F",
    "黄金": "GC=F",
    "gold": "GC=F",
    "xau": "GC=F",
    "白银": "SI=F",
    "silver": "SI=F",
    "铜": "HG=F",
    "copper": "HG=F",
    "玉米": "ZC=F",
    "corn": "ZC=F",
    "小麦": "ZW=F",
    "wheat": "ZW=F",
    "大豆": "ZS=F",
    "soybean": "ZS=F",
}


def is_commodity_with_yahoo(object_name: str) -> bool:
    """判断是否为可在 Yahoo Finance 查询的商品"""
    normalized = object_name.lower()
    return any(kw in normalized for kw in COMMODITY_TO_YAHOO.keys())


def map_to_yahoo_commodity(object_name: str) -> str | None:
    """将商品名称映射到 Yahoo Finance 交易代码"""
    normalized = object_name.lower()
    for kw, yahoo_code in COMMODITY_TO_YAHOO.items():
        if kw in normalized:
            return yahoo_code
    return None
