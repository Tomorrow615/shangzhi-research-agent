from __future__ import annotations

import unittest

from app.services.ai_research import (
    build_analysis_output,
    build_fallback_analysis,
    build_generic_fallback_analysis,
    enhance_business_analysis_output,
    enhance_stock_analysis_output,
    sanitize_report_markdown,
)


class ReportMarkdownCleanupTests(unittest.TestCase):
    def test_nested_json_report_markdown_is_recovered(self) -> None:
        nested = {
            "summary": "外层摘要",
            "report_markdown": '{"summary":"内层摘要","key_findings":["发现 [SRC_001]"],"risks":[],"opportunities":[],"conclusion":"结论 [SRC_001]","report_markdown":"# 干净报告\\n\\n## 摘要\\n\\n正文 [SRC_001]"}',
        }

        output = build_analysis_output(
            payload=nested,
            model_name="deepseek-v4-flash",
            provider_code="openai-compatible",
            raw_response_text=None,
            report_title="股票调研报告",
        )

        self.assertIn("# 干净报告", output.report_markdown)
        self.assertNotIn('"summary"', output.report_markdown)
        self.assertNotIn('"report_markdown"', output.report_markdown)

    def test_json_like_report_markdown_falls_back_to_sections(self) -> None:
        output = build_analysis_output(
            payload={
                "summary": "摘要 [SRC_001]",
                "key_findings": ["发现 [SRC_001]"],
                "risks": ["风险 [SRC_001]"],
                "opportunities": ["机会 [SRC_001]"],
                "conclusion": "结论 [SRC_001]",
                "report_markdown": '{"summary":"坏格式"}',
            },
            model_name="deepseek-v4-flash",
            provider_code="openai-compatible",
            raw_response_text=None,
            report_title="股票调研报告",
        )

        self.assertIn("## 摘要", output.report_markdown)
        self.assertIn("摘要 [SRC_001]", output.report_markdown)
        self.assertNotIn('{"summary"', output.report_markdown)

    def test_engineering_phrases_are_removed_from_report_markdown(self) -> None:
        markdown = """
# 某公司 公司调研报告

## 摘要
当前服务器未取得 某公司 的外部公司披露数据，演示用途：保障报告生成链路完整。[SRC_001]

## 核心发现
- 外部接口暂不可用，已使用演示兜底材料保障报告生成。[SRC_001]

## 风险
- 采集失败导致材料不足。[SRC_001]

## 机会
- 公司研究兜底规则可作为入口。[SRC_001]

## 结论
本报告不构成投资建议。[SRC_001]

## 引用材料
- [SRC_001] 材料
"""

        cleaned = sanitize_report_markdown(markdown)

        self.assertNotIn("演示", cleaned)
        self.assertNotIn("兜底", cleaned)
        self.assertNotIn("采集失败", cleaned)
        self.assertNotIn("接口暂不可用", cleaned)
        self.assertIn("公开信息核验", cleaned)

    def test_stock_fallback_uses_market_data_sections(self) -> None:
        output = build_fallback_analysis(
            stock_name="宁德时代",
            stock_symbol="300750.SZ",
            materials=build_stock_market_materials(),
            lookback_days=30,
            model_name="deepseek-v4-flash",
            raw_response_text=None,
        )

        self.assertIn("## 价格表现", output.report_markdown)
        self.assertIn("## 波动特征", output.report_markdown)
        self.assertIn("## 驱动因素拆解", output.report_markdown)
        self.assertIn("最新价 411.16", output.report_markdown)
        self.assertIn("近 30 日涨跌幅 6.96%", output.report_markdown)
        self.assertIn("最大回撤 10.62%", output.report_markdown)
        self.assertIn("现有公告材料未直接解释价格波动", output.report_markdown)
        self.assertNotIn("第一轮观察", output.report_markdown)
        self.assertNotIn("先看价格表现", output.report_markdown)

    def test_shallow_stock_model_report_is_enhanced_with_market_data(self) -> None:
        original = build_analysis_output(
            payload={
                "summary": "摘要 [SRC_001]",
                "key_findings": ["发现 [SRC_001]"],
                "risks": ["风险 [SRC_001]"],
                "opportunities": ["机会 [SRC_001]"],
                "conclusion": "结论 [SRC_001]",
                "report_markdown": "# 宁德时代 股票调研报告\n\n## 摘要\n\n当前可围绕行情页形成第一轮观察。[SRC_001]\n\n## 核心发现\n\n- 先看价格表现，再核对公告。[SRC_001]\n\n## 风险\n\n- 风险 [SRC_001]\n\n## 机会\n\n- 机会 [SRC_001]\n\n## 结论\n\n结论 [SRC_001]\n\n## 引用材料\n\n- [SRC_001] 材料",
            },
            model_name="deepseek-v4-flash",
            provider_code="openai-compatible",
            raw_response_text=None,
            report_title="宁德时代 股票调研报告",
        )

        enhanced = enhance_stock_analysis_output(
            original,
            stock_name="宁德时代",
            stock_symbol="300750.SZ",
            materials=build_stock_market_materials(),
            lookback_days=30,
        )

        self.assertIn("## 价格表现", enhanced.report_markdown)
        self.assertIn("## 驱动因素拆解", enhanced.report_markdown)
        self.assertIn("最新价 411.16", enhanced.report_markdown)
        self.assertIn("区间最高价 468.75", enhanced.report_markdown)
        self.assertNotIn("第一轮观察", enhanced.report_markdown)
        self.assertNotIn("先看价格表现", enhanced.report_markdown)

    def test_company_fallback_uses_company_sections_and_material_facts(self) -> None:
        output = build_generic_fallback_analysis(
            object_label="公司",
            object_name="Apple",
            materials=build_company_materials(),
            lookback_days=30,
            model_name="deepseek-v4-flash",
            raw_response_text=None,
            report_title="Apple 公司调研报告",
        )

        self.assertIn("## 公司基本面", output.report_markdown)
        self.assertIn("## 经营与财务线索", output.report_markdown)
        self.assertIn("## 事件与舆情", output.report_markdown)
        self.assertIn("收入 383285000000", output.report_markdown)
        self.assertIn("10-K", output.report_markdown)
        self.assertNotIn("兜底", output.report_markdown)
        self.assertNotIn("演示", output.report_markdown)

    def test_shallow_company_model_report_is_enhanced(self) -> None:
        original = build_analysis_output(
            payload={
                "summary": "摘要 [SRC_001]",
                "key_findings": ["发现 [SRC_001]"],
                "risks": ["风险 [SRC_001]"],
                "opportunities": ["机会 [SRC_001]"],
                "conclusion": "结论 [SRC_001]",
                "report_markdown": "# Apple 公司调研报告\n\n## 摘要\n\n当前可先围绕公开入口观察。[SRC_001]\n\n## 核心发现\n\n- 信息较少。[SRC_001]\n\n## 风险\n\n- 风险 [SRC_001]\n\n## 机会\n\n- 机会 [SRC_001]\n\n## 结论\n\n结论 [SRC_001]\n\n## 引用材料\n\n- [SRC_001] 材料",
            },
            model_name="deepseek-v4-flash",
            provider_code="openai-compatible",
            raw_response_text=None,
            report_title="Apple 公司调研报告",
        )

        enhanced = enhance_business_analysis_output(
            original,
            object_label="公司",
            object_name="Apple",
            materials=build_company_materials(),
            lookback_days=30,
        )

        self.assertIn("## 公司基本面", enhanced.report_markdown)
        self.assertIn("## 经营与财务线索", enhanced.report_markdown)
        self.assertIn("收入 383285000000", enhanced.report_markdown)
        self.assertNotIn("当前可先围绕公开入口观察", enhanced.report_markdown)

    def test_commodity_fallback_uses_price_and_driver_sections(self) -> None:
        output = build_generic_fallback_analysis(
            object_label="商品",
            object_name="黄金",
            materials=build_commodity_materials(),
            lookback_days=30,
            model_name="deepseek-v4-flash",
            raw_response_text=None,
            report_title="黄金 商品调研报告",
        )

        self.assertIn("## 价格表现", output.report_markdown)
        self.assertIn("## 供需因素", output.report_markdown)
        self.assertIn("## 宏观因素", output.report_markdown)
        self.assertIn("## 驱动因素拆解", output.report_markdown)
        self.assertIn("区间涨跌幅 +4.25%", output.report_markdown)
        self.assertIn("美国10年期国债收益率", output.report_markdown)
        self.assertNotIn("兜底", output.report_markdown)
        self.assertNotIn("演示", output.report_markdown)


