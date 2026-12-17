"""Live authoritative commercial/financial data connectors with TTL caching and domain whitelists."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from app.services.business_sources import (
    CollectedResearchMaterials,
    build_material_payload,
    clean_numeric_observations,
    fred_observation_start,
    summarize_numeric_observations,
    summarize_sec_filings,
)
from app.services.extended_sources import (
    fetch_eastmoney_announcements,
    fetch_eastmoney_stock_news,
)
from app.services.stock_market import (
    build_stock_material_payloads,
    collect_stock_research_bundle,
    resolve_stock_identity,
)

DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
FRED_OBS_URL = "https://api.stlouisfed.org/fred/series/observations"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"
BOCHA_SEARCH_URL = "https://api.bochaai.com/v1/web-search"
TUSHARE_URL = "https://api.tushare.pro"

EM_F10_BASE = "https://emweb.securities.eastmoney.com/PC_HSF10/NewFinanceAnalysis"

CACHE_DIR = Path(__file__).resolve().parents[4] / ".local" / "cache"

US_TICKER_ALIASES: dict[str, str] = {
    "苹果": "AAPL",
    "apple": "AAPL",
    "微软": "MSFT",
    "microsoft": "MSFT",
    "英伟达": "NVDA",
    "nvidia": "NVDA",
    "超威": "AMD",
    "超威半导体": "AMD",
    "amd": "AMD",
    "特斯拉": "TSLA",
    "tesla": "TSLA",
    "谷歌": "GOOGL",
    "alphabet": "GOOGL",
    "google": "GOOGL",
    "亚马逊": "AMZN",
    "amazon": "AMZN",
    "脸书": "META",
    "meta": "META",
    "博通": "AVGO",
    "broadcom": "AVGO",
    "台积电": "TSM",
    "tsmc": "TSM",
    "奈飞": "NFLX",
    "netflix": "NFLX",
    "拼多多": "PDD",
    "pdd": "PDD",
    "阿里巴巴": "BABA",
    "阿里": "BABA",
    "alibaba": "BABA",
    "甲骨文": "ORCL",
    "oracle": "ORCL",
    "英特尔": "INTC",
    "intel": "INTC",
    "高通": "QCOM",
    "qualcomm": "QCOM",
    "礼来": "LLY",
    "eli lilly": "LLY",
    "沃尔玛": "WMT",
    "walmart": "WMT",
    "摩根大通": "JPM",
    "jpmorgan": "JPM",
    "好市多": "COST",
    "costco": "COST",
    "可口可乐": "KO",
    "coca-cola": "KO",
    "强生": "JNJ",
    "迪士尼": "DIS",
    "disney": "DIS",
    "耐克": "NKE",
    "nike": "NKE",
}

AUTHORITATIVE_US_DOMAINS: tuple[str, ...] = (
    "sec.gov",
    "reuters.com",
    "cnbc.com",
    "bloomberg.com",
    "wsj.com",
    "ft.com",
    "finance.yahoo.com",
    "nasdaq.com",
    "nyse.com",
    "federalreserve.gov",
    "fred.stlouisfed.org",
    "apple.com",
    "microsoft.com",
    "nvidia.com",
    "amd.com",
    "abc.xyz",
    "aboutamazon.com",
    "investor.fb.com",
    "ir.tesla.com",
)

AUTHORITATIVE_CN_DOMAINS: tuple[str, ...] = (
    "cninfo.com.cn",
    "sse.com.cn",
    "szse.cn",
    "bse.cn",
    "eastmoney.com",
    "stcn.com",
    "cnstock.com",
    "cs.com.cn",
    "caixin.com",
    "yicai.com",
    "cls.cn",
    "10jqka.com.cn",
    "sina.com.cn",
    "nbd.com.cn",
    "21jingji.com",
    "pbc.gov.cn",
    "stats.gov.cn",
    "csrc.gov.cn",
    "gov.cn",
)

BLOCKED_LOW_QUALITY_DOMAINS: tuple[str, ...] = (
    "guba.eastmoney.com",
    "tieba.baidu.com",
    "zhihu.com",
    "baijiahao.baidu.com",
    "reddit.com",
    "quora.com",
    "xueqiu.com",
    "csdn.net",
)

SEC_FLOW_CONCEPTS: list[tuple[str, str, tuple[str, ...]]] = [
    (
        "总营收",
        "总收入 营业收入 Total revenue",
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "TotalRevenuesAndOtherIncome",
            "Revenue",
        ),
    ),
    ("毛利润", "毛利 Gross profit", ("GrossProfit",)),
    (
        "营业成本",
        "销售成本 主营业务成本 Cost of revenue",
        ("CostOfGoodsAndServicesSold", "CostOfRevenue", "CostOfGoodsSold"),
    ),
    (
        "营业利润",
        "经营利润 Operating income",
        ("OperatingIncomeLoss", "ProfitLossFromOperatingActivities"),
    ),
    (
        "净利润",
        "净利 Net income",
        ("NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"),
    ),
    ("研发费用", "研发支出 研发投入 R&D", ("ResearchAndDevelopmentExpense",)),
    (
        "经营活动现金流",
        "经营现金流 Operating cash flow",
        ("NetCashProvidedByUsedInOperatingActivities",),
    ),
]

SEC_INSTANT_CONCEPTS: list[tuple[str, str, tuple[str, ...]]] = [
    ("总资产", "资产总计 Total assets", ("Assets",)),
    (
        "股东权益",
        "净资产 所有者权益 Stockholders equity",
        ("StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest", "Equity"),
    ),
]

EM_ORG_TYPE_MAP = {
    "通用": "4",
    "银行": "3",
    "保险": "2",
    "证券": "1",
}


def _cache_path(namespace: str, key: str) -> Path:
    digest = sha256(key.encode("utf-8")).hexdigest()[:24]
    safe_ns = re.sub(r"[^a-zA-Z0-9_-]", "_", namespace)
    return CACHE_DIR / safe_ns / f"{digest}.json"


def cache_get(namespace: str, key: str, ttl_seconds: int) -> Any | None:
    if ttl_seconds <= 0:
        return None
    path = _cache_path(namespace, key)
    try:
        if not path.exists():
            return None
        payload = json.loads(path.read_text(encoding="utf-8"))
        ts = float(payload.get("ts") or 0)
        if time.time() - ts > ttl_seconds:
            return None
        return payload.get("data")
    except Exception:
        return None


def cache_set(namespace: str, key: str, data: Any) -> None:
    path = _cache_path(namespace, key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"ts": time.time(), "data": data}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


def _decode_json_bytes(raw: bytes) -> Any:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8-sig"))


def http_request_json(
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    method: str = "GET",
    json_body: dict[str, Any] | None = None,
    timeout: int = 22,
) -> Any:
    final_url = f"{url}?{urlencode(params)}" if params else url
    req_headers = {
        "User-Agent": DEFAULT_BROWSER_UA,
        "Accept": "application/json,text/plain,*/*",
        **(headers or {}),
    }
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"

    last_err: Exception | None = None
    for attempt in range(2):
        try:
            req = Request(final_url, data=data, headers=req_headers, method=method)
            with urlopen(req, timeout=timeout) as resp:
                return _decode_json_bytes(resp.read())
        except HTTPError:
            raise
        except (URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(0.5)
    raise RuntimeError(f"请求外部数据源失败: {last_err}")


def _cached_json(
    namespace: str,
    cache_key: str,
    ttl_seconds: int,
    fetcher: Any,
    *,
    use_cache: bool = True,
) -> Any:
    if use_cache:
        hit = cache_get(namespace, cache_key, ttl_seconds)
        if hit is not None:
            return hit
    val = fetcher()
    if use_cache and val is not None:
        cache_set(namespace, cache_key, val)
    return val


def _sec_headers(settings: Any) -> dict[str, str]:
    ua = str(getattr(settings, "sec_user_agent", "") or "").strip()
    if not ua or "example.com" in ua:
        ua = "ShangZhiResearchAgent/2.0 (research@example.com)"
    return {"User-Agent": ua, "Accept": "application/json"}


def resolve_us_company(settings: Any, query: str, *, use_cache: bool = True) -> dict[str, Any]:
    raw = query.strip()
    if not raw:
        raise ValueError("请输入美股代码或公司名称。")

    alias_key = raw.casefold()
    candidate = US_TICKER_ALIASES.get(alias_key) or US_TICKER_ALIASES.get(raw) or raw
    normalized = re.sub(r"^\$|\.us$", "", candidate.strip(), flags=re.I).upper()

    tickers_payload = _cached_json(
        "sec_tickers",
        "company_tickers",
        7 * 86400,
        lambda: http_request_json(SEC_TICKERS_URL, headers=_sec_headers(settings)),
        use_cache=use_cache,
    )
    entries = [
        item for item in (tickers_payload.values() if isinstance(tickers_payload, dict) else [])
        if isinstance(item, dict)
    ]

    for item in entries:
        if str(item.get("ticker") or "").upper() == normalized:
            cik_int = int(item["cik_str"])
            return {
                "cik_int": cik_int,
                "cik10": f"{cik_int:010d}",
                "ticker": str(item["ticker"]).upper(),
                "title": str(item.get("title") or normalized),
            }

    norm_low = candidate.strip().casefold()
    for item in entries:
        title = str(item.get("title") or "").casefold()
        if norm_low and (title == norm_low or title.startswith(norm_low)):
            cik_int = int(item["cik_str"])
            return {
                "cik_int": cik_int,
                "cik10": f"{cik_int:010d}",
                "ticker": str(item["ticker"]).upper(),
                "title": str(item.get("title") or normalized),
            }

    for item in entries:
        title = str(item.get("title") or "").casefold()
        if norm_low and norm_low in title:
            cik_int = int(item["cik_str"])
            return {
                "cik_int": cik_int,
                "cik10": f"{cik_int:010d}",
                "ticker": str(item["ticker"]).upper(),
                "title": str(item.get("title") or normalized),
            }

    raise ValueError(f"未在 SEC EDGAR 上市公司名录中找到「{query}」，请尝试输入标准美股代码（如 NVDA、TSLA、AAPL）。")


def _parse_iso_date(val: Any) -> date | None:
    s = str(val or "").strip()[:10]
    if not s:
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _fiscal_year_from_end(end_dt: date) -> int:
    # Companies whose fiscal year ends in early January (e.g. Jan 1-15) belong to prior calendar year.
    if end_dt.month == 1 and end_dt.day <= 15:
        return end_dt.year - 1
    return end_dt.year


def _to_millions(val: Any) -> int:
    dec = Decimal(str(val)) / Decimal("1000000")
    return int(dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _to_yi(val: Any) -> float:
    dec = Decimal(str(val)) / Decimal("100000000")
    return float(dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _extract_annual_filing_urls(cik_int: int, submissions: dict[str, Any] | None) -> tuple[dict[str, str], dict[str, str]]:
    """Map accession_number and fiscal-end/year to official SEC 10-K/20-F document URLs."""
    by_accn: dict[str, str] = {}
    by_year: dict[str, str] = {}
    recent = ((submissions or {}).get("filings") or {}).get("recent") or {}
    forms = recent.get("form") or []
    accns = recent.get("accessionNumber") or []
    docs = recent.get("primaryDocument") or []
    report_dates = recent.get("reportDate") or []

    for form, accn, doc, rdate in zip(forms, accns, docs, report_dates, strict=False):
        if form not in {"10-K", "10-K/A", "20-F", "20-F/A"} or not accn or not doc:
            continue
        accn_clean = str(accn).replace("-", "")
        url = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_clean}/{doc}"
        by_accn.setdefault(str(accn), url)
        rdt = _parse_iso_date(rdate)
        if rdt:
            fy = str(_fiscal_year_from_end(rdt))
            by_year.setdefault(fy, url)
    return by_accn, by_year


def extract_sec_annual_metrics(
    facts_payload: dict[str, Any],
    submissions_payload: dict[str, Any] | None,
    *,
    cik_int: int,
    cik10: str,
    entity_label: str,
) -> tuple[list[dict[str, Any]], dict[int, str], list[int]]:
    """Extract clean annual USD metrics (in millions) from SEC EDGAR companyfacts."""
    facts_root = facts_payload.get("facts") or {}
    gaap = facts_root.get("us-gaap") or facts_root.get("ifrs-full") or {}
    by_accn, by_year_url = _extract_annual_filing_urls(cik_int, submissions_payload)
    browse_url = f"https://www.sec.gov/edgar/browse/?CIK={cik10}"
    annual_forms = {"10-K", "10-K/A", "20-F", "20-F/A"}

    extracted: list[dict[str, Any]] = []
    annual_end_dates: dict[int, date] = {}
    all_years: set[int] = set()

    # 1) Flow metrics (require full fiscal year duration 330..385 days)
    for label, aliases, concepts in SEC_FLOW_CONCEPTS:
        by_fy: dict[int, tuple[str, int, int, str, date]] = {}
        for priority, concept in enumerate(concepts):
            units = (gaap.get(concept) or {}).get("units") or {}
            rows = units.get("USD") or []
            if not isinstance(rows, list):
                continue
            for item in rows:
                if item.get("form") not in annual_forms or item.get("val") is None:
                    continue
                start_dt = _parse_iso_date(item.get("start"))
                end_dt = _parse_iso_date(item.get("end"))
                if not start_dt or not end_dt:
                    continue
                days = (end_dt - start_dt).days
                if not (330 <= days <= 385):
                    continue
                fy = _fiscal_year_from_end(end_dt)
                filed = str(item.get("filed") or "")
                val_m = _to_millions(item.get("val"))
                accn = str(item.get("accn") or "")
                prev = by_fy.get(fy)
                # Prefer latest filed record; break ties by higher concept priority (-priority).
                if prev is None or (filed, -priority) > (prev[0], prev[1]):
                    by_fy[fy] = (filed, -priority, val_m, accn, end_dt)

        if len(by_fy) < 2:
            continue
        sorted_fys = sorted(by_fy.keys())
        for fy in sorted_fys:
            annual_end_dates.setdefault(fy, by_fy[fy][4])
        all_years.update(sorted_fys)
        pairs: list[tuple[int, int, int, str]] = []
        for idx in range(1, len(sorted_fys)):
            y_prev, y_cur = sorted_fys[idx - 1], sorted_fys[idx]
            if y_cur - y_prev != 1:
                continue
            _, _, v_prev, _, _ = by_fy[y_prev]
            _, _, v_cur, accn_cur, _ = by_fy[y_cur]
            url = by_accn.get(accn_cur) or by_year_url.get(str(y_cur)) or browse_url
            pairs.append((y_cur, v_prev, v_cur, url))
        if pairs:
            extracted.append({"label": label, "aliases": aliases, "pairs": pairs[-2:]})

    # 2) Balance-sheet instant metrics aligned to annual fiscal end dates
    for label, aliases, concepts in SEC_INSTANT_CONCEPTS:
        by_fy_inst: dict[int, tuple[str, int, int, str]] = {}
        for priority, concept in enumerate(concepts):
            units = (gaap.get(concept) or {}).get("units") or {}
            rows = units.get("USD") or []
            if not isinstance(rows, list):
                continue
            for item in rows:
                if item.get("form") not in annual_forms or item.get("val") is None:
                    continue
                end_dt = _parse_iso_date(item.get("end"))
                if not end_dt:
                    continue
                fy = _fiscal_year_from_end(end_dt)
                expected_end = annual_end_dates.get(fy)
                if expected_end and abs((end_dt - expected_end).days) > 7:
                    continue
                filed = str(item.get("filed") or "")
                val_m = _to_millions(item.get("val"))
                accn = str(item.get("accn") or "")
                prev = by_fy_inst.get(fy)
                if prev is None or (filed, -priority) > (prev[0], prev[1]):
                    by_fy_inst[fy] = (filed, -priority, val_m, accn)

        if len(by_fy_inst) < 2:
            continue
        sorted_fys = sorted(by_fy_inst.keys())
        pairs = []
        for idx in range(1, len(sorted_fys)):
            y_prev, y_cur = sorted_fys[idx - 1], sorted_fys[idx]
            if y_cur - y_prev != 1:
                continue
            url = by_accn.get(by_fy_inst[y_cur][3]) or by_year_url.get(str(y_cur)) or browse_url
            pairs.append((y_cur, by_fy_inst[y_prev][2], by_fy_inst[y_cur][2], url))
        if pairs:
            extracted.append({"label": label, "aliases": aliases, "pairs": pairs[-2:]})

    return extracted, {int(k): v for k, v in by_year_url.items()}, sorted(all_years)


def collect_fred_macro_rows(settings: Any, *, lookback_days: int = 365, use_cache: bool = True) -> list[dict[str, Any]]:
    api_key = str(getattr(settings, "fred_api_key", "") or "").strip()
    if not api_key:
        return []
    series_defs = [
        ("FEDFUNDS", "美联储有效联邦基金利率 (FEDFUNDS)"),
        ("DGS10", "美国 10 年期国债收益率 (DGS10)"),
    ]
    rows: list[dict[str, Any]] = []
    obs_start = fred_observation_start(lookback_days)
    for series_id, title in series_defs:
        try:
            payload = _cached_json(
                "fred",
                f"{series_id}:{obs_start}",
                6 * 3600,
                lambda sid=series_id: http_request_json(
                    FRED_OBS_URL,
                    params={
                        "series_id": sid,
                        "api_key": api_key,
                        "file_type": "json",
                        "observation_start": obs_start,
                        "sort_order": "desc",
                        "limit": "260",
                    },
                ),
                use_cache=use_cache,
            )
            cleaned = clean_numeric_observations((payload or {}).get("observations") or [])
            if not cleaned:
                continue
            stats = summarize_numeric_observations(cleaned)
            text = (
                f"{title} 宏观背景序列（美联储 FRED 官方数据）："
                f"样本区间 {stats['earliest_date']} 至 {stats['latest_date']}，"
                f"最新值 {stats['latest_value']}%，期初值 {stats['earliest_value']}%，"
                f"区间最高 {stats['high_value']}%（{stats['high_date']}），"
                f"区间最低 {stats['low_value']}%（{stats['low_date']}）。"
            )
            rows.append(
                {
                    "title": title,
                    "text": text,
                    "source": "美联储 FRED 官方数据库",
                    "url": f"https://fred.stlouisfed.org/series/{series_id}",
                    "authority_level": "HIGH",
                    "source_type": "API",
                }
            )
        except Exception:
            continue
    return rows


def _normalized_domain(url: str | None) -> str:
    if not url:
        return ""
    host = (urlparse(url).hostname or "").casefold()
    return host.removeprefix("www.")


def _domain_in_set(domain: str, allowlist: tuple[str, ...]) -> bool:
    return any(domain == d or domain.endswith(f".{d}") for d in allowlist)


def _is_blocked_domain(domain: str) -> bool:
    return _domain_in_set(domain, BLOCKED_LOW_QUALITY_DOMAINS)


def _search_tavily(
    api_key: str,
    query: str,
    *,
    max_results: int,
    include_domains: list[str] | None,
    use_cache: bool,
) -> list[dict[str, Any]]:
    body: dict[str, Any] = {
        "api_key": api_key,
        "query": query,
        "search_depth": "basic",
        "max_results": max_results,
        "include_answer": False,
        "include_raw_content": False,
    }
    if include_domains:
        body["include_domains"] = include_domains

    cache_key = json.dumps({"q": query, "d": include_domains or [], "m": max_results}, sort_keys=True)
    payload = _cached_json(
        "tavily",
        cache_key,
        2 * 3600,
        lambda: http_request_json(TAVILY_SEARCH_URL, method="POST", json_body=body, timeout=18),
        use_cache=use_cache,
    )
    items = (payload or {}).get("results") or []
    return [r for r in items if isinstance(r, dict) and r.get("url") and r.get("content")]


def _search_bocha(
    api_key: str,
    query: str,
    *,
    count: int = 10,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    cache_key = json.dumps({"q": query, "c": count}, sort_keys=True)
    payload = _cached_json(
        "bocha",
        cache_key,
        2 * 3600,
        lambda: http_request_json(
            BOCHA_SEARCH_URL,
            method="POST",
            headers={"Authorization": f"Bearer {api_key}"},
            json_body={"query": query, "summary": True, "count": count},
            timeout=18,
        ),
        use_cache=use_cache,
    )
    if isinstance(payload, dict) and payload.get("code") not in (None, 200):
        raise RuntimeError(f"Bocha returned code {payload.get('code')}")
    pages = (((payload or {}).get("data") or {}).get("webPages") or {}).get("value") or []
    return [p for p in pages if isinstance(p, dict) and p.get("url")]


def search_authoritative_sources(
    settings: Any,
    query: str,
    *,
    market: str = "us",
    max_results: int = 4,
    use_cache: bool = True,
) -> list[dict[str, Any]]:
    """Search authoritative domains via Tavily (and Bocha when available for CN)."""
    allowlist = AUTHORITATIVE_US_DOMAINS if market == "us" else AUTHORITATIVE_CN_DOMAINS
    tavily_key = str(getattr(settings, "tavily_api_key", "") or "").strip()
    bocha_key = str(getattr(settings, "bocha_api_key", "") or "").strip()
    collected: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    def _push_item(title: str, text: str, url: str, site: str | None = None, pub_date: str | None = None):
        if not url or url in seen_urls:
            return
        domain = _normalized_domain(url)
        if not domain or _is_blocked_domain(domain):
            return
        seen_urls.add(url)
        in_allow = _domain_in_set(domain, allowlist)
        snippet = re.sub(r"\s+", " ", text).strip()[:600]
        if len(snippet) < 20:
            return
        date_hint = f"（发布时间：{pub_date[:10]}）" if pub_date else ""
        collected.append(
            {
                "title": (title or domain)[:120],
                "text": f"来源域名：{domain}{date_hint}。{snippet}",
                "source": f"{site or domain}（权威检索）",
                "url": url[:500],
                "authority_level": "HIGH" if in_allow else "MEDIUM",
                "source_type": "WEB",
            }
        )

    # For CN market: try Bocha first if configured, gracefully fall back on HTTP 401/402/403 or quota errors.
    if market == "cn" and bocha_key:
        try:
            pages = _search_bocha(bocha_key, query, count=10, use_cache=use_cache)
            # Prioritize whitelisted domains first
            pages_sorted = sorted(
                pages,
                key=lambda p: 0 if _domain_in_set(_normalized_domain(str(p.get("url") or "")), allowlist) else 1,
            )
            for p in pages_sorted:
                dom = _normalized_domain(str(p.get("url") or ""))
                if not _domain_in_set(dom, allowlist) and len(collected) >= 2:
                    continue
                if _domain_in_set(dom, allowlist) or len(collected) < max_results:
                    _push_item(
                        str(p.get("name") or ""),
                        str(p.get("summary") or p.get("snippet") or ""),
                        str(p.get("url") or ""),
                        str(p.get("siteName") or dom),
                        str(p.get("datePublished") or ""),
                    )
                if len(collected) >= max_results:
                    break
        except (HTTPError, URLError, RuntimeError, TimeoutError, OSError):
            pass

    if len(collected) < max_results and tavily_key:
        try:
            items = _search_tavily(
                tavily_key,
                query,
                max_results=max(max_results, 6),
                include_domains=list(allowlist),
                use_cache=use_cache,
            )
            for r in items:
                _push_item(
                    str(r.get("title") or ""),
                    str(r.get("content") or ""),
                    str(r.get("url") or ""),
                    _normalized_domain(str(r.get("url") or "")),
                    str(r.get("published_date") or ""),
                )
                if len(collected) >= max_results:
                    break
        except Exception:
            pass

        # Broaden once without domain lock if strict whitelist returned < 2 results
        if len(collected) < 2:
            try:
                items = _search_tavily(
                    tavily_key,
                    query,
                    max_results=max(max_results, 5),
                    include_domains=None,
                    use_cache=use_cache,
                )
                for r in items:
                    _push_item(
                        str(r.get("title") or ""),
                        str(r.get("content") or ""),
                        str(r.get("url") or ""),
                        _normalized_domain(str(r.get("url") or "")),
                        str(r.get("published_date") or ""),
                    )
                    if len(collected) >= max_results:
                        break
            except Exception:
                pass

    return collected[:max_results]


def fetch_cn_annual_financials(
    settings: Any,
    stock: Any,
    *,
    use_cache: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Fetch multi-year CN A-share annual financials (unit: 亿元) from Eastmoney F10."""
    secucode = f"{stock.exchange}{stock.code}"
    f10_url = f"https://emweb.securities.eastmoney.com/PC_HSF10/FinanceAnalysis/Index?type=web&code={secucode}"

    zyzb = _cached_json(
        "em_f10_zyzb",
        secucode,
        12 * 3600,
        lambda: http_request_json(
            f"{EM_F10_BASE}/ZYZBAjaxNew",
            params={"type": "1", "code": secucode},
            headers={"Referer": "https://emweb.securities.eastmoney.com/"},
        ),
        use_cache=use_cache,
    )
    zy_rows = [
        r for r in ((zyzb or {}).get("data") or [])
        if isinstance(r, dict) and str(r.get("REPORT_DATE") or "")[5:10] == "12-31"
    ]
    if not zy_rows:
        return [], f10_url

    zy_rows.sort(key=lambda r: str(r.get("REPORT_DATE") or ""), reverse=True)
    recent_annual = zy_rows[:4]
    dates_param = ",".join(str(r["REPORT_DATE"])[:10] for r in recent_annual)
    org_type = str(recent_annual[0].get("ORG_TYPE") or "通用").strip()
    company_type = EM_ORG_TYPE_MAP.get(org_type, "4")

    lrb_rows: list[dict[str, Any]] = []
    xjll_rows: list[dict[str, Any]] = []
    try:
        lrb = _cached_json(
            "em_f10_lrb",
            f"{secucode}:{dates_param}:{company_type}",
            12 * 3600,
            lambda: http_request_json(
                f"{EM_F10_BASE}/lrbAjaxNew",
                params={
                    "companyType": company_type,
                    "reportDateType": "1",
                    "reportType": "1",
                    "dates": dates_param,
                    "code": secucode,
                },
                headers={"Referer": "https://emweb.securities.eastmoney.com/"},
            ),
            use_cache=use_cache,
        )
        lrb_rows = [r for r in ((lrb or {}).get("data") or []) if isinstance(r, dict)]
    except Exception:
        pass

    try:
        xjll = _cached_json(
            "em_f10_xjll",
            f"{secucode}:{dates_param}:{company_type}",
            12 * 3600,
            lambda: http_request_json(
                f"{EM_F10_BASE}/xjllAjaxNew",
                params={
                    "companyType": company_type,
                    "reportDateType": "1",
                    "reportType": "1",
                    "dates": dates_param,
                    "code": secucode,
                },
                headers={"Referer": "https://emweb.securities.eastmoney.com/"},
            ),
            use_cache=use_cache,
        )
        xjll_rows = [r for r in ((xjll or {}).get("data") or []) if isinstance(r, dict)]
    except Exception:
        pass

    by_year: dict[int, dict[str, Any]] = {}
    for row in recent_annual:
        yr = int(str(row["REPORT_DATE"])[:4])
        by_year[yr] = {
            "TOTALOPERATEREVE": row.get("TOTALOPERATEREVE"),
            "PARENTNETPROFIT": row.get("PARENTNETPROFIT"),
        }
    for row in lrb_rows:
        rdate = str(row.get("REPORT_DATE") or "")
        if len(rdate) >= 4 and rdate[:4].isdigit():
            yr = int(rdate[:4])
            target = by_year.setdefault(yr, {})
            for fld in ("TOTAL_OPERATE_INCOME", "OPERATE_INCOME", "OPERATE_COST", "OPERATE_PROFIT", "PARENT_NETPROFIT", "RESEARCH_EXPENSE"):
                if row.get(fld) is not None:
                    target[fld] = row.get(fld)
    for row in xjll_rows:
        rdate = str(row.get("REPORT_DATE") or "")
        if len(rdate) >= 4 and rdate[:4].isdigit():
            yr = int(rdate[:4])
            target = by_year.setdefault(yr, {})
            if row.get("NETCASH_OPERATE") is not None:
                target["NETCASH_OPERATE"] = row.get("NETCASH_OPERATE")

    sorted_years = sorted(by_year.keys())
    if len(sorted_years) < 2:
        return [], f10_url

    metric_specs: list[tuple[str, str, Any]] = [
        (
            "总营收",
            "营业总收入 Total revenue",
            lambda d: d.get("TOTAL_OPERATE_INCOME") if d.get("TOTAL_OPERATE_INCOME") is not None else d.get("TOTALOPERATEREVE"),
        ),
        (
            "净利润",
            "归属于母公司股东的净利润 Net profit",
            lambda d: d.get("PARENT_NETPROFIT") if d.get("PARENT_NETPROFIT") is not None else d.get("PARENTNETPROFIT"),
        ),
        ("营业利润", "经营利润 Operating profit", lambda d: d.get("OPERATE_PROFIT")),
        ("研发费用", "研发支出 R&D expense", lambda d: d.get("RESEARCH_EXPENSE")),
        ("经营活动现金流", "经营现金流 Operating cash flow", lambda d: d.get("NETCASH_OPERATE")),
    ]
    if org_type == "通用":
        def _gross_profit(d: dict[str, Any]) -> Any:
            rev = d.get("OPERATE_INCOME") if d.get("OPERATE_INCOME") is not None else d.get("TOTAL_OPERATE_INCOME")
            cost = d.get("OPERATE_COST")
            if rev is None or cost is None:
                return None
            return Decimal(str(rev)) - Decimal(str(cost))

        metric_specs.insert(1, ("毛利润", "营业收入减营业成本 Gross profit", _gross_profit))

    results: list[dict[str, Any]] = []
    for label, aliases, getter in metric_specs:
        year_vals: dict[int, float] = {}
        for yr in sorted_years:
            raw_val = getter(by_year[yr])
            if raw_val is not None:
                year_vals[yr] = _to_yi(raw_val)
        avail_yrs = sorted(year_vals.keys())
        pairs: list[tuple[int, float, float, str]] = []
        for idx in range(1, len(avail_yrs)):
            yp, yc = avail_yrs[idx - 1], avail_yrs[idx]
            if yc - yp != 1:
                continue
            pairs.append((yc, year_vals[yp], year_vals[yc], f10_url))
        if pairs:
            results.append({"label": label, "aliases": aliases, "pairs": pairs[-2:]})
    return results, f10_url


