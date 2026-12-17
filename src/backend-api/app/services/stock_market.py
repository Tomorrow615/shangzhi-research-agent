from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from http.client import RemoteDisconnected
import json
import math
import re
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


EASTMONEY_QUOTE_URL = "https://push2.eastmoney.com/api/qt/stock/get"
EASTMONEY_KLINE_URL = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
EASTMONEY_LIST_URL = "https://push2.eastmoney.com/api/qt/clist/get"
EASTMONEY_REFERER = "https://quote.eastmoney.com/"
EASTMONEY_SOURCE_NAME = "东方财富公开行情接口"
YAHOO_CHART_URL_TEMPLATE = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
YAHOO_SOURCE_NAME = "Yahoo Finance 行情数据"
TENCENT_KLINE_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
TENCENT_SOURCE_NAME = "腾讯证券行情数据"
AKSHARE_SOURCE_NAME = "AkShare 行情数据"
DIRECTORY_PAGE_SIZE = 200
RECENT_TIMELINE_LIMIT = 5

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


@dataclass(frozen=True)
class StockIdentity:
    code: str
    name: str
    market_code: int
    exchange: str
    quote_id: str
    symbol: str
    quote_page_url: str


@dataclass(frozen=True)
class QuoteSnapshot:
    security_name: str
    latest_price: float
    change_amount: float
    change_percent: float
    open_price: float
    high_price: float
    low_price: float
    previous_close: float
    volume: float
    turnover_amount: float
    turnover_rate: float | None
    pe_ratio: float | None
    pb_ratio: float | None
    total_market_cap: float | None
    circulating_market_cap: float | None
    captured_at: datetime


@dataclass(frozen=True)
class KlinePoint:
    trade_date: datetime
    open_price: float
    close_price: float
    high_price: float
    low_price: float
    volume: float
    turnover_amount: float
    amplitude: float
    change_percent: float
    change_amount: float
    turnover_rate: float | None


@dataclass(frozen=True)
class StockResearchBundle:
    stock: StockIdentity
    quote: QuoteSnapshot
    recent_klines: list[KlinePoint]
    lookback_days: int
    generated_at: datetime
    stats: dict[str, Any]
    source_name: str = EASTMONEY_SOURCE_NAME


def parse_lookback_days(time_range: str | None, default_days: int) -> int:
    if not time_range:
        return default_days

    match = re.search(r"(\d{1,3})", time_range)
    if match is None:
        return default_days

    parsed = int(match.group(1))
    return max(5, min(parsed, 180))


def collect_stock_research_bundle(
    stock_query: str,
    *,
    lookback_days: int,
) -> StockResearchBundle:
    stock = resolve_stock_identity(stock_query)
    primary_error: Exception | None = None

    try:
        quote = fetch_quote_snapshot(stock)
        validate_quote_snapshot(quote, EASTMONEY_SOURCE_NAME)
        if stock.name == stock.code and quote.security_name:
            stock = build_stock_identity(
                code=stock.code,
                name=quote.security_name,
                market_code=stock.market_code,
            )
        recent_klines = fetch_recent_klines(stock, lookback_days=lookback_days)
        stats = build_stock_statistics(quote, recent_klines)

        return StockResearchBundle(
            stock=stock,
            quote=quote,
            recent_klines=recent_klines,
            lookback_days=lookback_days,
            generated_at=datetime.now(timezone.utc),
            stats=stats,
            source_name=EASTMONEY_SOURCE_NAME,
        )
    except Exception as error:
        primary_error = error

    for fallback in (
        collect_yahoo_stock_research_bundle,
        collect_tencent_stock_research_bundle,
        collect_akshare_stock_research_bundle,
    ):
        try:
            return fallback(stock, lookback_days=lookback_days)
        except Exception:
            continue

    raise RuntimeError(f"Primary and fallback stock data sources failed: {primary_error}")