def build_stock_market_materials() -> list[dict[str, str]]:
    return [
        {
            "topic_tag": "SRC_001",
            "title": "宁德时代 实时行情快照",
            "summary": "最新价 411.16，涨跌幅 -0.11%，日内区间 410.00 - 416.50。",
            "content_text": "\n".join(
                [
                    "股票代码：300750.SZ",
                    "股票名称：宁德时代",
                    "最新价：411.16",
                    "涨跌额：-0.47",
                    "涨跌幅：-0.11%",
                    "开盘价：413.00",
                    "最高价：416.50",
                    "最低价：410.00",
                    "昨收价：411.63",
                    "成交量：12,345,600.00",
                    "成交额：5,080,000,000.00",
                    "换手率：0.65%",
                ]
            ),
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
        },
        {
            "topic_tag": "SRC_002",
            "title": "宁德时代 近 30 日走势统计",
            "summary": "区间涨跌幅 6.96%，最高价 468.75，最低价 379.75，最大回撤 10.62%。",
            "content_text": "\n".join(
                [
                    "统计区间交易日数：30",
                    "区间起始收盘价：384.40",
                    "区间结束收盘价：411.16",
                    "区间涨跌幅：6.96%",
                    "近5日涨跌幅：-2.18%",
                    "区间最高价：468.75",
                    "区间最低价：379.75",
                    "区间振幅：23.43%",
                    "最大回撤：10.62%",
                    "上涨天数：15",
                    "下跌天数：13",
                    "平均成交量：13,456,700.00",
                    "平均成交额：5,500,000,000.00",
                ]
            ),
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
        },
        {
            "topic_tag": "SRC_010",
            "title": "宁德时代 2026-05-20 日线记录",
            "summary": "收盘 420.30，涨跌幅 1.20%，日内高低 413.00 - 422.00。",
            "content_text": "交易日：2026-05-20\n收盘价：420.30\n涨跌幅：1.20%",
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
        },
        {
            "topic_tag": "SRC_011",
            "title": "宁德时代 2026-05-21 日线记录",
            "summary": "收盘 416.80，涨跌幅 -0.83%，日内高低 415.00 - 425.00。",
            "content_text": "交易日：2026-05-21\n收盘价：416.80\n涨跌幅：-0.83%",
            "source_name": "东方财富公开行情接口",
            "source_url": "https://quote.eastmoney.com/sz300750.html",
        },
        {
            "topic_tag": "SRC_012",
            "title": "宁德时代 交易所公告入口",
            "summary": "正式公告、问询函和定期报告应优先以交易所披露页面为准。",
            "content_text": "核验用途：正式公告、问询函、定期报告、分红与停复牌事项",
            "source_name": "交易所公告入口",
            "source_url": "https://www.szse.cn/disclosure/listed/notice/index.html",
        },
        {
            "topic_tag": "SRC_013",
            "title": "宁德时代 巨潮资讯公告检索入口",
            "summary": "巨潮资讯可检索宁德时代公告、年报、半年报和临时公告。",
            "content_text": "核验用途：年度报告、季度报告、临时公告、权益分派公告",
            "source_name": "巨潮资讯公告检索入口",
            "source_url": "https://www.cninfo.com.cn/new/fulltextSearch?keyWord=300750",
        },
    ]