def _optional_tushare_basic(settings: Any, ts_code: str, *, use_cache: bool = True) -> dict[str, Any] | None:
    token = str(getattr(settings, "tushare_token", "") or "").strip()
    if not token:
        return None
    try:
        payload = _cached_json(
            "tushare_basic",
            ts_code,
            7 * 86400,
            lambda: http_request_json(
                TUSHARE_URL,
                method="POST",
                json_body={
                    "api_name": "stock_basic",
                    "token": token,
                    "params": {"ts_code": ts_code},
                    "fields": "ts_code,symbol,name,area,industry,market,list_date",
                },
                timeout=12,
            ),
            use_cache=use_cache,
        )
        if not isinstance(payload, dict) or payload.get("code") != 0:
            return None
        data = payload.get("data") or {}
        fields = data.get("fields") or []
        items = data.get("items") or []
        if not fields or not items:
            return None
        return dict(zip(fields, items[0], strict=False))
    except Exception:
        return None


class _CorpusAssembler:
    """Assemble standardized SRC_001..SRC_NNN materials + metrics + chunk_meta."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.metrics: dict[str, dict[str, Any]] = {}
        self.chunk_meta: dict[str, dict[str, Any]] = {}
        self.seen: set[str] = set()

    def add(
        self,
        *,
        title: str,
        text: str,
        source_name: str,
        source_url: str | None = None,
        source_type: str = "API",
        authority_level: str = "HIGH",
        metric: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        clean_text = re.sub(r"\s+", " ", text).strip()
        if not clean_text:
            return
        dedup_key = sha256(clean_text.encode("utf-8")).hexdigest()
        if dedup_key in self.seen:
            return
        self.seen.add(dedup_key)
        tag = f"SRC_{len(self.rows) + 1:03d}"
        row = build_material_payload(
            title=title[:180],
            summary=text[:155],
            content_text=text,
            source_name=source_name,
            source_url=source_url,
            source_type=source_type,
            authority_level=authority_level,
            published_at=None,
            relevance_score=0,
            dedup_key=dedup_key,
        )
        row.update(topic_tag=tag, is_selected=False)
        self.rows.append(row)
        if metric:
            self.metrics[tag] = metric
        if meta:
            self.chunk_meta[tag] = meta


def collect_live_us_bundle(
    settings: Any,
    tickers: list[str],
    question: str,
    *,
    include_macro: bool = False,
    include_web: bool = True,
    use_cache: bool = True,
) -> tuple[CollectedResearchMaterials, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Collect real-time SEC EDGAR 10-K financials, optional FRED macro, and authoritative web sources."""
    cleaned_tickers = [t.strip() for t in tickers if t and t.strip()][:2]
    if not cleaned_tickers:
        raise ValueError("请至少输入 1 家美股公司代码或名称（如 NVDA、AAPL）。")

    resolved_companies = [resolve_us_company(settings, t, use_cache=use_cache) for t in cleaned_tickers]
    # Deduplicate if user typed same company twice
    unique_companies: list[dict[str, Any]] = []
    seen_cik: set[int] = set()
    for comp in resolved_companies:
        if comp["cik_int"] not in seen_cik:
            seen_cik.add(comp["cik_int"])
            unique_companies.append(comp)

    assembler = _CorpusAssembler()
    prefix_entity = len(unique_companies) > 1
    entity_summaries: list[str] = []
    display_labels: list[str] = []

    for comp in unique_companies:
        cik_int = comp["cik_int"]
        cik10 = comp["cik10"]
        ticker = comp["ticker"]
        entity_label = ticker
        display_labels.append(f"{comp['title']} ({ticker})")

        facts = _cached_json(
            "sec_facts",
            cik10,
            12 * 3600,
            lambda c=cik10: http_request_json(SEC_FACTS_URL.format(cik=c), headers=_sec_headers(settings)),
            use_cache=use_cache,
        )
        submissions = _cached_json(
            "sec_submissions",
            cik10,
            12 * 3600,
            lambda c=cik10: http_request_json(SEC_SUBMISSIONS_URL.format(cik=c), headers=_sec_headers(settings)),
            use_cache=use_cache,
        )

        metric_items, _, covered_years = extract_sec_annual_metrics(
            facts or {},
            submissions,
            cik_int=cik_int,
            cik10=cik10,
            entity_label=entity_label,
        )
        if not metric_items:
            raise ValueError(f"SEC EDGAR 暂未解析到 {comp['title']} ({ticker}) 的完整年度 USD 财报指标。")

        for item in metric_items:
            label = item["label"]
            aliases = item["aliases"]
            for fy, prev_val, cur_val, doc_url in item["pairs"]:
                title = f"{entity_label} · FY{fy} · {label}" if prefix_entity else f"{entity_label} · FY{fy} · {label}"
                text = (
                    f"{entity_label} {label}（{aliases}），单位为百万美元。"
                    f"FY{fy - 1} 为 {prev_val}，FY{fy} 为 {cur_val}。"
                )
                assembler.add(
                    title=title,
                    text=text,
                    source_name=f"SEC EDGAR 10-K ({ticker})",
                    source_url=doc_url,
                    source_type="API",
                    authority_level="HIGH",
                    metric={
                        "name": label,
                        "year": fy,
                        "previous": prev_val,
                        "current": cur_val,
                        "entity": entity_label,
                        "unit": "百万美元",
                    },
                    meta={"entity": entity_label, "year": fy, "section": label},
                )

        # Recent SEC filings summary
        filings = summarize_sec_filings(cik_int, submissions or {})
        if filings:
            lines = [
                f"{f['form']}（披露日 {f['filing_date']}，编号 {f['accession_number']}）：{f['document_url']}"
                for f in filings[:5]
            ]
            assembler.add(
                title=f"{entity_label} SEC 法定披露文件索引",
                text=f"{comp['title']} ({ticker}) SEC EDGAR 近期主要法定披露文件：\n" + "\n".join(lines),
                source_name=f"SEC EDGAR Submissions ({ticker})",
                source_url=filings[0].get("document_url"),
                source_type="API",
                authority_level="HIGH",
                meta={"entity": entity_label, "section": "法定披露索引"},
            )
        if covered_years:
            entity_summaries.append(f"{comp['title']} ({ticker}) 覆盖财年 FY{covered_years[0]}–FY{covered_years[-1]}")

    if len(unique_companies) > 1:
        assembler.add(
            title="跨公司财报口径说明 · " + " vs ".join(c["ticker"] for c in unique_companies),
            text=(
                "各上市公司财年截止月份可能不同，请以 SEC 10-K 披露期末日期为准。"
                + "；".join(entity_summaries)
                + "。所有财务金额统一按 SEC XBRL 原始美元值折算为百万美元。"
            ),
            source_name="跨公司研究口径说明",
            source_url=f"https://www.sec.gov/edgar/browse/?CIK={unique_companies[0]['cik10']}",
            source_type="API",
            authority_level="HIGH",
            meta={"entity": " & ".join(c["ticker"] for c in unique_companies), "section": "口径说明"},
        )

    if include_macro:
        for mrow in collect_fred_macro_rows(settings, use_cache=use_cache):
            assembler.add(
                title=mrow["title"],
                text=mrow["text"],
                source_name=mrow["source"],
                source_url=mrow["url"],
                source_type="API",
                authority_level="HIGH",
                meta={"section": "宏观利率"},
            )

    if include_web:
        ticker_str = " ".join(c["ticker"] for c in unique_companies)
        web_query = f"{ticker_str} {question[:120]}"
        for wrow in search_authoritative_sources(settings, web_query, market="us", max_results=4, use_cache=use_cache):
            assembler.add(
                title=wrow["title"],
                text=wrow["text"],
                source_name=wrow["source"],
                source_url=wrow["url"],
                source_type="WEB",
                authority_level=wrow["authority_level"],
                meta={"section": "权威资讯"},
            )

    display_name = " vs ".join(display_labels)
    collected = CollectedResearchMaterials(
        object_type="COMPANY",
        object_name=display_name,
        display_name=display_name,
        symbol=",".join(c["ticker"] for c in unique_companies),
        lookback_days=30,
        materials=assembler.rows,
        collection_mode="LIVE_US_SEC",
        warnings=[],
    )
    return collected, assembler.metrics, assembler.chunk_meta


