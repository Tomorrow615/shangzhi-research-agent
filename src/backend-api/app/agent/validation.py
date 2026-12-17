"""Model responses are data. Never render model-authored source markers as evidence."""
from __future__ import annotations

from decimal import Decimal
import re
from typing import Any
import unicodedata

from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Selection(Strict):
    source_ids: list[str] = Field(min_length=1, max_length=4)


class Query(Strict):
    query: str = Field(min_length=2, max_length=100)


class Claim(Strict):
    source_ids: list[str] = Field(min_length=1, max_length=6)
    text: str = Field(min_length=2, max_length=600)


class Draft(Strict):
    claims: list[Claim] = Field(max_length=6)


class ReportSection(Strict):
    title: str = Field(min_length=1, max_length=100)
    claims: list[Claim] = Field(default_factory=list, max_length=8)


class StructuredResearchDraft(Strict):
    executive_summary: str = Field(default="", max_length=1000)
    sections: list[ReportSection] = Field(default_factory=list, max_length=8)
    risks_or_conflicts: list[Claim] = Field(default_factory=list, max_length=8)
    information_gaps: list[str] = Field(default_factory=list, max_length=8)


def parse_structured_draft(raw_text: str) -> StructuredResearchDraft:
    """Strip optional markdown code fences, normalize benign shape quirks, and validate."""
    cleaned = (raw_text or "").strip()
    fence = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", cleaned, flags=re.IGNORECASE)
    if fence:
        cleaned = fence.group(1).strip()
    if not cleaned:
        return StructuredResearchDraft()

    import json

    obj = json.loads(cleaned)
    if not isinstance(obj, dict):
        raise ValueError("Expected JSON object for research draft.")

    summary = str(obj.get("executive_summary") or obj.get("summary") or "").strip()[:1000]

    def _clean_claims(raw_list: Any, limit: int) -> list[dict[str, Any]]:
        if not isinstance(raw_list, list):
            return []
        cleaned_items: list[dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            sids = item.get("source_ids")
            if not text or len(text) < 2 or not isinstance(sids, list):
                continue
            valid_sids = [str(s).strip() for s in sids if str(s).strip()][:6]
            if not valid_sids:
                continue
            cleaned_items.append({"text": text[:600], "source_ids": valid_sids})
            if len(cleaned_items) >= limit:
                break
        return cleaned_items

    raw_sections = obj.get("sections")
    norm_sections: list[dict[str, Any]] = []
    if isinstance(raw_sections, list):
        for sec in raw_sections:
            if not isinstance(sec, dict):
                continue
            title = str(sec.get("title") or "研究发现").strip()[:100]
            claims = _clean_claims(sec.get("claims"), 8)
            if title and claims:
                norm_sections.append({"title": title, "claims": claims})
            if len(norm_sections) >= 8:
                break

    # Fallback if model returned flat {"claims": [...]} instead of {"sections": [...]}
    if not norm_sections and isinstance(obj.get("claims"), list):
        flat_claims = _clean_claims(obj.get("claims"), 8)
        if flat_claims:
            norm_sections.append({"title": "研究结论", "claims": flat_claims})

    norm_risks = _clean_claims(obj.get("risks_or_conflicts") or obj.get("risks"), 8)

    raw_gaps = obj.get("information_gaps") or obj.get("gaps") or []
    norm_gaps: list[str] = []
    if isinstance(raw_gaps, list):
        for g in raw_gaps:
            if isinstance(g, dict):
                g_text = str(g.get("text") or g.get("description") or g.get("gap") or "").strip()
            else:
                g_text = str(g).strip()
            if g_text:
                norm_gaps.append(g_text[:300])
            if len(norm_gaps) >= 8:
                break

    return StructuredResearchDraft(
        executive_summary=summary,
        sections=[ReportSection(**s) for s in norm_sections],
        risks_or_conflicts=[Claim(**r) for r in norm_risks],
        information_gaps=norm_gaps,
    )


_NUMBER = re.compile(
    r"[+\-]?\d+(?:\.\d+)?\s*(?:%|个百分点|百分点|pp|倍|万亿美元|亿美元|百万美元|万美元|美元|亿元|万元|元|吨|人次|人|分钟|小时|天|秒|台|次|个|家|件)?"
)


def _normalize_unit(unit: str) -> str:
    u = unit.strip().casefold()
    if u in {"百分点", "个百分点", "pp"}:
        return "个百分点"
    return u


def numbers(text: str):
    normalized = unicodedata.normalize("NFKC", text).replace("−", "-")
    normalized = re.sub(r"(?<=\d),(?=\d{3}(?:[^\d]|$))", "", normalized)
    for match in _NUMBER.finditer(normalized):
        value = match.group().strip()
        number = re.match(r"[+\-]?\d+(?:\.\d+)?", value).group()
        yield Decimal(number), _normalize_unit(value[len(number) :].strip())


def _clause_entity_filter(clause: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    has_apple = bool(re.search(r"apple|苹果", clause, re.I))
    has_ms = bool(re.search(r"microsoft|微软", clause, re.I))
    if has_apple and not has_ms:
        filtered = [r for r in rows if (r.get("entity") or "Apple") == "Apple"]
        return filtered or rows
    if has_ms and not has_apple:
        filtered = [r for r in rows if r.get("entity") == "Microsoft"]
        return filtered or rows

    clause_low = clause.casefold()
    entities = {str(r.get("entity") or "") for r in rows if r.get("entity")}
    if len(entities) >= 2:
        matched: set[str] = set()
        alias_map: dict[str, str] = {}
        try:
            from app.agent.live_sources import US_TICKER_ALIASES

            alias_map = US_TICKER_ALIASES
        except Exception:
            pass
        for ent in entities:
            if ent.casefold() in clause_low:
                matched.add(ent)
            else:
                for alias, ticker in alias_map.items():
                    if ticker == ent and alias in clause_low:
                        matched.add(ent)
                        break
        if matched and len(matched) < len(entities):
            filtered = [r for r in rows if r.get("entity") in matched]
            return filtered or rows
    return rows


def _metric_mismatch(claim: Claim, calculations: dict[str, Any]) -> bool:
    """Restrict explicitly named, single-metric clauses to that metric's values.

    Ambiguous multi-metric clauses still receive the general number check.
    """
    rows = [
        calculations[k]
        for k in claim.source_ids
        if k in calculations and calculations[k].get("kind") not in {"ratio", "cross_compare"}
    ]
    ratio_rows = [
        v
        for v in calculations.values()
        if isinstance(v, dict)
        and v.get("kind") == "ratio"
        and (
            v.get("numerator_id") in claim.source_ids
            or v.get("denominator_id") in claim.source_ids
        )
    ]

    for clause in re.split(r"[，。；！]", claim.text.casefold()):
        # Check ratio clauses first if a specific ratio is unambiguously named
        named_ratios = [r for r in ratio_rows if r["name"].casefold() in clause]
        if len(named_ratios) == 1 and len(ratio_rows) >= 2:
            r = named_ratios[0]
            allowed_pcts = {Decimal(r["current_pct"]), Decimal(r["previous_pct"])}
            allowed_pps = {Decimal(r["pp_delta"]), abs(Decimal(r["pp_delta"]))}
            for value, unit in numbers(clause):
                if unit == "%" and value not in allowed_pcts:
                    return True
                if unit == "个百分点" and value not in allowed_pps:
                    return True

        if len(rows) < 2:
            continue
        scoped_rows = _clause_entity_filter(clause, rows)
        # Skip if clause already mentions a ratio name (e.g. 毛利率 uses 毛利润+总营收)
        if any(r["name"].casefold() in clause for r in ratio_rows):
            continue
        named = [r for r in scoped_rows if r["name"].removesuffix("收入").strip().casefold() in clause]
        if len(named) != 1:
            continue
        metric = named[0]
        expected_unit = _normalize_unit(str(metric.get("unit") or "百万美元"))
        metric_vals = {
            Decimal(str(metric["previous"])),
            Decimal(str(metric["current"])),
            Decimal(str(metric["delta"])),
        }
        for value, unit in numbers(clause):
            if unit == "%" and (metric["growth_pct"] is None or value != Decimal(metric["growth_pct"])):
                return True
            if unit == expected_unit and value not in metric_vals:
                return True
    return False


def verify_claim_detailed(
    claim: Claim,
    evidence: dict[str, str],
    calculations: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Validate a claim and return structured diagnostics on failure, or None when valid."""
    unread = [sid for sid in claim.source_ids if sid not in evidence]
    if unread:
        return {
            "code": "unread_source",
            "detail": f"引用了未读取的来源：{', '.join(unread)}",
            "claim_text": claim.text,
            "source_ids": list(claim.source_ids),
        }
    if re.search(r"(?:SRC|WEB)_\d+|https?://|[\r\n]", claim.text, flags=re.I):
        return {
            "code": "invalid_format",
            "detail": "结论正文不得包含原始来源编号、URL 或换行符。",
            "claim_text": claim.text,
            "source_ids": list(claim.source_ids),
        }

    pool: set[tuple[Decimal, str]] = set()
    for key in claim.source_ids:
        pool.update(numbers(evidence[key]))

    # Include any calculated ratio / cross-compare values grounded on the cited sources
    if calculations:
        for calc in calculations.values():
            if not isinstance(calc, dict):
                continue
            kind = calc.get("kind")
            if kind == "ratio" and (
                calc.get("numerator_id") in claim.source_ids
                or calc.get("denominator_id") in claim.source_ids
            ):
                for field, unit in (("current_pct", "%"), ("previous_pct", "%"), ("pp_delta", "个百分点")):
                    if calc.get(field) is not None:
                        val = Decimal(str(calc[field]))
                        pool.add((val, unit))
                        pool.add((abs(val), unit))
            elif kind == "cross_compare" and (
                calc.get("source_id_a") in claim.source_ids
                or calc.get("source_id_b") in claim.source_ids
            ):
                cmp_unit = _normalize_unit(str(calc.get("unit") or "百万美元"))
                if calc.get("current_diff") is not None:
                    diff_val = Decimal(str(calc["current_diff"]))
                    pool.add((diff_val, cmp_unit))
                    pool.add((abs(diff_val), cmp_unit))
                if calc.get("multiple") is not None:
                    pool.add((Decimal(str(calc["multiple"])), "倍"))
                if calc.get("growth_diff_pp") is not None:
                    gd = Decimal(str(calc["growth_diff_pp"]))
                    pool.add((gd, "个百分点"))
                    pool.add((abs(gd), "个百分点"))

    unsupported: list[str] = []
    for amount, unit in numbers(claim.text):
        if not any(amount == n and (not unit or unit == suffix) for n, suffix in pool):
            unsupported.append(f"{amount}{unit}")
    if unsupported:
        return {
            "code": "unsupported_number",
            "detail": f"数字或单位在所引证据中未找到对应项：{', '.join(unsupported)}",
            "claim_text": claim.text,
            "source_ids": list(claim.source_ids),
        }

    if calculations and _metric_mismatch(claim, calculations):
        return {
            "code": "metric_mismatch",
            "detail": "分句中点名的指标与该指标的实际同比或金额不匹配。",
            "claim_text": claim.text,
            "source_ids": list(claim.source_ids),
        }

    return None


def check_claim(claim: Claim, evidence: dict[str, str], calculations: dict | None = None) -> str | None:
    problem = verify_claim_detailed(claim, evidence, calculations)
    return problem["code"] if problem else None