def build_company_materials() -> list[dict[str, str]]:
    return [
        {
            "topic_tag": "SRC_001",
            "title": "Apple SEC XBRL 财务事实",
            "summary": "Apple (AAPL) 的 SEC companyfacts 返回了关键财务指标。",
            "content_text": """
{
  "entity_name": "Apple Inc.",
  "cik": 320193,
  "facts": {
    "Revenue": [{"fy": 2023, "fp": "FY", "form": "10-K", "filed": "2023-11-03", "val": 383285000000}],
    "NetIncomeLoss": [{"fy": 2023, "fp": "FY", "form": "10-K", "filed": "2023-11-03", "val": 96995000000}],
    "Assets": [{"fy": 2023, "fp": "FY", "form": "10-K", "filed": "2023-11-03", "val": 352583000000}]
  }
}
""",
            "source_name": "SEC EDGAR Company Facts",
            "source_url": "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json",
            "authority_level": "HIGH",
        },
        {
            "topic_tag": "SRC_002",
            "title": "Apple SEC 近期披露文件",
            "summary": "SEC EDGAR 最近披露：10-K，披露日期 2023-11-03。",
            "content_text": """
[
  {"form": "10-K", "filing_date": "2023-11-03", "document_url": "https://www.sec.gov/example"}
]
""",
            "source_name": "SEC EDGAR Submissions",
            "source_url": "https://data.sec.gov/submissions/CIK0000320193.json",
            "authority_level": "HIGH",
        },
        {
            "topic_tag": "SRC_003",
            "title": "AAPL 新闻与市场情绪",
            "summary": "Alpha Vantage 返回 5 条相关新闻/情绪材料。",
            "content_text": "标题：Apple releases product update\n来源：Reuters\n摘要：市场关注产品周期与服务收入。",
            "source_name": "Alpha Vantage News Sentiment",
            "source_url": "https://www.alphavantage.co/documentation/",
            "authority_level": "MEDIUM",
        },
    ]


