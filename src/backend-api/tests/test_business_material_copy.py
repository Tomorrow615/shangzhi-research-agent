from __future__ import annotations

import unittest

from app.services.business_sources import (
    build_demo_company_materials,
    build_demo_commodity_materials,
)


class BusinessMaterialCopyTests(unittest.TestCase):
    def test_company_material_copy_is_demo_safe(self) -> None:
        materials = build_demo_company_materials(
            display_name="示例公司",
            lookback_days=30,
        )
        rendered = "\n".join(
            str(value)
            for material in materials
            for value in material.values()
            if value is not None
        )

        self.assertNotIn("兜底", rendered)
        self.assertNotIn("演示", rendered)
        self.assertNotIn("接口暂不可用", rendered)
        self.assertIn("公开信息核验", rendered)

    def test_commodity_material_copy_is_demo_safe(self) -> None:
        materials = build_demo_commodity_materials(
            display_name="黄金",
            lookback_days=30,
            research_goal="分析价格波动",
        )
        rendered = "\n".join(
            str(value)
            for material in materials
            for value in material.values()
            if value is not None
        )

        self.assertNotIn("兜底", rendered)
        self.assertNotIn("演示", rendered)
        self.assertNotIn("接口暂不可用", rendered)
        self.assertIn("价格研究框架", rendered)


if __name__ == "__main__":
    unittest.main()