def collect_live_cn_bundle(
    settings: Any,
    tickers: list[str],
    question: str,
    *,
    include_web: bool = True,
    use_cache: bool = True,
) -> tuple[CollectedResearchMaterials, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Collect real-time CN A-share quotes, Eastmoney F10 multi-year financials (亿元), announcements, and web sources."""
    cleaned_tickers = [t.strip() for t in tickers if t and t.strip()][:2]
    if not cleaned_tickers:
        raise ValueError("请至少输入 1 只 A 股代码或公司简称（如 600519、贵州茅台）。")

    resolved_stocks = [resolve_stock_identity(t) for t in cleaned_tickers]
    unique_stocks = []
    seen_codes: set[str] = set()
    for st in resolved_stocks:
        if st.code not in seen_codes:
            seen_codes.add(st.code)
            unique_stocks.append(st)

    assembler = _CorpusAssembler()
    display_labels: list[str] = []
    warnings: list[str] = []

    for st in unique_stocks:
        # 1) Live quote + recent 30-day K-line statistics
        stock_entity = st.name
        try:
            bundle = collect_stock_research_bundle(st.code, lookback_days=30)
            stock_entity = bundle.stock.name
            for payload in build_stock_material_payloads(bundle):
                # Skip placeholder/guidance-only items if we want crisp factual rows, keep quote/stats/disclosure
                if payload.get("topic_tag") in {"SRC_001", "SRC_002", "SRC_008", "SRC_009"}:
                    assembler.add(
                        title=str(payload["title"]),
                        text=str(payload["content_text"]),
                        source_name=str(payload["source_name"]),
                        source_url=payload.get("source_url"),
                        source_type="API",
                        authority_level="HIGH",
                        meta={"entity": stock_entity, "section": "行情与披露"},
                    )
        except Exception as exc:
            warnings.append(f"{st.code} 实时行情获取失败：{exc.__class__.__name__}")

        display_labels.append(f"{stock_entity} ({st.symbol})")

        # 2) Multi-year annual financials (亿元)
        try:
            fin_items, f10_url = fetch_cn_annual_financials(settings, st, use_cache=use_cache)
            for item in fin_items:
                label = item["label"]
                aliases = item["aliases"]
                for yr, prev_val, cur_val, url in item["pairs"]:
                    assembler.add(
                        title=f"{stock_entity} · {yr}年报 · {label}",
                        text=(
                            f"{stock_entity}（{st.symbol}）{label}（{aliases}），单位为亿元。"
                            f"FY{yr - 1} 为 {prev_val} 亿元，FY{yr} 为 {cur_val} 亿元。"
                        ),
                        source_name=f"东方财富 F10 年报 ({st.code})",
                        source_url=url,
                        source_type="API",
                        authority_level="HIGH",
                        metric={
                            "name": label,
                            "year": yr,
                            "previous": prev_val,
                            "current": cur_val,
                            "entity": stock_entity,
                            "unit": "亿元",
                        },
                        meta={"entity": stock_entity, "year": yr, "section": label},
                    )
        except Exception as exc:
            warnings.append(f"{stock_entity} 财报指标获取失败：{exc.__class__.__name__}")

        # 3) Optional Tushare basic profile (silent when token lacks points)
        ts_basic = _optional_tushare_basic(settings, st.symbol, use_cache=use_cache)
        if ts_basic:
            assembler.add(
                title=f"{stock_entity} 交易所行业与上市档案",
                text=(
                    f"{ts_basic.get('name') or stock_entity}（{ts_basic.get('ts_code')}）"
                    f"所属行业：{ts_basic.get('industry') or '未披露'}，地域：{ts_basic.get('area') or '未披露'}，"
                    f"上市板块：{ts_basic.get('market') or '未披露'}，上市日期：{ts_basic.get('list_date') or '未披露'}。"
                ),
                source_name="Tushare Pro 基础档案",
                source_url="https://tushare.pro/document/2?doc_id=25",
                source_type="API",
                authority_level="MEDIUM",
                meta={"entity": stock_entity, "section": "基础档案"},
            )

        # 4) Eastmoney company announcements & news
        ann = fetch_eastmoney_announcements(st.code)
        if ann and ann.get("content_text"):
            try:
                items = json.loads(str(ann["content_text"]))
                lines = [
                    f"{it.get('announcement_date', '')[:10]}｜{it.get('title')}（{it.get('url')}）"
                    for it in items[:6]
                ]
                assembler.add(
                    title=f"{stock_entity} 近期法定公告清单",
                    text=f"{stock_entity}（{st.code}）东方财富/交易所近期公告：\n" + "\n".join(lines),
                    source_name="东方财富公司公告",
                    source_url=items[0].get("url") if items else "https://www.eastmoney.com/",
                    source_type="WEB",
                    authority_level="HIGH",
                    meta={"entity": stock_entity, "section": "公司公告"},
                )
            except Exception:
                pass

        news = fetch_eastmoney_stock_news(st.code, days=14)
        if news and news.get("content_text"):
            try:
                n_items = json.loads(str(news["content_text"]))
                lines = [
                    f"{it.get('time', '')} [{it.get('source', '')}] {it.get('title')} ({it.get('url')})"
                    for it in n_items[:5]
                ]
                assembler.add(
                    title=f"{stock_entity} 近期财经资讯汇总",
                    text=f"{stock_entity}（{st.code}）近期财经资讯：\n" + "\n".join(lines),
                    source_name="东方财富财经资讯",
                    source_url=n_items[0].get("url") if n_items else "https://www.eastmoney.com/",
                    source_type="WEB",
                    authority_level="MEDIUM",
                    meta={"entity": stock_entity, "section": "财经资讯"},
                )
            except Exception:
                pass

    if not assembler.rows:
        raise ValueError(f"未能获取到「{', '.join(cleaned_tickers)}」的有效公开数据，请检查股票代码或网络状态。")

    if len(unique_stocks) > 1:
        assembler.add(
            title="A 股跨公司对比口径说明",
            text="A 股年报均为自然年度（1月1日至12月31日），上述核心财务金额已统一折算为亿元人民币，行情数据来自实时交易所公开报价。",
            source_name="跨公司研究口径说明",
            source_url="https://www.cninfo.com.cn/",
            source_type="API",
            authority_level="HIGH",
            meta={"entity": " & ".join(s.name for s in unique_stocks), "section": "口径说明"},
        )

    if include_web:
        names_q = " ".join(s.name for s in unique_stocks)
        for wrow in search_authoritative_sources(settings, f"{names_q} {question[:100]}", market="cn", max_results=4, use_cache=use_cache):
            assembler.add(
                title=wrow["title"],
                text=wrow["text"],
                source_name=wrow["source"],
                source_url=wrow["url"],
                source_type="WEB",
                authority_level=wrow["authority_level"],
                meta={"section": "权威资讯"},
            )

    display_name = " vs ".join(display_labels)
    collected = CollectedResearchMaterials(
        object_type="COMPANY",
        object_name=display_name,
        display_name=display_name,
        symbol=",".join(s.symbol for s in unique_stocks),
        lookback_days=30,
        materials=assembler.rows,
        collection_mode="LIVE_CN_A",
        warnings=warnings,
    )
    return collected, assembler.metrics, assembler.chunk_meta