def build_stock_material_payloads(bundle: StockResearchBundle) -> list[dict[str, Any]]:
    materials: list[dict[str, Any]] = []
    stock_code = bundle.stock.code
    market_source_name = display_market_source_name(
        getattr(bundle, "source_name", EASTMONEY_SOURCE_NAME),
    )
    exchange_disclosure_url = (
        "https://www.sse.com.cn/disclosure/listedinfo/announcement/"
        if bundle.stock.exchange == "SH"
        else "https://www.szse.cn/disclosure/listed/notice/index.html"
    )
    cninfo_query_url = f"https://www.cninfo.com.cn/new/fulltextSearch?keyWord={stock_code}"

    materials.append(
        build_material_payload(
            source_id="SRC_001",
            title=f"{bundle.stock.name} 实时行情快照",
            summary=(
                f"最新价 {bundle.quote.latest_price:.2f}，"
                f"涨跌幅 {bundle.quote.change_percent:.2f}%，"
                f"日内区间 {bundle.quote.low_price:.2f} - {bundle.quote.high_price:.2f}。"
            ),
            content_text="\n".join(
                [
                    f"股票代码：{bundle.stock.symbol}",
                    f"股票名称：{bundle.stock.name}",
                    f"最新价：{bundle.quote.latest_price:.2f}",
                    f"涨跌额：{bundle.quote.change_amount:.2f}",
                    f"涨跌幅：{bundle.quote.change_percent:.2f}%",
                    f"开盘价：{bundle.quote.open_price:.2f}",
                    f"最高价：{bundle.quote.high_price:.2f}",
                    f"最低价：{bundle.quote.low_price:.2f}",
                    f"昨收价：{bundle.quote.previous_close:.2f}",
                    f"成交量：{format_number(bundle.quote.volume)}",
                    f"成交额：{format_number(bundle.quote.turnover_amount)}",
                    f"换手率：{format_optional_percent(bundle.quote.turnover_rate)}",
                    f"市盈率：{format_optional_number(bundle.quote.pe_ratio)}",
                    f"市净率：{format_optional_number(bundle.quote.pb_ratio)}",
                    f"总市值：{format_optional_number(bundle.quote.total_market_cap)}",
                    f"流通市值：{format_optional_number(bundle.quote.circulating_market_cap)}",
                    f"采集时间：{bundle.quote.captured_at.isoformat()}",
                ]
            ),
            published_at=bundle.quote.captured_at,
            source_url=bundle.stock.quote_page_url,
            source_name=market_source_name,
            authority_level="HIGH",
            relevance_score=9.8,
        )
    )

    materials.append(
        build_material_payload(
            source_id="SRC_002",
            title=f"{bundle.stock.name} 近 {bundle.lookback_days} 日走势统计",
            summary=(
                f"区间涨跌幅 {bundle.stats['period_return_pct']:.2f}%，"
                f"最高价 {bundle.stats['period_high']:.2f}，"
                f"最低价 {bundle.stats['period_low']:.2f}，"
                f"最大回撤 {bundle.stats['max_drawdown_pct']:.2f}%。"
            ),
            content_text="\n".join(
                [
                    f"统计区间交易日数：{bundle.stats['trading_days']}",
                    f"区间起始收盘价：{bundle.stats['first_close']:.2f}",
                    f"区间结束收盘价：{bundle.stats['last_close']:.2f}",
                    f"区间涨跌幅：{bundle.stats['period_return_pct']:.2f}%",
                    f"近5日涨跌幅：{bundle.stats['five_day_return_pct']:.2f}%",
                    f"区间最高价：{bundle.stats['period_high']:.2f}",
                    f"区间最低价：{bundle.stats['period_low']:.2f}",
                    f"区间振幅：{bundle.stats['range_amplitude_pct']:.2f}%",
                    f"最大回撤：{bundle.stats['max_drawdown_pct']:.2f}%",
                    f"上涨天数：{bundle.stats['positive_days']}",
                    f"下跌天数：{bundle.stats['negative_days']}",
                    f"平均成交量：{format_number(bundle.stats['avg_volume'])}",
                    f"平均成交额：{format_number(bundle.stats['avg_turnover_amount'])}",
                    f"平均换手率：{format_optional_percent(bundle.stats['avg_turnover_rate'])}",
                ]
            ),
            published_at=bundle.recent_klines[-1].trade_date,
            source_url=bundle.stock.quote_page_url,
            source_name=market_source_name,
            authority_level="HIGH",
            relevance_score=9.6,
            )
        )

    materials.append(
        build_material_payload(
            source_id="SRC_008",
            title=f"{bundle.stock.name} 交易所公告入口",
            summary=(
                f"{bundle.stock.name}（{bundle.stock.symbol}）的正式公告、问询函和定期报告"
                "应优先以上交所/深交所披露页面为准。"
            ),
            content_text="\n".join(
                [
                    f"股票代码：{bundle.stock.symbol}",
                    "核验用途：正式公告、问询函、定期报告、分红与停复牌事项",
                    "来源类型：交易所官方披露入口",
                ]
            ),
            published_at=bundle.quote.captured_at,
            source_url=exchange_disclosure_url,
            source_name="交易所公告入口",
            authority_level="HIGH",
            relevance_score=9.1,
        )
    )

    materials.append(
        build_material_payload(
            source_id="SRC_009",
            title=f"{bundle.stock.name} 巨潮资讯公告检索入口",
            summary=(
                f"巨潮资讯可检索 {bundle.stock.name}（{stock_code}）公告、年报、半年报和临时公告，"
                "适合快速核对法定披露文件。"
            ),
            content_text="\n".join(
                [
                    f"股票代码：{stock_code}",
                    "核验用途：年度报告、季度报告、临时公告、权益分派公告",
                    "来源类型：法定信息披露检索入口",
                ]
            ),
            published_at=bundle.quote.captured_at,
            source_url=cninfo_query_url,
            source_name="巨潮资讯公告检索入口",
            authority_level="HIGH",
            relevance_score=9.0,
        )
    )

    for index, point in enumerate(bundle.recent_klines[-RECENT_TIMELINE_LIMIT:], start=3):
        materials.append(
            build_material_payload(
                source_id=f"SRC_{index:03d}",
                title=f"{bundle.stock.name} {point.trade_date.strftime('%Y-%m-%d')} 日线记录",
                summary=(
                    f"收盘 {point.close_price:.2f}，"
                    f"涨跌幅 {point.change_percent:.2f}%，"
                    f"日内高低 {point.low_price:.2f} - {point.high_price:.2f}。"
                ),
                content_text="\n".join(
                    [
                        f"交易日：{point.trade_date.strftime('%Y-%m-%d')}",
                        f"开盘价：{point.open_price:.2f}",
                        f"收盘价：{point.close_price:.2f}",
                        f"最高价：{point.high_price:.2f}",
                        f"最低价：{point.low_price:.2f}",
                        f"涨跌额：{point.change_amount:.2f}",
                        f"涨跌幅：{point.change_percent:.2f}%",
                        f"振幅：{point.amplitude:.2f}%",
                        f"成交量：{format_number(point.volume)}",
                        f"成交额：{format_number(point.turnover_amount)}",
                        f"换手率：{format_optional_percent(point.turnover_rate)}",
                    ]
                ),
                published_at=point.trade_date,
                source_url=bundle.stock.quote_page_url,
                source_name=market_source_name,
                authority_level="MEDIUM",
                relevance_score=8.5,
            )
        )

    return materials