def build_commodity_materials() -> list[dict[str, str]]:
    return [
        {
            "topic_tag": "SRC_001",
            "title": "黄金 FRED 价格波动序列",
            "summary": "黄金价格指数在 2026-04-24 至 2026-05-24 从 100.0 变至 104.25，区间涨跌幅 +4.25%。",
            "content_text": """
{
  "series_id": "NASDAQQGLDI",
  "series_name": "Credit Suisse NASDAQ Gold FLOWS103 价格指数",
  "lookback_days": 30,
  "stats": {
    "earliest_date": "2026-04-24",
    "earliest_value": 100.0,
    "latest_date": "2026-05-24",
    "latest_value": 104.25,
    "percent_change": 4.25,
    "high_date": "2026-05-20",
    "high_value": 106.0,
    "low_date": "2026-04-24",
    "low_value": 100.0
  }
}
""",
            "source_name": "Federal Reserve Economic Data (FRED)",
            "source_url": "https://fred.stlouisfed.org/series/NASDAQQGLDI",
            "authority_level": "HIGH",
        },
        {
            "topic_tag": "SRC_002",
            "title": "黄金价格宏观驱动 FRED 序列",
            "summary": "美国10年期国债收益率、实际收益率和美元指数可用于解释黄金价格的宏观压力。",
            "content_text": """
{
  "DGS10": {
    "series_name": "美国10年期国债收益率",
    "stats": {"latest_date": "2026-05-24", "latest_value": 4.12, "percent_change": -2.1}
  },
  "DTWEXBGS": {
    "series_name": "美元广义名义指数",
    "stats": {"latest_date": "2026-05-24", "latest_value": 121.5, "percent_change": 1.2}
  }
}
""",
            "source_name": "Federal Reserve Economic Data (FRED)",
            "source_url": "https://fred.stlouisfed.org/",
            "authority_level": "HIGH",
        },
        {
            "topic_tag": "SRC_003",
            "title": "黄金 商品价格研究框架",
            "summary": "围绕黄金近 30 天价格研究，建议优先核验价格走势、供需变化、库存/储备、宏观变量和事件驱动因素。",
            "content_text": "供需关注：央行储备、ETF 持仓、珠宝消费、避险需求。",
            "source_name": "商品公开信息核验框架",
            "source_url": "",
            "authority_level": "MEDIUM",
        },
    ]


if __name__ == "__main__":
    unittest.main()
