"""Tool registry, strict parameter validation, task-scoped isolation, and bounded recovery."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, Field

from app.agent.validation import Query, Selection, Strict


class SearchMaterialsInput(Strict):
    query: str = Field(min_length=2, max_length=120)
    entity: str | None = Field(default=None, max_length=40)
    year: int | None = Field(default=None, ge=2020, le=2030)


class CalculateRatioInput(Strict):
    numerator_id: str = Field(min_length=3, max_length=20)
    denominator_id: str = Field(min_length=3, max_length=20)
    ratio_name: str = Field(min_length=1, max_length=60)


class CrossCompareInput(Strict):
    source_id_a: str = Field(min_length=3, max_length=20)
    source_id_b: str = Field(min_length=3, max_length=20)
    label: str = Field(default="", max_length=80)


class ListCorpusIndexInput(Strict):
    entity: str | None = Field(default=None, max_length=40)
    year: int | None = Field(default=None, ge=2020, le=2030)


class SearchAuthoritativeWebInput(Strict):
    query: str = Field(min_length=2, max_length=120)
    focus: str | None = Field(default=None, max_length=60)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    schema: type[BaseModel]
    description: str
    requires_metrics: bool = False
    min_depth: str = "quick"  # quick | deep | research
    live_search_only: bool = False


TOOL_SPECS: dict[str, ToolSpec] = {
    "read_materials": ToolSpec(
        name="read_materials",
        schema=Selection,
        description="按编号查看当前任务原文，最多四条。",
        requires_metrics=False,
        min_depth="quick",
    ),
    "compare_metrics": ToolSpec(
        name="compare_metrics",
        schema=Selection,
        description="读取年度财报数据，计算增量及同比百分比。涉及比较或增速时优先用此工具。",
        requires_metrics=True,
        min_depth="quick",
    ),
    "search_materials": ToolSpec(
        name="search_materials",
        schema=Query,
        description="以另一个关键词检索当前任务，返回最相关的候选正文。",
        requires_metrics=False,
        min_depth="deep",
    ),
    "calculate_ratio": ToolSpec(
        name="calculate_ratio",
        schema=CalculateRatioInput,
        description="基于同实体同财年的两项财报指标精确计算衍生比率（如毛利率、营业利润率、净利率、研发费用率、业务占比）及同比百分点变动。",
        requires_metrics=True,
        min_depth="research",
    ),
    "cross_compare": ToolSpec(
        name="cross_compare",
        schema=CrossCompareInput,
        description="对两项指标（可跨公司或跨业务）执行精确对比，返回当期差值、倍数及增速差（百分点）。",
        requires_metrics=True,
        min_depth="research",
    ),
    "list_corpus_index": ToolSpec(
        name="list_corpus_index",
        schema=ListCorpusIndexInput,
        description="浏览当前任务全部可用材料索引（标题、实体、年份与来源），用于全面规划检索或核实信息缺口。",
        requires_metrics=False,
        min_depth="research",
    ),
    "search_authoritative_web": ToolSpec(
        name="search_authoritative_web",
        schema=SearchAuthoritativeWebInput,
        description="在权威财经/监管域名白名单内联网检索最新业务动态、分部披露或行业背景（仅在现有材料缺少定性背景时使用，单次任务最多调用2次）。",
        requires_metrics=False,
        min_depth="research",
        live_search_only=True,
    ),
}

_DEPTH_RANK = {"quick": 0, "deep": 1, "research": 2}


def build_tool_definitions(
    *,
    depth: str,
    has_metrics: bool,
    allowed_ids: set[str],
    all_ids: set[str] | None = None,
    allow_live_search: bool = False,
) -> list[dict[str, Any]]:
    rank = _DEPTH_RANK.get(depth, 0)
    tools: list[dict[str, Any]] = []
    sorted_allowed = sorted(allowed_ids)
    sorted_ratio_ids = sorted(allowed_ids)

    for name, spec in TOOL_SPECS.items():
        if spec.requires_metrics and not has_metrics:
            continue
        if spec.live_search_only and not allow_live_search:
            continue
        if _DEPTH_RANK.get(spec.min_depth, 0) > rank:
            continue

        schema = SearchMaterialsInput if (name == "search_materials" and depth == "research") else spec.schema
        params = schema.model_json_schema()

        if schema == Selection:
            params["properties"]["source_ids"]["items"]["enum"] = sorted_allowed
        elif schema == CalculateRatioInput:
            if sorted_ratio_ids:
                params["properties"]["numerator_id"]["enum"] = sorted_ratio_ids
                params["properties"]["denominator_id"]["enum"] = sorted_ratio_ids
        elif schema == CrossCompareInput:
            if sorted_ratio_ids:
                params["properties"]["source_id_a"]["enum"] = sorted_ratio_ids
                params["properties"]["source_id_b"]["enum"] = sorted_ratio_ids

        tools.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": spec.description,
                    "parameters": params,
                },
            }
        )
    return tools
