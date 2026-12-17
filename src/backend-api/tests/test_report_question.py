from __future__ import annotations

import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from app.api.routes.research import ask_research_report_question
from app.schemas.research import ResearchQuestionRequest
from app.services.report_qa import answer_report_question, select_citations


def build_material(
    *,
    topic_tag: str,
    title: str,
    source_name: str,
    published_at: datetime,
    authority_level: str = "MEDIUM",
    source_url: str = "https://example.com",
) -> SimpleNamespace:
    return SimpleNamespace(
        id=1,
        topic_tag=topic_tag,
        title=title,
        source_name=source_name,
        source_url=source_url,
        authority_level=authority_level,
        summary=f"{title} 摘要",
        content_text=f"{title} 正文",
        published_at=published_at,
        captured_at=published_at,
    )


class ReportQuestionServiceTests(unittest.TestCase):
    def test_answer_report_question_extracts_explicit_citations(self) -> None:
        materials = [
            build_material(
                topic_tag="SRC_001",
                title="材料一",
                source_name="东方财富公开行情接口",
                published_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
            ),
            build_material(
                topic_tag="SRC_002",
                title="材料二",
                source_name="AkShare",
                published_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
            ),
        ]
        captured: dict[str, str] = {}

        def fake_call_model_text(*, prompt: str, system_instruction: str, **_: object) -> str:
            captured["prompt"] = prompt
            captured["system_instruction"] = system_instruction
            return "结论主要来自第二条材料 [SRC_002]。"

        with patch("app.services.report_qa.call_model_text", side_effect=fake_call_model_text):
            result = answer_report_question(
                settings=SimpleNamespace(),
                model=SimpleNamespace(model_name="gemini-2.5-flash", provider_code="gemini"),
                report=SimpleNamespace(markdown_content="# 报告\n内容"),
                materials=materials,
                question="当前最大风险是什么？",
                selected_text="选中的段落",
            )

        self.assertIn("选中的段落", captured["prompt"])
        self.assertIn("当前最大风险是什么？", captured["prompt"])
        self.assertIn("# 报告", captured["prompt"])
        self.assertIn("2-4 条要点", captured["prompt"])
        self.assertIn("避免泛泛而谈", captured["prompt"])
        self.assertEqual("You are a report QA assistant. Use only provided report and materials.", captured["system_instruction"])
        self.assertEqual("gemini-2.5-flash", result.model)
        self.assertEqual("gemini", result.provider)
        self.assertEqual(["SRC_002"], [item.source_id for item in result.citations])
        self.assertEqual("材料二", result.citations[0].title)

    def test_answer_report_question_supports_openai_compatible_models(self) -> None:
        materials = [
            build_material(
                topic_tag="SRC_001",
                title="材料一",
                source_name="Source A",
                published_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
            ),
            build_material(
                topic_tag="SRC_002",
                title="材料二",
                source_name="Source B",
                published_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
            ),
        ]

        def fake_call_model_text(*, prompt: str, system_instruction: str, **_: object) -> str:
            self.assertIn("当前最大风险是什么？", prompt)
            self.assertEqual(
                "You are a report QA assistant. Use only provided report and materials.",
                system_instruction,
            )
            return "回答来自 DeepSeek [SRC_001]。"

        with patch("app.services.report_qa.call_model_text", side_effect=fake_call_model_text):
            result = answer_report_question(
                settings=SimpleNamespace(),
                model=SimpleNamespace(model_name="deepseek-v4-flash", provider_code="openai-compatible"),
                report=SimpleNamespace(markdown_content="# 报告\n内容"),
                materials=materials,
                question="当前最大风险是什么？",
                selected_text="选中的段落",
            )

        self.assertEqual("deepseek-v4-flash", result.model)
        self.assertEqual("openai-compatible", result.provider)
        self.assertEqual(["SRC_001"], [item.source_id for item in result.citations])

    def test_select_citations_falls_back_to_top_materials_when_answer_has_no_markers(self) -> None:
        materials = [
            build_material(
                topic_tag="SRC_001",
                title="材料一",
                source_name="Source A",
                published_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
            ),
            build_material(
                topic_tag="SRC_002",
                title="材料二",
                source_name="Source B",
                published_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
            ),
            build_material(
                topic_tag="SRC_003",
                title="材料三",
                source_name="Source C",
                published_at=datetime(2026, 5, 3, tzinfo=timezone.utc),
            ),
            build_material(
                topic_tag="SRC_004",
                title="材料四",
                source_name="Source D",
                published_at=datetime(2026, 5, 4, tzinfo=timezone.utc),
            ),
        ]

        citations = select_citations("回答中没有任何引用标记。", materials)

        self.assertEqual(["SRC_001", "SRC_002", "SRC_003"], [item.source_id for item in citations])


class ReportQuestionRouteTests(unittest.TestCase):
    def test_route_sorts_materials_before_asking_question(self) -> None:
        newer = build_material(
            topic_tag="SRC_002",
            title="更近的材料",
            source_name="Source B",
            published_at=datetime(2026, 5, 3, tzinfo=timezone.utc),
        )
        older = build_material(
            topic_tag="SRC_001",
            title="更早的材料",
            source_name="Source A",
            published_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        )
        task = SimpleNamespace(
            reports=[
                SimpleNamespace(report_version=1, markdown_content="旧报告", updated_at=None, id=1),
                SimpleNamespace(report_version=2, markdown_content="最新报告", updated_at=None, id=2),
            ],
            selected_model=SimpleNamespace(model_name="gemini-2.5-flash", provider_code="gemini"),
            materials=[older, newer],
        )
        captured: dict[str, list[SimpleNamespace] | str | SimpleNamespace] = {}

        def fake_answer_report_question(*, report, materials, question, selected_text, **_: object):
            captured["report"] = report
            captured["materials"] = materials
            captured["question"] = question
            captured["selected_text"] = selected_text
            return SimpleNamespace(
                answer="已回答 [SRC_002]",
                model="gemini-2.5-flash",
                provider="gemini",
                citations=[
                    SimpleNamespace(
                        source_id="SRC_002",
                        title="更近的材料",
                        source_name="Source B",
                        source_url="https://example.com/b",
                        authority_level="MEDIUM",
                    )
                ],
            )

        with (
            patch("app.api.routes.research.load_task", return_value=task),
            patch("app.api.routes.research.answer_report_question", side_effect=fake_answer_report_question),
        ):
            response = ask_research_report_question(
                task_id=42,
                payload=ResearchQuestionRequest(
                    question="请总结风险",
                    selected_text="用户选中的片段",
                ),
                current_user=SimpleNamespace(user=SimpleNamespace(id=7), role_codes=["user"]),
                db=SimpleNamespace(),
            )

        self.assertEqual("最新报告", captured["report"].markdown_content)
        self.assertEqual(["SRC_002", "SRC_001"], [item.topic_tag for item in captured["materials"]])
        self.assertEqual("请总结风险", captured["question"])
        self.assertEqual("用户选中的片段", captured["selected_text"])
        self.assertEqual("已回答 [SRC_002]", response.answer)
        self.assertEqual(["SRC_002"], [item.source_id for item in response.citations])


if __name__ == "__main__":
    unittest.main()
