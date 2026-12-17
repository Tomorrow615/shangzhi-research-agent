from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.services.business_sources import collect_research_materials
from app.services.stock_market import (
    KlinePoint,
    QuoteSnapshot,
    StockResearchBundle,
    build_stock_identity,
    build_stock_material_payloads,
    collect_stock_research_bundle,
)


class StockMaterialFallbackTests(unittest.TestCase):
    def setUp(self):
        # Keep these unit tests independent of live news, stock directories and link availability.
        self.enterContext(patch("app.services.business_sources.collect_eastmoney_news_materials", return_value=[]))
        self.enterContext(patch("app.services.business_sources.resolve_stock_name_by_code", return_value=None))
        self.enterContext(patch("app.services.business_sources.validate_source_url", return_value=True))

    def test_stock_bundle_uses_standard_materials_when_eastmoney_fails(self) -> None:
        from datetime import datetime, timedelta, timezone

        stock = build_stock_identity(code="300750", name="宁德时代", market_code=0)
        now = datetime(2026, 5, 24, tzinfo=timezone.utc)
        points = [
            KlinePoint(
                trade_date=now - timedelta(days=30 - index),
                open_price=390 + index,
                close_price=391 + index,
                high_price=392 + index,
                low_price=389 + index,
                volume=1000000 + index,
                turnover_amount=400000000 + index,
                amplitude=1.2,
                change_percent=0.3,
                change_amount=1.0,
                turnover_rate=None,
            )
            for index in range(30)
        ]
        quote = QuoteSnapshot(
            security_name="宁德时代",
            latest_price=420.0,
            change_amount=2.0,
            change_percent=0.48,
            open_price=418.0,
            high_price=422.0,
            low_price=416.0,
            previous_close=418.0,
            volume=1200000,
            turnover_amount=500000000,
            turnover_rate=None,
            pe_ratio=None,
            pb_ratio=None,
            total_market_cap=None,
            circulating_market_cap=None,
            captured_at=now,
        )
        fallback_bundle = StockResearchBundle(
            stock=stock,
            quote=quote,
            recent_klines=points,
            lookback_days=30,
            generated_at=now,
            stats={
                "trading_days": 30,
                "first_close": 391.0,
                "last_close": 420.0,
                "period_return_pct": 7.42,
                "five_day_return_pct": 1.2,
                "period_high": 421.0,
                "period_low": 389.0,
                "range_amplitude_pct": 8.23,
                "max_drawdown_pct": 0.0,
                "positive_days": 30,
                "negative_days": 0,
                "avg_volume": 1000014,
                "avg_turnover_amount": 400000014,
                "avg_turnover_rate": None,
                "latest_price": 420.0,
                "latest_change_percent": 0.48,
            },
            source_name="腾讯证券备用行情接口",
        )

        with (
            patch("app.services.stock_market.fetch_quote_snapshot", side_effect=RuntimeError("eastmoney closed")),
            patch("app.services.stock_market.collect_yahoo_stock_research_bundle", side_effect=RuntimeError("yahoo blocked")),
            patch("app.services.stock_market.collect_tencent_stock_research_bundle", return_value=fallback_bundle),
        ):
            bundle = collect_stock_research_bundle("300750", lookback_days=30)

        materials = build_stock_material_payloads(bundle)
        titles = "\n".join(item["title"] for item in materials)
        rendered = "\n".join(str(value) for item in materials for value in item.values())

        self.assertEqual("300750.SZ", bundle.stock.symbol)
        self.assertIn("实时行情快照", titles)
        self.assertIn("近 30 日走势统计", titles)
        self.assertIn("日线记录", titles)
        self.assertIn("300750.SZ", rendered)
        self.assertIn("腾讯证券备用行情接口", rendered)

    def test_stock_material_collection_prefers_code_when_name_and_code_are_provided(self) -> None:
        settings = SimpleNamespace(
            stock_lookback_days=30,
            alpha_vantage_api_key=None,
            tushare_token=None,
            news_api_key=None,
            gemini_api_key=None,
            gemini_google_search_enabled=False,
            deepseek_api_key=None,
            deepseek_web_search_enabled=False,
            free_web_search_enabled=False,
        )
        eastmoney_material = {
            "topic_tag": "SRC_001",
            "title": "宁德时代 实时行情快照",
            "summary": "宁德时代（300750.SZ）最新行情。",
            "content_text": "股票代码：300750.SZ\n股票名称：宁德时代",
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
            "source_type": "API",
            "authority_level": "HIGH",
            "published_at": None,
            "relevance_score": 9.8,
            "is_selected": True,
            "dedup_key": "eastmoney:300750",
        }

        with (
            patch(
                "app.services.business_sources.collect_stock_research_bundle",
                return_value=SimpleNamespace(
                    stock=SimpleNamespace(name="宁德时代", symbol="300750.SZ", code="300750"),
                ),
            ) as bundle_mock,
            patch(
                "app.services.business_sources.build_stock_material_payloads",
                return_value=[eastmoney_material],
            ),
        ):
            collected = collect_research_materials(
                settings,
                object_type="STOCK",
                object_name="宁德时代 300750",
                research_goal="分析近期股价波动",
                time_range="近 30 天",
                source_strategy="DEFAULT",
                authority_strategy="STANDARD",
                source_configs=[],
            )

        bundle_mock.assert_called_once_with("300750", lookback_days=30)
        self.assertEqual("300750.SZ", collected.symbol)
        self.assertIn("实时行情快照", collected.materials[0]["title"])

    def test_cn_a_share_material_collection_filters_us_equity_noise(self) -> None:
        settings = SimpleNamespace(
            stock_lookback_days=30,
            alpha_vantage_api_key="av-test",
            tushare_token=None,
            news_api_key=None,
            gemini_api_key=None,
            gemini_google_search_enabled=False,
            deepseek_api_key="sk-test",
            deepseek_web_search_enabled=True,
            deepseek_web_search_result_limit=3,
            deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_model_name="deepseek-v4-flash",
            deepseek_web_search_model_name=None,
            default_model_name="deepseek-v4-flash",
            gemini_timeout_seconds=30,
            free_web_search_enabled=False,
        )
        eastmoney_material = {
            "topic_tag": "SRC_001",
            "title": "宁德时代 实时行情快照",
            "summary": "宁德时代（300750.SZ）最新行情。",
            "content_text": "股票代码：300750.SZ\n股票名称：宁德时代",
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
            "source_type": "API",
            "authority_level": "HIGH",
            "published_at": None,
            "relevance_score": 9.8,
            "is_selected": True,
            "dedup_key": "eastmoney:300750",
        }
        deepseek_response = {
            "summary": "补充公开来源。",
            "sources": [
                {
                    "title": "NVIDIA SEC filings",
                    "domain": "sec.gov",
                    "url": "https://www.sec.gov/edgar/browse/?CIK=1045810",
                    "snippet": "NVIDIA 10-K filing.",
                },
                {
                    "title": "宁德时代公告",
                    "domain": "cninfo.com.cn",
                    "url": "https://www.cninfo.com.cn/new/fulltextSearch?keyWord=300750",
                    "snippet": "用于核对宁德时代公告和定期报告。",
                },
            ],
        }

        with (
            patch(
                "app.services.business_sources.collect_stock_research_bundle",
                return_value=SimpleNamespace(
                    stock=SimpleNamespace(name="宁德时代", symbol="300750.SZ", code="300750"),
                ),
            ),
            patch(
                "app.services.business_sources.build_stock_material_payloads",
                return_value=[eastmoney_material],
            ),
            patch("app.services.business_sources.collect_alpha_stock_materials") as alpha_mock,
            patch("app.services.business_sources.collect_sec_company_materials") as sec_mock,
            patch("app.services.business_sources.collect_yahoo_stock_materials") as yahoo_mock,
            patch(
                "app.services.business_sources.validate_source_url",
                return_value=True,
            ),
            patch(
                "app.services.business_sources.call_deepseek_web_search_text",
                return_value=__import__("json").dumps(deepseek_response, ensure_ascii=False),
            ),
        ):
            collected = collect_research_materials(
                settings,
                object_type="STOCK",
                object_name="宁德时代 / 300750",
                research_goal="分析近期股价波动",
                time_range="近 30 天",
                source_strategy="DEFAULT",
                authority_strategy="STANDARD",
                source_configs=[],
            )

        rendered = "\n".join(
            str(value)
            for material in collected.materials
            for value in material.values()
            if value is not None
        )
        self.assertIn("宁德时代", rendered)
        self.assertIn("300750", rendered)
        self.assertIn("cninfo.com.cn", rendered)
        self.assertNotIn("NVIDIA", rendered)
        self.assertNotIn("sec.gov", rendered)
        alpha_mock.assert_not_called()
        sec_mock.assert_not_called()
        yahoo_mock.assert_not_called()

    def test_stock_material_collection_uses_akshare_fallback_when_primary_source_fails(self) -> None:
        settings = SimpleNamespace(
            stock_lookback_days=30,
            alpha_vantage_api_key=None,
            tushare_token=None,
            news_api_key=None,
            gemini_api_key=None,
            gemini_google_search_enabled=False,
            deepseek_api_key=None,
            deepseek_web_search_enabled=False,
        )
        akshare_material = {
            "topic_tag": None,
            "title": "贵州茅台 AkShare A股日线数据",
            "summary": "贵州茅台近 30 个交易日表现稳定。",
            "content_text": "示例内容",
            "source_name": "AkShare",
            "source_url": "https://www.akshare.akfamily.xyz/",
            "source_type": "API",
            "authority_level": "MEDIUM",
            "published_at": None,
            "relevance_score": 8.0,
            "is_selected": True,
            "dedup_key": "akshare:600519:30d",
        }

        with (
            patch(
                "app.services.business_sources.collect_stock_research_bundle",
                side_effect=RuntimeError("eastmoney unavailable"),
            ),
            patch(
                "app.services.business_sources.load_stock_directory",
                return_value=[SimpleNamespace(code="600519", name="贵州茅台")],
            ),
            patch(
                "app.services.business_sources.collect_akshare_stock_materials",
                return_value=[akshare_material],
            ) as akshare_mock,
        ):
            collected = collect_research_materials(
                settings,
                object_type="STOCK",
                object_name="贵州茅台",
                research_goal=None,
                time_range="近 30 天",
                source_strategy="DEFAULT",
                authority_strategy="STANDARD",
                source_configs=[],
            )

        self.assertEqual(1, len(collected.materials))
        self.assertEqual("AkShare", collected.materials[0]["source_name"])
        self.assertEqual("SRC_001", collected.materials[0]["topic_tag"])
        self.assertTrue(
            any("东方财富股票数据采集失败" in warning for warning in collected.warnings),
        )
        akshare_mock.assert_called_once_with(
            settings,
            "600519",
            lookback_days=30,
        )

    def test_stock_material_collection_uses_demo_fallback_when_external_sources_all_fail(self) -> None:
        settings = SimpleNamespace(
            stock_lookback_days=30,
            alpha_vantage_api_key=None,
            tushare_token=None,
            news_api_key=None,
            gemini_api_key=None,
            gemini_google_search_enabled=False,
            deepseek_api_key=None,
            deepseek_web_search_enabled=False,
        )

        with (
            patch(
                "app.services.business_sources.collect_stock_research_bundle",
                side_effect=RuntimeError("eastmoney unavailable"),
            ),
            patch(
                "app.services.business_sources.collect_akshare_stock_materials",
                return_value=[],
            ),
        ):
            collected = collect_research_materials(
                settings,
                object_type="STOCK",
                object_name="600519",
                research_goal=None,
                time_range="近 30 天",
                source_strategy="DEFAULT",
                authority_strategy="STANDARD",
                source_configs=[],
            )

        self.assertGreaterEqual(len(collected.materials), 2)
        self.assertEqual("SRC_001", collected.materials[0]["topic_tag"])
        self.assertTrue(
            any("公开信息核验材料" in warning for warning in collected.warnings),
        )
        self.assertIn(collected.collection_mode, {"MULTI_SOURCE", "MULTI_SOURCE_WITH_WEB"})

    def test_stock_material_collection_adds_deepseek_web_search_materials(self) -> None:
        settings = SimpleNamespace(
            stock_lookback_days=30,
            alpha_vantage_api_key=None,
            tushare_token=None,
            news_api_key=None,
            gemini_api_key=None,
            gemini_google_search_enabled=False,
            deepseek_api_key="sk-test",
            deepseek_web_search_enabled=True,
            deepseek_web_search_result_limit=2,
            deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_model_name="deepseek-v4-flash",
            deepseek_web_search_model_name=None,
            default_model_name="deepseek-v4-flash",
            gemini_timeout_seconds=30,
        )
        ds_response = {
            "summary": "DeepSeek 搜索补充显示，贵州茅台近期公开信息应关注公告、交易所互动和主流财经报道。",
            "keywords": ["贵州茅台 近期 公告", "贵州茅台 股价 业绩"],
            "sources": [
                {
                    "title": "贵州茅台公告",
                    "domain": "sse.com.cn",
                    "url": "https://www.sse.com.cn/",
                    "published_at": "2026-05-01",
                    "snippet": "可核验公司公告和交易所披露。",
                }
            ],
            "risk_notes": ["实时行情仍以交易所和行情接口为准。"],
        }

        with (
            patch(
                "app.services.business_sources.collect_stock_research_bundle",
                side_effect=RuntimeError("eastmoney unavailable"),
            ),
            patch(
                "app.services.business_sources.collect_akshare_stock_materials",
                return_value=[],
            ),
            patch(
                "app.services.business_sources.call_deepseek_web_search_text",
                return_value=__import__("json").dumps(ds_response, ensure_ascii=False),
            ) as deepseek_mock,
        ):
            collected = collect_research_materials(
                settings,
                object_type="STOCK",
                object_name="600519",
                research_goal="分析近期股价波动原因",
                time_range="近 30 天",
                source_strategy="NEWS_HEAVY",
                authority_strategy="STANDARD",
                source_configs=[],
            )

        source_names = [item["source_name"] for item in collected.materials]
        self.assertIn("DeepSeek 联网搜索补充", source_names)
        self.assertTrue(any(name.startswith("DeepSeek 来源线索") for name in source_names))
        self.assertEqual("MULTI_SOURCE_WITH_WEB", collected.collection_mode)
        deepseek_mock.assert_called_once()

    def test_deepseek_web_search_materials_reduce_repeated_uncertainty_phrases(self) -> None:
        settings = SimpleNamespace(
            deepseek_api_key="sk-test",
            deepseek_web_search_enabled=True,
            deepseek_web_search_result_limit=1,
            deepseek_base_url="https://api.deepseek.com/v1",
            deepseek_model_name="deepseek-v4-flash",
            deepseek_web_search_model_name=None,
            default_model_name="deepseek-v4-flash",
            gemini_timeout_seconds=30,
        )
        ds_response = {
            "summary": "贵州茅台可能发布公告，待核验发布日期。",
            "sources": [
                {
                    "title": "上交所公告",
                    "domain": "sse.com.cn",
                    "url": "https://www.sse.com.cn/",
                    "snippet": "可能披露分红方案，待核验发布日期。",
                }
            ],
        }

        from app.services.business_sources import collect_deepseek_web_materials

        with patch(
            "app.services.business_sources.call_deepseek_web_search_text",
            return_value=__import__("json").dumps(ds_response, ensure_ascii=False),
        ):
            materials = collect_deepseek_web_materials(
                settings,
                object_type="STOCK",
                object_name="600519",
                research_goal="分析公告影响",
                source_strategy="NEWS_HEAVY",
                lookback_days=30,
            )

        combined_text = "\n".join(item["summary"] for item in materials)
        self.assertNotIn("待核验", combined_text)
        self.assertIn("以原始链接为准", combined_text)


if __name__ == "__main__":
    unittest.main()
