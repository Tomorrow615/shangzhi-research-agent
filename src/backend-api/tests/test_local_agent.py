from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from app.core.config import Settings
from app.models import Material, ModelConfig, Report
from app.services.ai_research import generate_business_analysis
from app.services.local_demo import label_model_report, sample_materials
from app.services.model_configs import resolve_model_api_key
from app.services.report_qa import answer_report_question


def response(message):
    return BytesIO(json.dumps({"choices": [{"message": message}]}).encode())


def tool_call(ids, name="read_materials"):
    return {"type": "function", "id": "call-1", "function": {
        "name": name, "arguments": json.dumps({"source_ids": ids}),
    }}


class LocalAgentTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(_env_file=None, local_db="test.sqlite3", local_deepseek=True,
                                 deepseek_api_key="test-key", deepseek_model_name="deepseek-flash")
        self.model = ModelConfig(provider_code="openai-compatible", model_name="deepseek-flash",
                                 api_base_url="https://api.deepseek.com")
        rows = sample_materials("COMPANY", "星桥", 30, None, None, None).materials
        self.rows = [Material(**row) for row in rows]
        self.report = Report(title="模拟报告", id=1)
        self.http = self.enterContext(patch("app.services.model_configs.urlopen"))

    def ask(self):
        return answer_report_question(settings=self.settings, model=self.model, report=self.report,
                                      materials=self.rows, question="主要风险是什么？")

    def test_evidence_round_trip(self):
        self.http.side_effect = [
            response({"tool_calls": [tool_call(["SRC_002"])]}),
            response({"content": "应收账款增长快于收入。[SRC_002]"}),
        ]
        result = self.ask()
        first, last = [call.args[0] for call in self.http.call_args_list]
        self.assertEqual(first.full_url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(first.get_header("Authorization"), "Bearer test-key")
        self.assertNotIn("应收账款", str(json.loads(first.data)))
        self.assertEqual(json.loads(first.data)["thinking"], {"type": "disabled"})
        self.assertNotIn("tools", json.loads(last.data))
        evidence = json.loads(last.data)["messages"][-1]
        self.assertEqual(evidence["tool_call_id"], "call-1")
        self.assertEqual(json.loads(evidence["content"]), {"SRC_002": self.rows[1].summary})
        self.assertEqual([c.source_id for c in result.citations], ["SRC_002"])

    def test_reject_invalid_tool_requests(self):
        good = tool_call(["SRC_001"])
        for calls in ([], [good, good], [tool_call(["SRC_999"])], [tool_call(["SRC_001"], "other")],
                      [tool_call([])], [tool_call(["SRC_001"] * 4)]):
            with self.subTest(calls=calls):
                self.http.reset_mock()
                self.http.return_value = response({"tool_calls": calls})
                with self.assertRaises(RuntimeError):
                    self.ask()
                self.http.assert_called_once()

    def test_ungrounded_answers_are_withheld(self):
        for answer in ("没有引用", "未读取的材料 [SRC_003]", "未知 [SRC_999]"):
            self.http.side_effect = [response({"tool_calls": [tool_call(["SRC_001"])]}),
                                     response({"content": answer})]
            result = self.ask()
            self.assertFalse(result.citations)
            self.assertNotIn(answer, result.answer)

    def test_key_scoped_to_configured_endpoint(self):
        self.model.api_base_url = "https://example.invalid"
        self.assertIsNone(resolve_model_api_key(self.model, self.settings))
        self.http.assert_not_called()

    def test_model_error_produces_labelled_local_report(self):
        self.http.side_effect = HTTPError("https://api.deepseek.com", 401, "test", {}, None)
        with self.assertLogs("app.services.ai_research", level="WARNING"):
            output = generate_business_analysis(
                self.settings, model_config=self.model, model_name=self.model.model_name,
                object_type="COMPANY", object_name="星桥", research_goal=None,
                materials=self.rows, lookback_days=30,
            )
        labelled = label_model_report(output, SimpleNamespace(object_name="星桥", materials=self.rows))
        self.assertIn("模型请求失败", labelled.report_markdown)
        self.assertTrue(labelled.used_fallback)
        self.assertEqual(labelled.provider_code, "local")