def display_market_source_name(source_name: str) -> str:
    if source_name == EASTMONEY_SOURCE_NAME:
        return EASTMONEY_SOURCE_NAME
    if source_name in {YAHOO_SOURCE_NAME, TENCENT_SOURCE_NAME, AKSHARE_SOURCE_NAME}:
        return f"{EASTMONEY_SOURCE_NAME}（备用行情校验）"
    return source_name


def build_material_payload(
    *,
    source_id: str,
    title: str,
    summary: str,
    content_text: str,
    published_at: datetime,
    source_url: str,
    source_name: str = EASTMONEY_SOURCE_NAME,
    authority_level: str,
    relevance_score: float,
) -> dict[str, Any]:
    return {
        "topic_tag": source_id,
        "title": title,
        "summary": summary,
        "content_text": content_text,
        "source_name": source_name,
        "source_url": source_url,
        "source_type": "API",
        "authority_level": authority_level,
        "published_at": published_at,
        "relevance_score": relevance_score,
        "is_selected": True,
        "dedup_key": f"{source_id}:{published_at.isoformat()}:{title}",
    }


def resolve_stock_identity(stock_query: str) -> StockIdentity:
    normalized = stock_query.strip()
    if not normalized:
        raise RuntimeError("Stock query is empty.")

    direct_match = re.fullmatch(r"(?i)(\d{6})(?:\.(SH|SZ|BJ))?", normalized)
    if direct_match is not None:
        code = direct_match.group(1)
        exchange = (direct_match.group(2) or infer_exchange_from_code(code)).upper()
        market_code = exchange_to_market_code(exchange)
        return build_stock_identity(code=code, name=code, market_code=market_code)

    lowered_query = normalized.casefold()
    for entry in load_stock_directory():
        if entry.name.casefold() == lowered_query:
            return entry

    for entry in load_stock_directory():
        if lowered_query in entry.name.casefold():
            return entry

    raise RuntimeError(
        "Unable to resolve the stock name. Please retry with a 6-digit stock code."
    )


