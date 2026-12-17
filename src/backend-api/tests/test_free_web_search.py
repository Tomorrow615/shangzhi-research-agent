from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.models.enums import AuthorityLevel
from app.services.business_sources import (
    authority_for_search_domain,
    collect_free_web_search_materials,
    normalize_search_result_url,
)


class FreeWebSearchTests(unittest.TestCase):
    def test_normalize_duckduckgo_redirect_url(self) -> None:
        url = normalize_search_result_url(
            "//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.sse.com.cn%2Fdisclosure%2Flistedinfo%2Fannouncement%2F"
        )
        self.assertEqual(
            "https://www.sse.com.cn/disclosure/listedinfo/announcement/",
            url,
        )

    def test_official_domain_is_high_authority(self) -> None:
        self.assertEqual(AuthorityLevel.HIGH.value, authority_for_search_domain("www.sse.com.cn"))
        self.assertEqual(AuthorityLevel.HIGH.value, authority_for_search_domain("data.sec.gov"))

    def test_collect_free_web_search_filters_untrusted_and_unreachable_urls(self) -> None:
        settings = SimpleNamespace(free_web_search_result_limit=5)
        search_results = [
            {
                "title": "上交所公告",
                "url": "https://www.sse.com.cn/disclosure/listedinfo/announcement/",
                "snippet": "用于核对公告。",
            },
            {
                "title": "404 链接",
                "url": "https://www.cninfo.com.cn/not-found-demo",
                "snippet": "不可访问应被过滤。",
            },
            {
                "title": "不可信博客",
                "url": "https://example-blog.invalid/post",
                "snippet": "非白名单应被过滤。",
            },
        ]

        def fake_validate(url: str) -> bool:
            return "not-found-demo" not in url

        with (
            patch("app.services.business_sources.duckduckgo_html_search", return_value=search_results),
            patch("app.services.business_sources.validate_source_url", side_effect=fake_validate),
        ):
            materials = collect_free_web_search_materials(
                settings,
                object_type="STOCK",
                object_name="600519",
                research_goal="分析近期股价波动原因",
                source_strategy="OFFICIAL_FIRST",
                lookback_days=30,
            )

        self.assertEqual(1, len(materials))
        self.assertEqual("https://www.sse.com.cn/disclosure/listedinfo/announcement/", materials[0]["source_url"])
        self.assertEqual(AuthorityLevel.HIGH.value, materials[0]["authority_level"])


if __name__ == "__main__":
    unittest.main()
