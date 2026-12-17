"""Validated, bounded inputs, public financial fixtures, case packs, PDF parsing, and Decimal math."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.services.business_sources import CollectedResearchMaterials, build_material_payload

# Apple condensed consolidated statements of operations, page 1. Annual columns only.
# Values in millions of USD, in order FY2024, FY2025, FY2026.
STATEMENTS = {
    2026: "https://www.apple.com/newsroom/pdfs/fy2026q4/FY26_Q4_Consolidated_Financial_Statements.pdf#page=1",
    2025: "https://www.apple.com/newsroom/pdfs/fy2025-q4/FY25_Q4_Consolidated_Financial_Statements.pdf#page=1",
}
ROWS = [
    ("总营收", "净销售额合计 总收入 Total net sales", 391035, 416161, 478834),
    ("产品收入", "产品业务 硬件 Products", 294866, 307003, 355533),
    ("服务收入", "服务业务 Services", 96169, 109158, 123301),
    ("iPhone 收入", "手机业务 iPhone", 201183, 209586, 254098),
    ("Mac 收入", "电脑业务 Mac", 29984, 33708, 37929),
    ("iPad 收入", "平板业务 iPad", 26694, 28023, 27929),
    ("可穿戴、家居及配件收入", "穿戴设备 Wearables Home Accessories", 37005, 35686, 35577),
    ("大中华区收入", "中国市场 Greater China", 66952, 64377, 82378),
    ("欧洲收入", "欧洲地区 Europe", 101328, 111032, 127604),
    ("美洲收入", "美洲地区 Americas", 167045, 178353, 198083),
    ("研发费用", "研发支出 研发投入 Research and development", 31370, 34550, 45765),
    ("净利润", "净利 Net income", 93736, 112010, 132175),
    ("营业利润", "经营利润 Operating income", 123216, 133050, 158063),
    ("毛利润", "毛利 Gross margin", 180683, 195201, 233602),
]

# Microsoft Form 10-K (FY2023, FY2024, FY2025, fiscal year ended June 30).
# Values in millions of USD.
MICROSOFT_STATEMENTS = {
    2025: "https://www.microsoft.com/en-us/investor/earnings/fy-2025-q4/press-release-webcast",
    2024: "https://www.microsoft.com/en-us/investor/reports/ar24/index.html",
}
MICROSOFT_ROWS = [
    ("总营收", "总收入 营业收入 Total revenue", 211915, 245122, 281724),
    ("毛利润", "毛利 Gross margin", 146052, 171008, 193893),
    ("营业利润", "经营利润 Operating income", 88523, 109433, 128528),
    ("净利润", "净利 Net income", 72361, 88136, 101832),
    ("研发费用", "研发支出 研发投入 Research and development", 27195, 29510, 32488),
    ("生产力与业务流程收入", "办公业务 Microsoft 365 Productivity and Business Processes", 94151, 106820, 120810),
    ("智能云收入", "云计算 Azure Intelligent Cloud", 72944, 87464, 106265),
    ("更多个人计算收入", "个人计算 Windows Xbox More Personal Computing", 44820, 50838, 54649),
]

SAAS_CASE_DOCUMENTS = [
    {
        "title": "01 · CEO 年度经营简报（虚构尽调演示资料）",
        "source": "内部经营简报",
        "text": (
            "# 星云协作 SaaS · FY2025 年度经营复盘（CEO 简报）\n\n"
            "声明：以下商业尽调材料包为结构化演示数据，用于验证多文档交叉分析、矛盾识别与信息缺口检测能力。\n\n"
            "## 收入与客户规模增长\n"
            "FY2025 公司总营收达到 23,400 万元，较 FY2024 的 18,000 万元增长 30.00%。"
            "总付费企业客户数从 FY2024 的 1,250 家增至 FY2025 的 1,600 家，同比增长 28.00%。\n\n"
            "## 产品与 AI 商业化进展\n"
            "Q3 上线「星云 AI 会议与文档助手」后，周活跃团队数从 4,200 个提升至 8,900 个，增长 111.90%。"
            "管理层判断公司正处于高速扩张通道，中大型企业客单价提升明显。"
        ),
    },
    {
        "title": "02 · 财务部核心指标与成本核算（虚构尽调演示资料）",
        "source": "财务核算表",
        "text": (
            "# FY2025 核心财务与费用结构说明\n\n"
            "## 毛利率与算力成本\n"
            "FY2025 综合毛利率为 71.50%，较 FY2024 的 74.00% 下降 2.50 个百分点。"
            "毛利承压的主要原因包括：大模型推理算力成本从 FY2024 的 1,250 万元增至 FY2025 的 2,100 万元，同比增长 68.00%。\n\n"
            "## 销售费用与盈利情况\n"
            "为支撑大客户开拓，销售费用率由 FY2024 的 34.00% 上升至 FY2025 的 40.20%，同比上升 6.20 个百分点。"
            "FY2025 全年净亏损为 1,850 万元，虽较 FY2024 的 2,400 万元收窄 22.92%，但经营现金流仍未实现全年转正。\n\n"
            "## 披露范围与缺口说明\n"
            "本财务附注未披露研发人员具体人数、单客户获客成本（CAC）拆解及未来 12 个月现金流压力测试预测。"
        ),
    },
    {
        "title": "03 · 客户成功部大客户续约与流失纪要（虚构尽调演示资料）",
        "source": "客户访谈纪要",
        "text": (
            "# FY2025 大客户留存（NRR）专项复盘\n\n"
            "## 大客户与中小客群分化\n"
            "尽管公司整体新增客户数增长 28.00%，但年费 50 万元以上的大客户净收入留存率（NRR）"
            "从 FY2024 的 118.00% 下滑至 FY2025 的 104.00%，下降 14.00 个百分点。\n\n"
            "## 流失与缩减原因\n"
            "访谈 12 家未增购或缩减席位的大客户后，共发现两项核心风险：第一，金融与制造客户要求的细粒度权限审计功能延期 4 个月交付；"
            "第二，私有化部署版本在并发超过 2,000 人时出现检索延迟，导致 3 家标杆客户暂停扩购，这与管理层简报中的乐观扩单预期存在明显张力。"
        ),
    },
    {
        "title": "04 · 行业竞品与交付效率观察笔记（虚构尽调演示资料）",
        "source": "行业调研笔记",
        "text": (
            "# 协同 SaaS 竞品交付与定价观察\n\n"
            "## 实施周期对比\n"
            "头部竞品「飞鸽云」通过标准模块化配置，已将中大型客户平均实施周期压缩至 14 天；"
            "而星云协作在 FY2025 的大客户平均实施周期仍高达 38 天，较行业标杆多出 24 天。\n\n"
            "## 商业化隐患\n"
            "过长的定制交付周期不仅推高了实施人力成本（部分计入营业成本，拖累毛利率 2.50 个百分点），"
            "还拉长了客户验收与回款周期。若不重构可配置交付底座，继续依靠销售堆人扩张大客户将进一步恶化费用率。"
        ),
    },
]


class Document(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=24000)


class EvidenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Literal[
        "apple",
        "microsoft",
        "apple_vs_microsoft",
        "saas_case",
        "documents",
        "live_us",
        "live_cn",
    ]
    depth: Literal["quick", "deep", "research"] = "quick"
    online: bool = False
    documents: list[Document] = Field(default_factory=list, max_length=6)
    tickers: list[str] = Field(default_factory=list, max_length=2)
    include_macro: bool = False
    include_web: bool = True

    @model_validator(mode="after")
    def check_documents(self):
        if (self.source == "documents") != bool(self.documents):
            raise ValueError("自带资料与内置研究资料包必须选其一。")
        if sum(len(d.text) for d in self.documents) > 60000:
            raise ValueError("资料总长度不能超过 60,000 字符。")
        cleaned_tickers = [t.strip() for t in self.tickers if t and t.strip()]
        if self.source in {"live_us", "live_cn"}:
            if not (1 <= len(cleaned_tickers) <= 2):
                raise ValueError("实时调研模式请填写 1 到 2 家公司代码或简称。")
            if any(len(t) > 40 for t in cleaned_tickers):
                raise ValueError("单个公司代码或名称不能超过 40 个字符。")
            self.tickers = cleaned_tickers
        elif cleaned_tickers:
            raise ValueError("非实时数据源模式不支持指定标的列表。")
        return self


def public_catalog() -> dict[str, Any]:
    datasets = [
        {
            "id": "apple",
            "title": "Apple 公开财报",
            "subtitle": "FY2024–FY2026 合并损益表（百万美元）",
            "source_note": "Apple FY2025 / FY2026 Q4 合并财务报表第 1 页全年列",
            "badge": "公开披露",
            "entity": "Apple Inc.",
            "periods": "FY2024–FY2026",
            "record_count": 28,
            "documents": STATEMENTS,
            "metrics": [{"name": name, "values": [a, b, c]} for name, _, a, b, c in ROWS],
            "prompts": [
                ("业务增长", "FY2026，iPhone 和服务业务谁的收入增速更快？分别对比同比增速和收入增量。"),
                ("研发效率", "FY2026 研发费用增速是否超过总营收增速？同时核算研发费用率变化。"),
                ("盈利能力", "分析 Apple FY2026 毛利率、营业利润率和净利率的同比变化。"),
            ],
        },
        {
            "id": "microsoft",
            "title": "Microsoft 公开财报",
            "subtitle": "FY2023–FY2025 Form 10-K（百万美元）",
            "source_note": "Microsoft FY2025 Form 10-K（财年截至 6 月 30 日）",
            "badge": "公开披露",
            "entity": "Microsoft Corp.",
            "periods": "FY2023–FY2025",
            "record_count": 16,
            "documents": MICROSOFT_STATEMENTS,
            "metrics": [{"name": name, "values": [a, b, c]} for name, _, a, b, c in MICROSOFT_ROWS],
            "prompts": [
                ("智能云增速", "FY2025 微软智能云与生产力业务流程谁的增速更快？对比增量和同比。"),
                ("盈利结构", "评估 Microsoft FY2025 的毛利率、营业利润率与净利率表现。"),
                ("研发投入", "FY2025 微软研发费用同比变化及占总营收比重如何？"),
            ],
        },
        {
            "id": "apple_vs_microsoft",
            "title": "Apple vs Microsoft 跨公司对比",
            "subtitle": "双巨头财务体量、盈利能力与研发强度对照（46 条证据）",
            "source_note": "Apple 财报 + Microsoft 10-K + 口径差异说明（共同覆盖 FY2024–FY2025）",
            "badge": "跨公司对比",
            "entity": "Apple & Microsoft",
            "periods": "FY2023–FY2026",
            "record_count": 46,
            "documents": {**STATEMENTS, **MICROSOFT_STATEMENTS},
            "metrics": [
                {"name": "Apple · 总营收", "values": [391035, 416161, 478834]},
                {"name": "Microsoft · 总营收", "values": [211915, 245122, 281724]},
                {"name": "Apple · 营业利润", "values": [123216, 133050, 158063]},
                {"name": "Microsoft · 营业利润", "values": [88523, 109433, 128528]},
            ],
            "prompts": [
                ("双巨头盈利与研发对比", "对比 FY2025 Apple 与 Microsoft 的总营收、营业利润率及研发费用率，分析两家公司盈利结构差异并说明口径边界。"),
                ("增速跨公司比较", "FY2025 Microsoft 总营收与净利润增速是否高于 Apple？给出具体差值与倍数关系。"),
                ("信息边界验证", "对比 FY2025 Apple 和 Microsoft 的员工人数与单季度云收入表现。"),
            ],
        },
        {
            "id": "saas_case",
            "title": "星云协作 SaaS 多文档尽调包",
            "subtitle": "4 份内部经营/财务/访谈/竞品文档（含观点冲突与信息缺口）",
            "source_note": "演示用多文档尽调包 · 检验跨文档交叉验证与矛盾识别",
            "badge": "尽调案例",
            "entity": "星云协作 SaaS",
            "periods": "FY2024–FY2025",
            "record_count": 8,
            "documents": {},
            "metrics": [
                {"name": "总营收（万元）", "values": [18000, 23400]},
                {"name": "付费客户（家）", "values": [1250, 1600]},
                {"name": "大客户 NRR（%）", "values": [118, 104]},
            ],
            "prompts": [
                ("交叉核验与风险", "综合 4 份尽调材料，分析星云协作在高速增长背后的核心风险、管理层与客户反馈之间的矛盾，以及尚未披露的信息缺口。"),
                ("毛利与费用归因", "为什么 FY2025 毛利率下降且销售费用率上升？有哪些具体数据支撑？"),
            ],
        },
    ]
    return {
        "documents": STATEMENTS,
        "metrics": [{"name": name, "values": [a, b, c]} for name, _, a, b, c in ROWS],
        "datasets": datasets,
    }


def extract_pdf_text(raw_bytes: bytes, filename: str = "document.pdf", max_chars: int = 24000) -> dict[str, Any]:
    """Extract text from a PDF file page by page without OCR."""
    if not raw_bytes:
        raise ValueError("PDF 文件为空。")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError("服务端未安装 pypdf，无法解析 PDF 文件。") from exc

    try:
        reader = PdfReader(BytesIO(raw_bytes))
    except Exception as exc:
        raise ValueError(f"无法读取 PDF 文件（{filename}）：请确认文件未损坏或未加密。") from exc

    pages: list[str] = []
    total_pages = len(reader.pages)
    extracted_pages = 0
    for idx, page in enumerate(reader.pages, 1):
        try:
            page_text = (page.extract_text() or "").strip()
        except Exception:
            page_text = ""
        cleaned = re.sub(r"[ \t]+\n", "\n", page_text)
        cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
        if cleaned:
            extracted_pages += 1
            pages.append(f"[第 {idx} 页]\n{cleaned}")

    combined = "\n\n".join(pages).strip()
    if not combined:
        raise ValueError("该 PDF 未检测到可提取的文字层，暂不支持纯扫描件 OCR。")

    truncated = False
    if len(combined) > max_chars:
        combined = combined[:max_chars].rstrip()
        truncated = True

    return {
        "title": filename[:120],
        "text": combined,
        "page_count": total_pages,
        "extracted_pages": extracted_pages,
        "char_count": len(combined),
        "truncated": truncated,
    }


def chunks(text: str, size: int = 560):
    """Prefer paragraph or sentence boundaries, keep exact source offsets."""
    pos = 0
    while pos < len(text):
        end = min(len(text), pos + size)
        if end < len(text):
            boundary = max(text.rfind(sep, pos + size // 2, end) for sep in "\n。！？；")
            if boundary != -1:
                end = boundary + 1
        part = text[pos:end]
        if part.strip():
            yield pos + len(part) - len(part.lstrip()), part.strip()
        pos = end


def smart_chunks(text: str, size: int = 560) -> list[dict[str, Any]]:
    """Chunk text while tracking Markdown headings and PDF page markers."""
    results: list[dict[str, Any]] = []
    headings: list[tuple[int, str]] = []
    for match in re.finditer(r"^(#{1,3})\s+(.+)$", text, flags=re.MULTILINE):
        headings.append((match.start(), match.group(2).strip()))

    pages: list[tuple[int, int]] = []
    for match in re.finditer(r"\[第\s*(\d+)\s*页\]", text):
        pages.append((match.start(), int(match.group(1))))

    for offset, part in chunks(text, size=size):
        section = ""
        for h_pos, h_title in headings:
            if h_pos <= offset:
                section = h_title
            else:
                break
        page_num = None
        for p_pos, p_no in pages:
            if p_pos <= offset:
                page_num = p_no
            else:
                break
        results.append(
            {
                "char_start": offset,
                "char_end": offset + len(part),
                "text": part,
                "section": section,
                "page_number": page_num,
            }
        )
    return results


def build_corpus_bundle(
    spec: EvidenceRequest,
    kind: str,
    name: str,
    *,
    settings: Any = None,
    question: str = "",
):
    if spec.source == "live_us":
        from app.agent.live_sources import collect_live_us_bundle
        from app.core.config import get_settings

        return collect_live_us_bundle(
            settings or get_settings(),
            spec.tickers,
            question or name,
            include_macro=spec.include_macro,
            include_web=spec.include_web,
        )
    if spec.source == "live_cn":
        from app.agent.live_sources import collect_live_cn_bundle
        from app.core.config import get_settings

        return collect_live_cn_bundle(
            settings or get_settings(),
            spec.tickers,
            question or name,
            include_web=spec.include_web,
        )

    rows: list[dict[str, Any]] = []
    metrics: dict[str, dict[str, Any]] = {}
    chunk_meta: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()

    def add(title: str, text: str, source: str, url: str | None = None, metric: dict | None = None, meta: dict | None = None):
        key = sha256(re.sub(r"\s+", " ", text).strip().encode()).hexdigest()
        if key in seen:
            return
        seen.add(key)
        row = build_material_payload(
            title=title,
            summary=text[:155],
            content_text=text,
            source_name=source,
            source_url=url,
            source_type="FILE",
            authority_level="HIGH" if url else "MEDIUM",
            published_at=None,
            relevance_score=0,
            dedup_key=key,
        )
        tag = f"SRC_{len(rows) + 1:03d}"
        row.update(topic_tag=tag, is_selected=False)
        rows.append(row)
        if metric:
            metrics[tag] = metric
        if meta:
            chunk_meta[tag] = meta

    def add_company_rows(entity: str, statements: dict[int, str], table_rows: list[tuple], *, prefix_entity: bool, source_label: str):
        for year, url in statements.items():
            for label, aliases, a, b, c in table_rows:
                years_sorted = sorted(statements.keys())
                # Support (FY-2, FY-1, FY) ordered triples for both Apple (2025/2026) and Microsoft (2024/2025).
                if year == years_sorted[-1]:
                    old, new = b, c
                else:
                    old, new = a, b
                title = f"{entity} · FY{year} · {label}" if prefix_entity else f"FY{year} · {label}"
                entity_prefix = f"{entity} " if prefix_entity else ""
                text = (
                    f"{entity_prefix}{label}（{aliases}），单位为百万美元。"
                    f"FY{year - 1} 为 {old}，FY{year} 为 {new}。"
                )
                metric_payload: dict[str, Any] = {
                    "name": label,
                    "year": year,
                    "previous": old,
                    "current": new,
                }
                if prefix_entity or entity != "Apple":
                    metric_payload["entity"] = entity
                add(
                    title,
                    text,
                    f"{entity} FY{year} · {source_label}",
                    url,
                    metric_payload,
                    {"entity": entity, "year": year, "section": label},
                )

    if spec.source == "apple":
        add_company_rows("Apple", STATEMENTS, ROWS, prefix_entity=False, source_label="合并损益表第 1 页")
    elif spec.source == "microsoft":
        add_company_rows("Microsoft", MICROSOFT_STATEMENTS, MICROSOFT_ROWS, prefix_entity=True, source_label="Form 10-K 合并财务报表")
    elif spec.source == "apple_vs_microsoft":
        add_company_rows("Apple", STATEMENTS, ROWS, prefix_entity=True, source_label="合并损益表第 1 页")
        add_company_rows("Microsoft", MICROSOFT_STATEMENTS, MICROSOFT_ROWS, prefix_entity=True, source_label="Form 10-K 合并财务报表")
        add(
            "跨公司财年与口径说明 · Apple vs Microsoft",
            (
                "Apple 财年截至每年 9 月最后一个周六（内置 FY2024、FY2025、FY2026 全年列）；"
                "Microsoft 财年截至每年 6 月 30 日（内置 FY2023、FY2024、FY2025 Form 10-K 全年列）。"
                "两家公司共同覆盖的完整对比财年为 FY2024 与 FY2025，金额单位均为百万美元。"
            ),
            "跨公司研究口径说明",
            meta={"entity": "Apple & Microsoft", "section": "口径说明"},
        )
        add(
            "数据覆盖边界说明 · 未包含维度",
            (
                "当前双公司财报快照仅包含合并损益表及核心业务/地区分部年度收入（百万美元），"
                "不包含员工总数、股价、总市值、现金储备、资产负债表项目、单季度（Q1–Q4）数据或产品出货量。"
            ),
            "跨公司研究口径说明",
            meta={"entity": "Apple & Microsoft", "section": "覆盖边界"},
        )
    elif spec.source == "saas_case":
        for index, doc in enumerate(SAAS_CASE_DOCUMENTS, 1):
            for ch in smart_chunks(doc["text"]):
                title_suffix = f" · {ch['section']}" if ch["section"] else ""
                add(
                    f"{doc['title']}{title_suffix} · 第 {ch['char_start'] + 1}–{ch['char_end']} 字符",
                    ch["text"],
                    doc["source"],
                    meta={
                        "doc_index": index,
                        "doc_title": doc["title"],
                        "section": ch["section"],
                        "page_number": ch["page_number"],
                        "char_start": ch["char_start"],
                        "char_end": ch["char_end"],
                    },
                )
    else:
        for index, document in enumerate(spec.documents, 1):
            for ch in smart_chunks(document.text):
                page_hint = f" · 第 {ch['page_number']} 页" if ch["page_number"] else ""
                add(
                    f"{document.title}{page_hint} · 第 {ch['char_start'] + 1}–{ch['char_end']} 字符",
                    ch["text"],
                    f"导入材料 {index}",
                    meta={
                        "doc_index": index,
                        "doc_title": document.title,
                        "section": ch["section"],
                        "page_number": ch["page_number"],
                        "char_start": ch["char_start"],
                        "char_end": ch["char_end"],
                    },
                )

    if not rows:
        raise ValueError("资料没有可用正文。")
    collected = CollectedResearchMaterials(
        object_type=kind,
        object_name=name,
        display_name=name,
        symbol=None,
        lookback_days=0,
        materials=rows,
        collection_mode="EVIDENCE",
        warnings=[],
    )
    # Keep build_corpus return signature (collected, metrics) compatible.
    return collected, metrics, chunk_meta


def build_corpus(spec: EvidenceRequest, kind: str, name: str):
    collected, metrics, _ = build_corpus_bundle(spec, kind, name)
    return collected, metrics


def compare(metric: dict) -> dict:
    previous, current = metric["previous"], metric["current"]
    unit = metric.get("unit", "百万美元")
    if isinstance(previous, int) and isinstance(current, int) and "unit" not in metric:
        delta: int | float = current - previous
        pct = None
        if previous > 0:
            pct = str((Decimal(delta) * 100 / previous).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    else:
        prev_dec = Decimal(str(previous))
        cur_dec = Decimal(str(current))
        delta_dec = cur_dec - prev_dec
        delta = (
            int(delta_dec)
            if isinstance(previous, int) and isinstance(current, int)
            else float(delta_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        )
        pct = None
        if prev_dec > 0:
            pct = str((delta_dec * 100 / prev_dec).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    base = {k: v for k, v in metric.items() if k != "entity"}
    return {**base, "delta": delta, "growth_pct": pct, "unit": unit}


def compute_ratio(numerator: dict, denominator: dict, ratio_name: str, *, allow_cross_year: bool = False) -> dict:
    """Deterministically compute current/previous ratio (%) and percentage-point delta."""
    ent_a = numerator.get("entity") or "Apple"
    ent_b = denominator.get("entity") or "Apple"
    if ent_a != ent_b:
        raise ValueError(f"比率计算要求同实体指标，当前为 {ent_a} 与 {ent_b}。")
    if not allow_cross_year and numerator["year"] != denominator["year"]:
        raise ValueError(f"比率计算要求同财年指标，当前为 FY{numerator['year']} 与 FY{denominator['year']}。")
    den_cur = Decimal(str(denominator["current"])) if denominator.get("current") is not None else Decimal("0")
    den_prev = Decimal(str(denominator["previous"])) if denominator.get("previous") is not None else Decimal("0")
    if numerator.get("current") is None or den_cur <= 0:
        raise ValueError("分母当年数值必须大于 0。")
    if numerator.get("previous") is None or den_prev <= 0:
        raise ValueError("分母上年数值必须大于 0。")

    num_cur = Decimal(str(numerator["current"]))
    num_prev = Decimal(str(numerator["previous"]))
    cur_ratio = (num_cur * 100 / den_cur).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    prev_ratio = (num_prev * 100 / den_prev).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    pp_delta = (cur_ratio - prev_ratio).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "kind": "ratio",
        "name": ratio_name,
        "entity": ent_a,
        "year": numerator["year"],
        "numerator_name": numerator["name"],
        "denominator_name": denominator["name"],
        "numerator_current": numerator["current"],
        "denominator_current": denominator["current"],
        "numerator_previous": numerator["previous"],
        "denominator_previous": denominator["previous"],
        "current_pct": str(cur_ratio),
        "previous_pct": str(prev_ratio),
        "pp_delta": str(pp_delta),
        "unit": "%",
    }


def cross_compare(metric_a: dict, metric_b: dict, label: str = "") -> dict:
    """Deterministically compare two metrics across entities or categories."""
    comp_a = compare(metric_a)
    comp_b = compare(metric_b)
    ent_a = metric_a.get("entity") or "Apple"
    ent_b = metric_b.get("entity") or "Apple"
    unit_a = comp_a.get("unit", "百万美元")
    unit_b = comp_b.get("unit", "百万美元")

    cur_a = Decimal(str(comp_a["current"]))
    cur_b = Decimal(str(comp_b["current"]))
    diff_dec = cur_a - cur_b
    diff: int | float = (
        int(diff_dec)
        if isinstance(comp_a["current"], int) and isinstance(comp_b["current"], int)
        else float(diff_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    )
    ratio_x = None
    if cur_b > 0:
        ratio_x = str((cur_a / cur_b).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    growth_diff_pp = None
    if comp_a["growth_pct"] is not None and comp_b["growth_pct"] is not None:
        growth_diff_pp = str(
            (Decimal(comp_a["growth_pct"]) - Decimal(comp_b["growth_pct"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        )

    caveats: list[str] = []
    if ent_a != ent_b:
        if {ent_a, ent_b} == {"Apple", "Microsoft"}:
            caveats.append("注：Apple 财年截止 9 月底，Microsoft 财年截止 6 月底。")
        else:
            caveats.append("注：跨公司对比请留意各公司财年截止月份与会计口径差异。")
    if unit_a != unit_b:
        caveats.append(f"注：两项指标计量单位不同（{unit_a} vs {unit_b}）。")
    if comp_a["year"] != comp_b["year"]:
        caveats.append(f"注：两者对比财年不同（FY{comp_a['year']} vs FY{comp_b['year']}）。")

    return {
        "kind": "cross_compare",
        "name": label or f"{ent_a} {comp_a['name']} vs {ent_b} {comp_b['name']}",
        "entity_a": ent_a,
        "entity_b": ent_b,
        "metric_a": comp_a,
        "metric_b": comp_b,
        "current_diff": diff,
        "multiple": ratio_x,
        "growth_diff_pp": growth_diff_pp,
        "caveat": " ".join(caveats),
        "unit": unit_a,
    }