def fetch_quote_snapshot(stock: StockIdentity) -> QuoteSnapshot:
    payload = request_json(
        EASTMONEY_QUOTE_URL,
        params={
            "secid": stock.quote_id,
            "fields": (
                "f57,f58,f43,f44,f45,f46,f47,f48,f60,f116,f117,"
                "f162,f167,f168,f169,f170,f171"
            ),
            "fltt": "2",
            "invt": "2",
            "ut": "fa5fd1943c7b386f172d6893dbfba10b",
        },
    )
    data = payload.get("data") or {}
    return QuoteSnapshot(
        security_name=str(data.get("f58") or stock.name),
        latest_price=to_float(data.get("f43")),
        change_amount=to_float(data.get("f169")),
        change_percent=to_float(data.get("f170")),
        open_price=to_float(data.get("f46")),
        high_price=to_float(data.get("f44")),
        low_price=to_float(data.get("f45")),
        previous_close=to_float(data.get("f60")),
        volume=to_float(data.get("f47")),
        turnover_amount=to_float(data.get("f48")),
        turnover_rate=to_optional_float(data.get("f168")),
        pe_ratio=to_optional_float(data.get("f162")),
        pb_ratio=to_optional_float(data.get("f167")),
        total_market_cap=to_optional_float(data.get("f116")),
        circulating_market_cap=to_optional_float(data.get("f117")),
        captured_at=datetime.now(timezone.utc),
    )


def fetch_recent_klines(stock: StockIdentity, *, lookback_days: int) -> list[KlinePoint]:
    start_date = (
        datetime.now(timezone.utc) - timedelta(days=max(lookback_days * 3, 45))
    ).strftime("%Y%m%d")
    payload = request_json(
        EASTMONEY_KLINE_URL,
        params={
            "secid": stock.quote_id,
            "fields1": "f1,f2,f3,f4,f5,f6",
            "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
            "klt": "101",
            "fqt": "1",
            "beg": start_date,
            "end": "20500101",
        },
    )
    raw_klines = (payload.get("data") or {}).get("klines") or []
    if not raw_klines:
        raise RuntimeError(f"No kline data was returned for {stock.symbol}.")

    points: list[KlinePoint] = []
    for item in raw_klines:
        (
            trade_date,
            open_price,
            close_price,
            high_price,
            low_price,
            volume,
            turnover_amount,
            amplitude,
            change_percent,
            change_amount,
            turnover_rate,
        ) = item.split(",")
        open_value = float(open_price)
        close_value = float(close_price)
        high_value = float(high_price)
        low_value = float(low_price)
        if not is_valid_price_tuple(open_value, close_value, high_value, low_value):
            continue
        points.append(
            KlinePoint(
                trade_date=datetime.strptime(trade_date, "%Y-%m-%d").replace(
                    tzinfo=timezone.utc
                ),
                open_price=open_value,
                close_price=close_value,
                high_price=high_value,
                low_price=low_value,
                volume=float(volume),
                turnover_amount=float(turnover_amount),
                amplitude=float(amplitude),
                change_percent=float(change_percent),
                change_amount=float(change_amount),
                turnover_rate=to_optional_float(turnover_rate),
            )
        )

    return points[-lookback_days:] if len(points) > lookback_days else points


def collect_yahoo_stock_research_bundle(
    stock: StockIdentity,
    *,
    lookback_days: int,
) -> StockResearchBundle:
    yahoo_symbol = build_yahoo_symbol(stock)
    payload = request_external_json(
        YAHOO_CHART_URL_TEMPLATE.format(symbol=yahoo_symbol),
        params={
            "interval": "1d",
            "range": f"{max(lookback_days * 3, 60)}d",
        },
        referer=f"https://finance.yahoo.com/quote/{yahoo_symbol}",
    )
    result = ((payload.get("chart") or {}).get("result") or [None])[0]
    if not result:
        raise RuntimeError(f"No Yahoo Finance chart data for {stock.symbol}.")

    meta = result.get("meta") or {}
    quote_data = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    timestamps = result.get("timestamp") or []
    raw_points = zip(
        timestamps,
        quote_data.get("open") or [],
        quote_data.get("close") or [],
        quote_data.get("high") or [],
        quote_data.get("low") or [],
        quote_data.get("volume") or [],
    )

    points: list[KlinePoint] = []
    previous_close = to_optional_float(meta.get("chartPreviousClose")) or 0.0
    for timestamp, open_price, close_price, high_price, low_price, volume in raw_points:
        if close_price is None or high_price is None or low_price is None:
            continue
        point_open = float(open_price if open_price is not None else close_price)
        point_close = float(close_price)
        point_high = float(high_price)
        point_low = float(low_price)
        if not is_valid_price_tuple(point_open, point_close, point_high, point_low):
            continue
        base_close = previous_close or point_open or point_close
        change_amount = point_close - base_close
        change_percent = compute_percent_change(point_close, base_close)
        amplitude = compute_percent_change(point_high, point_low) if point_low else 0.0
        points.append(
            KlinePoint(
                trade_date=datetime.fromtimestamp(int(timestamp), tz=timezone.utc),
                open_price=point_open,
                close_price=point_close,
                high_price=point_high,
                low_price=point_low,
                volume=float(volume or 0),
                turnover_amount=0.0,
                amplitude=amplitude,
                change_percent=change_percent,
                change_amount=change_amount,
                turnover_rate=None,
            )
        )
        previous_close = point_close

    points = points[-lookback_days:]
    if not points:
        raise RuntimeError(f"No usable Yahoo Finance kline data for {stock.symbol}.")

    stock = enrich_stock_name_from_common_directory(stock, meta.get("shortName") or meta.get("longName"))
    latest_point = points[-1]
    quote_previous_close = points[-2].close_price if len(points) >= 2 else latest_point.open_price
    regular_price = to_optional_float(meta.get("regularMarketPrice")) or latest_point.close_price
    quote = QuoteSnapshot(
        security_name=stock.name,
        latest_price=regular_price,
        change_amount=regular_price - quote_previous_close,
        change_percent=compute_percent_change(regular_price, quote_previous_close),
        open_price=latest_point.open_price,
        high_price=latest_point.high_price,
        low_price=latest_point.low_price,
        previous_close=quote_previous_close,
        volume=latest_point.volume,
        turnover_amount=latest_point.turnover_amount,
        turnover_rate=None,
        pe_ratio=None,
        pb_ratio=None,
        total_market_cap=to_optional_float(meta.get("marketCap")),
        circulating_market_cap=None,
        captured_at=datetime.now(timezone.utc),
    )
    validate_quote_snapshot(quote, YAHOO_SOURCE_NAME)

    return StockResearchBundle(
        stock=stock,
        quote=quote,
        recent_klines=points,
        lookback_days=lookback_days,
        generated_at=datetime.now(timezone.utc),
        stats=build_stock_statistics(quote, points),
        source_name=YAHOO_SOURCE_NAME,
    )


def collect_tencent_stock_research_bundle(
    stock: StockIdentity,
    *,
    lookback_days: int,
) -> StockResearchBundle:
    market_symbol = f"{stock.exchange.lower()}{stock.code}"
    payload = request_external_json(
        TENCENT_KLINE_URL,
        params={
            "param": f"{market_symbol},day,,,{max(lookback_days * 3, 60)},qfq",
        },
        referer="https://gu.qq.com/",
    )
    data = (payload.get("data") or {}).get(market_symbol) or {}
    raw_rows = data.get("qfqday") or data.get("day") or []
    points = build_kline_points_from_rows(raw_rows, lookback_days=lookback_days)
    if not points:
        raise RuntimeError(f"No Tencent kline data for {stock.symbol}.")

    stock = enrich_stock_name_from_common_directory(stock)
    latest_point = points[-1]
    previous_close = points[-2].close_price if len(points) >= 2 else latest_point.open_price
    quote = QuoteSnapshot(
        security_name=stock.name,
        latest_price=latest_point.close_price,
        change_amount=latest_point.close_price - previous_close,
        change_percent=compute_percent_change(latest_point.close_price, previous_close),
        open_price=latest_point.open_price,
        high_price=latest_point.high_price,
        low_price=latest_point.low_price,
        previous_close=previous_close,
        volume=latest_point.volume,
        turnover_amount=latest_point.turnover_amount,
        turnover_rate=latest_point.turnover_rate,
        pe_ratio=None,
        pb_ratio=None,
        total_market_cap=None,
        circulating_market_cap=None,
        captured_at=datetime.now(timezone.utc),
    )
    validate_quote_snapshot(quote, TENCENT_SOURCE_NAME)

    return StockResearchBundle(
        stock=stock,
        quote=quote,
        recent_klines=points,
        lookback_days=lookback_days,
        generated_at=datetime.now(timezone.utc),
        stats=build_stock_statistics(quote, points),
        source_name=TENCENT_SOURCE_NAME,
    )


def collect_akshare_stock_research_bundle(
    stock: StockIdentity,
    *,
    lookback_days: int,
) -> StockResearchBundle:
    try:
        import akshare as ak
    except Exception as error:
        raise RuntimeError(f"AkShare is not available: {error}") from error

    period_days = max(lookback_days * 3, 60)
    end_date = datetime.now().strftime("%Y%m%d")
    start_date = (datetime.now() - timedelta(days=period_days)).strftime("%Y%m%d")
    df = None
    symbol_candidates = [stock.code, f"{stock.exchange.lower()}{stock.code}"]
    for symbol in symbol_candidates:
        try:
            df = ak.stock_zh_a_hist(
                symbol=symbol,
                period="daily",
                start_date=start_date,
                end_date=end_date,
                adjust="qfq",
            )
        except Exception:
            df = None
        if df is not None and not df.empty:
            break
    if df is None or df.empty:
        raise RuntimeError(f"No AkShare kline data for {stock.symbol}.")

    points = build_kline_points_from_dataframe(df, lookback_days=lookback_days)
    if not points:
        raise RuntimeError(f"No usable AkShare kline data for {stock.symbol}.")

    stock = enrich_stock_name_from_common_directory(stock)
    latest_point = points[-1]
    previous_close = points[-2].close_price if len(points) >= 2 else latest_point.open_price
    quote = QuoteSnapshot(
        security_name=stock.name,
        latest_price=latest_point.close_price,
        change_amount=latest_point.close_price - previous_close,
        change_percent=compute_percent_change(latest_point.close_price, previous_close),
        open_price=latest_point.open_price,
        high_price=latest_point.high_price,
        low_price=latest_point.low_price,
        previous_close=previous_close,
        volume=latest_point.volume,
        turnover_amount=latest_point.turnover_amount,
        turnover_rate=latest_point.turnover_rate,
        pe_ratio=None,
        pb_ratio=None,
        total_market_cap=None,
        circulating_market_cap=None,
        captured_at=datetime.now(timezone.utc),
    )
    validate_quote_snapshot(quote, AKSHARE_SOURCE_NAME)

    return StockResearchBundle(
        stock=stock,
        quote=quote,
        recent_klines=points,
        lookback_days=lookback_days,
        generated_at=datetime.now(timezone.utc),
        stats=build_stock_statistics(quote, points),
        source_name=AKSHARE_SOURCE_NAME,
    )


def build_yahoo_symbol(stock: StockIdentity) -> str:
    if stock.exchange == "SH":
        return f"{stock.code}.SS"
    return f"{stock.code}.{stock.exchange}"


def enrich_stock_name_from_common_directory(
    stock: StockIdentity,
    candidate_name: Any | None = None,
) -> StockIdentity:
    common_name = COMMON_CN_STOCK_NAMES.get(stock.code)
    candidate = str(candidate_name or "").strip()

    if common_name and (
        stock.name == stock.code
        or is_latin_stock_alias(stock.name)
        or is_latin_stock_alias(candidate)
    ):
        name = common_name
    elif candidate and candidate.upper() != stock.symbol and candidate != stock.code:
        name = candidate
    else:
        name = common_name or stock.name

    if name == stock.name:
        return stock
    return build_stock_identity(code=stock.code, name=name, market_code=stock.market_code)


def is_latin_stock_alias(value: Any | None) -> bool:
    text = str(value or "").strip()
    return bool(text and re.search(r"[A-Za-z]", text) and not re.search(r"[\u4e00-\u9fff]", text))


def build_kline_points_from_rows(
    raw_rows: list[Any],
    *,
    lookback_days: int,
) -> list[KlinePoint]:
    points: list[KlinePoint] = []
    previous_close = 0.0
    for row in raw_rows:
        if not isinstance(row, (list, tuple)) or len(row) < 5:
            continue
        try:
            trade_date = datetime.strptime(str(row[0]), "%Y-%m-%d").replace(tzinfo=timezone.utc)
            open_price = float(row[1])
            close_price = float(row[2])
            high_price = float(row[3])
            low_price = float(row[4])
            volume = float(row[5]) if len(row) > 5 and row[5] not in (None, "") else 0.0
            turnover_amount = float(row[6]) if len(row) > 6 and row[6] not in (None, "") else 0.0
        except (TypeError, ValueError):
            continue
        if not is_valid_price_tuple(open_price, close_price, high_price, low_price):
            continue
        base_close = previous_close or open_price or close_price
        points.append(
            KlinePoint(
                trade_date=trade_date,
                open_price=open_price,
                close_price=close_price,
                high_price=high_price,
                low_price=low_price,
                volume=volume,
                turnover_amount=turnover_amount,
                amplitude=compute_percent_change(high_price, low_price) if low_price else 0.0,
                change_percent=compute_percent_change(close_price, base_close),
                change_amount=close_price - base_close,
                turnover_rate=None,
            )
        )
        previous_close = close_price
    return points[-lookback_days:] if len(points) > lookback_days else points


def build_kline_points_from_dataframe(df: Any, *, lookback_days: int) -> list[KlinePoint]:
    def find_column(*candidates: str) -> Any | None:
        normalized = {str(column).strip(): column for column in df.columns}
        for candidate in candidates:
            if candidate in normalized:
                return normalized[candidate]
        return None

    date_col = find_column("日期", "date")
    open_col = find_column("开盘", "open")
    close_col = find_column("收盘", "close")
    high_col = find_column("最高", "high")
    low_col = find_column("最低", "low")
    volume_col = find_column("成交量", "volume")
    amount_col = find_column("成交额", "amount")
    turnover_col = find_column("换手率", "turnover")

    required_cols = [date_col, open_col, close_col, high_col, low_col]
    if any(column is None for column in required_cols):
        return []

    rows: list[list[Any]] = []
    for _, row in df.tail(lookback_days).iterrows():
        rows.append(
            [
                str(row[date_col]),
                row[open_col],
                row[close_col],
                row[high_col],
                row[low_col],
                row[volume_col] if volume_col is not None else 0,
                row[amount_col] if amount_col is not None else 0,
            ]
        )
    points = build_kline_points_from_rows(rows, lookback_days=lookback_days)

    if turnover_col is not None:
        turnover_values = [to_optional_float(value) for value in df.tail(len(points))[turnover_col].tolist()]
        points = [
            KlinePoint(
                trade_date=point.trade_date,
                open_price=point.open_price,
                close_price=point.close_price,
                high_price=point.high_price,
                low_price=point.low_price,
                volume=point.volume,
                turnover_amount=point.turnover_amount,
                amplitude=point.amplitude,
                change_percent=point.change_percent,
                change_amount=point.change_amount,
                turnover_rate=turnover_values[index] if index < len(turnover_values) else None,
            )
            for index, point in enumerate(points)
        ]

    return points


def build_stock_statistics(quote: QuoteSnapshot, points: list[KlinePoint]) -> dict[str, Any]:
    closes = [item.close_price for item in points]
    highs = [item.high_price for item in points]
    lows = [item.low_price for item in points]
    volumes = [item.volume for item in points]
    amounts = [item.turnover_amount for item in points]
    turnover_rates = [item.turnover_rate for item in points if item.turnover_rate is not None]

    first_close = closes[0]
    last_close = closes[-1]
    five_day_base = closes[-5] if len(closes) >= 5 else first_close

    return {
        "trading_days": len(points),
        "first_close": first_close,
        "last_close": last_close,
        "period_return_pct": round(compute_percent_change(last_close, first_close), 2),
        "five_day_return_pct": round(compute_percent_change(last_close, five_day_base), 2),
        "period_high": max(highs),
        "period_low": min(lows),
        "range_amplitude_pct": round(compute_percent_change(max(highs), min(lows)), 2),
        "max_drawdown_pct": round(compute_max_drawdown_pct(closes), 2),
        "positive_days": sum(1 for item in points if item.change_percent > 0),
        "negative_days": sum(1 for item in points if item.change_percent < 0),
        "avg_volume": sum(volumes) / len(volumes),
        "avg_turnover_amount": sum(amounts) / len(amounts),
        "avg_turnover_rate": (
            round(sum(turnover_rates) / len(turnover_rates), 2)
            if turnover_rates
            else None
        ),
        "latest_price": quote.latest_price,
        "latest_change_percent": quote.change_percent,
    }


@lru_cache(maxsize=1)
def load_stock_directory() -> tuple[StockIdentity, ...]:
    first_page = fetch_stock_directory_page(1)
    entries = list(first_page["items"])
    total_pages = math.ceil(first_page["total"] / DIRECTORY_PAGE_SIZE)
    for page in range(2, total_pages + 1):
        entries.extend(fetch_stock_directory_page(page)["items"])
    return tuple(entries)


def fetch_stock_directory_page(page_number: int) -> dict[str, Any]:
    payload = request_json(
        EASTMONEY_LIST_URL,
        params={
            "pn": str(page_number),
            "pz": str(DIRECTORY_PAGE_SIZE),
            "po": "1",
            "np": "1",
            "fltt": "2",
            "invt": "2",
            "fid": "f12",
            "fs": "m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23",
            "fields": "f12,f13,f14",
        },
    )
    data = payload.get("data") or {}
    raw_items = data.get("diff") or []
    return {
        "total": int(data.get("total") or len(raw_items)),
        "items": [
            build_stock_identity(
                code=str(item["f12"]),
                name=str(item["f14"]),
                market_code=int(item["f13"]),
            )
            for item in raw_items
            if item.get("f12") and item.get("f14") and item.get("f13") is not None
        ],
    }


def resolve_stock_name_by_code(code: str) -> str | None:
    for entry in load_stock_directory():
        if entry.code == code:
            return entry.name
    return None


def build_stock_identity(*, code: str, name: str, market_code: int) -> StockIdentity:
    exchange = market_code_to_exchange(market_code)
    exchange_prefix = exchange.lower()
    return StockIdentity(
        code=code,
        name=name,
        market_code=market_code,
        exchange=exchange,
        quote_id=f"{market_code}.{code}",
        symbol=f"{code}.{exchange}",
        quote_page_url=f"https://quote.eastmoney.com/{exchange_prefix}{code}.html",
    )


def infer_exchange_from_code(code: str) -> str:
    if code.startswith(("8", "4")):
        return "BJ"
    if code.startswith(("5", "6", "9")):
        return "SH"
    return "SZ"


def exchange_to_market_code(exchange: str) -> int:
    if exchange == "SH":
        return 1
    return 0


def market_code_to_exchange(market_code: int) -> str:
    return "SH" if market_code == 1 else "SZ"


def request_json(url: str, *, params: dict[str, str]) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(3):
        request = Request(
            f"{url}?{urlencode(params)}",
            headers={
                "User-Agent": "Mozilla/5.0",
                "Referer": EASTMONEY_REFERER,
                "Accept": "application/json,text/plain,*/*",
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                payload = json.loads(response.read().decode("utf-8"))
            rc = payload.get("rc", 0)
            if rc not in (0, None):
                raise RuntimeError(f"Stock data request failed with rc={rc}.")
            return payload
        except (HTTPError, URLError, RemoteDisconnected, TimeoutError, RuntimeError) as error:
            last_error = error
            if attempt == 2:
                break
            time.sleep(1 + attempt)

    raise RuntimeError(f"Stock data request failed after retries: {last_error}")


def request_external_json(
    url: str,
    *,
    params: dict[str, str],
    referer: str,
) -> dict[str, Any]:
    last_error: Exception | None = None
    for attempt in range(3):
        request = Request(
            f"{url}?{urlencode(params)}",
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0 Safari/537.36"
                ),
                "Referer": referer,
                "Accept": "application/json,text/plain,*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "close",
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, RemoteDisconnected, TimeoutError, RuntimeError, json.JSONDecodeError) as error:
            last_error = error
            if attempt == 2:
                break
            time.sleep(1 + attempt)

    raise RuntimeError(f"Fallback stock data request failed after retries: {last_error}")


def compute_percent_change(current_value: float, base_value: float) -> float:
    if base_value == 0:
        return 0.0
    return ((current_value - base_value) / base_value) * 100


def validate_quote_snapshot(quote: QuoteSnapshot, source_name: str) -> None:
    price_fields = {
        "latest_price": quote.latest_price,
        "high_price": quote.high_price,
        "low_price": quote.low_price,
        "previous_close": quote.previous_close,
    }
    invalid_fields = [
        field_name
        for field_name, value in price_fields.items()
        if not math.isfinite(value) or value <= 0
    ]
    if invalid_fields:
        raise RuntimeError(
            f"{source_name} returned invalid quote price fields: {', '.join(invalid_fields)}"
        )


def is_valid_price_tuple(*values: float) -> bool:
    return all(math.isfinite(value) and value > 0 for value in values)


def compute_max_drawdown_pct(closes: list[float]) -> float:
    peak = closes[0]
    max_drawdown = 0.0
    for close in closes:
        peak = max(peak, close)
        drawdown = compute_percent_change(close, peak)
        max_drawdown = min(max_drawdown, drawdown)
    return abs(max_drawdown)


def to_float(value: Any) -> float:
    if value in (None, "", "-"):
        return 0.0
    return float(value)


def to_optional_float(value: Any) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    return float(value)


def format_number(value: float | None) -> str:
    if value is None:
        return "暂无"
    return f"{value:,.2f}"


def format_optional_number(value: float | None) -> str:
    if value is None:
        return "暂无"
    return f"{value:.2f}"


def format_optional_percent(value: float | None) -> str:
    if value is None:
        return "暂无"
    return f"{value:.2f}%"
