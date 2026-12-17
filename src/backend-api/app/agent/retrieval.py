"""Lexical BM25, local semantic embeddings, query rewriting, RRF fusion, and reranking."""
from __future__ import annotations

from collections import Counter
import hashlib
import math
import re
from typing import Any, Protocol
import unicodedata

import numpy as np

# Short runs use a unigram, longer Chinese runs use overlapping character bigrams.
_PARTS = re.compile(r"[\u3400-\u9fff]+|[a-z]+|\d+(?:\.\d+)?")
_STOP = {
    "什么", "如何", "哪些", "多少", "怎么", "是否", "为什么", "分别", "情况",
    "请问", "比较", "增长", "变化", "分析", "对比", "评估", "表现", "以及", "和", "与",
}

# Dates, currencies and common financial words should not be the only match.
_GENERIC = set(
    "收入 业务 利润 地区 市场 金额 单位 万美 美元 百万 财年 增速 同比 增量 比重 占比 比率 "
    "apple microsoft 苹果 微软 公司 指标 数据 and net income total revenue".split()
)

# Bilingual semantic concept dictionary (zero remote calls, interpretable concept dimensions).
_CONCEPTS: list[tuple[str, tuple[str, ...]]] = [
    ("total_revenue", ("总营收", "总收入", "净销售额", "营业收入", "营收", "销售额", "total net sales", "total revenue", "revenue", "sales")),
    ("gross_margin", ("毛利润", "毛利", "毛利率", "gross margin", "gross profit")),
    ("operating_income", ("营业利润", "经营利润", "营业利润率", "经营利润率", "operating income", "operating margin")),
    ("net_income", ("净利润", "净利", "净利率", "盈利", "净亏损", "net income", "net margin", "profit")),
    ("rd", ("研发费用", "研发支出", "研发投入", "科研", "研发", "研发费用率", "研发强度", "研究", "r&d", "research and development")),
    ("products", ("产品收入", "产品业务", "硬件", "products")),
    ("services", ("服务收入", "服务业务", "services")),
    ("iphone", ("iphone", "手机", "智能手机")),
    ("mac", ("mac", "电脑", "笔记本")),
    ("ipad", ("ipad", "平板")),
    ("wearables", ("穿戴", "可穿戴", "家居", "配件", "wearables", "accessories")),
    ("greater_china", ("大中华", "中国", "greater china", "china")),
    ("europe", ("欧洲", "europe")),
    ("americas", ("美洲", "北美", "americas")),
    ("productivity", ("生产力", "业务流程", "办公", "microsoft 365", "office", "productivity")),
    ("intelligent_cloud", ("智能云", "云计算", "云业务", "azure", "intelligent cloud", "cloud")),
    ("more_personal_computing", ("个人计算", "windows", "xbox", "more personal computing")),
    ("retention_risk", ("留存", "nrr", "续约", "流失", "风险", "矛盾", "张力", "冲突", "缺口", "延期", "延迟", "交付", "实施")),
    ("cost_expense", ("成本", "算力", "推理", "费用", "销售费用", "毛利承压", "亏损")),
    ("cash_flow", ("经营活动现金流", "经营现金流", "现金流", "operating cash flow", "cash flow")),
    ("balance_sheet", ("总资产", "资产总计", "股东权益", "净资产", "资产负债", "assets", "stockholders equity", "equity")),
    ("market_quote", ("实时行情", "最新价", "涨跌幅", "市盈率", "市净率", "总市值", "最大回撤", "换手率", "k线", "股价", "pe", "pb")),
    ("macro_rate", ("美联储", "联邦基金利率", "美债收益率", "fedfunds", "dgs10", "宏观利率", "无风险利率")),
]

_RATIO_INTENTS: list[tuple[re.Pattern[str], tuple[str, str, str]]] = [
    (re.compile(r"毛利率|gross\s*margin\s*%", re.IGNORECASE), ("毛利润", "总营收", "毛利率")),
    (re.compile(r"营业利润率|经营利润率|operating\s*margin", re.IGNORECASE), ("营业利润", "总营收", "营业利润率")),
    (re.compile(r"净利率|净利润率|net\s*(?:profit\s*)?margin", re.IGNORECASE), ("净利润", "总营收", "净利率")),
    (re.compile(r"研发费用率|研发强度|研发占比|r&d\s*intensity", re.IGNORECASE), ("研发费用", "总营收", "研发费用率")),
    (re.compile(r"智能云占比|云业务占比", re.IGNORECASE), ("智能云收入", "总营收", "智能云营收占比")),
    (re.compile(r"服务收入占比|服务占比", re.IGNORECASE), ("服务收入", "总营收", "服务营收占比")),
    (re.compile(r"iphone\s*占比|手机占比", re.IGNORECASE), ("iPhone 收入", "总营收", "iPhone 营收占比")),
]

_OUT_OF_SCOPE_TERMS = re.compile(
    r"员工人数|员工总数|雇员|人数|headcount|销量|出货量|单价|售价|股价|市值|"
    r"季度|第[一二三四]季度|[Qq][1-4]|半年报|库存周转|现金储备|负债总额|市盈率|分红|回购"
)


def terms(text: str) -> list[str]:
    tokens: list[str] = []
    for part in _PARTS.findall(unicodedata.normalize("NFKC", text).casefold()):
        if "\u3400" <= part[0] <= "\u9fff" and len(part) > 1:
            tokens.extend(part[i : i + 2] for i in range(len(part) - 1))
        else:
            tokens.append(part)
    return [t for t in tokens if t not in _STOP]


def extract_concepts(text: str) -> set[str]:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    matched: set[str] = set()
    for concept, aliases in _CONCEPTS:
        if any(alias in normalized for alias in aliases):
            matched.add(concept)
    return matched


class EmbeddingBackend(Protocol):
    dim: int

    def encode(self, texts: list[str]) -> np.ndarray:
        ...


class LocalSemanticEmbedder:
    """Lightweight deterministic bilingual semantic embedder (hash projection + concept space)."""

    def __init__(self, hash_dim: int = 192):
        self.hash_dim = hash_dim
        self.concept_dim = len(_CONCEPTS)
        self.dim = hash_dim + self.concept_dim
        self._concept_index = {name: idx for idx, (name, _) in enumerate(_CONCEPTS)}

    def _hash_bucket(self, token: str) -> tuple[int, float]:
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % self.hash_dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        return idx, sign

    def encode_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        normalized = unicodedata.normalize("NFKC", text).casefold()

        # Lexical n-gram hashed features
        toks = terms(normalized)
        for tok in toks:
            idx, sign = self._hash_bucket(tok)
            vec[idx] += sign * (1.2 if len(tok) >= 3 else 0.8)

        # Concept features with higher semantic weight for synonym bridging
        for concept in extract_concepts(normalized):
            c_idx = self.hash_dim + self._concept_index[concept]
            vec[c_idx] += 2.6

        norm = float(np.linalg.norm(vec))
        if norm > 0:
            vec /= norm
        return vec

    def encode(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.vstack([self.encode_one(t) for t in texts])


class BM25:
    def __init__(self, documents: dict[str, str]):
        self.tf = {key: Counter(terms(text)) for key, text in documents.items()}
        self.df = Counter(token for counts in self.tf.values() for token in counts)
        self.n = len(self.tf)
        self.avg_len = sum(c.total() for c in self.tf.values()) / max(self.n, 1) or 1

    def search(self, query: str, limit: int = 5) -> list[tuple[str, float]]:
        tokens = set(terms(query))
        k1, b = 1.5, 0.75
        results: list[tuple[str, float]] = []
        for key, counts in self.tf.items():
            norm = k1 * (1 - b + b * counts.total() / self.avg_len)
            score = 0.0
            for term in sorted(tokens.intersection(counts)):
                df = self.df[term]
                idf = math.log1p((self.n - df + 0.5) / (df + 0.5))
                score += idf * counts[term] * (1 + k1) / (counts[term] + norm)
            if score > 0:
                results.append((key, round(score, 5)))
        return sorted(results, key=lambda item: (-item[1], item[0]))[:limit]


def build_index(materials):
    documents: dict[str, str] = {}
    for row in materials:
        title = re.sub(r" · 第 \d+–\d+ 字符$", "", row.title)
        documents[row.topic_tag] = f"{title} {title} {row.content_text}"
    index = BM25(documents)
    # Index aliases separately. A bigram across the boundary of a region name
    # and the generic suffix 收入 (e.g. 区收) is not a match for the region.
    index.labels = {}
    for row in materials:
        label, sep, _ = row.content_text.partition("，单位为")
        if sep:
            cleaned = re.sub(r"^(?:Apple|Microsoft)\s+", "", label)
            index.labels[row.topic_tag] = set(terms(re.sub(r"(?<!总)收入", " ", cleaned)))
    return index


def scoped_search(index, metrics, query, limit):
    ranked = index.search(query, index.n)
    if not metrics:
        return ranked[:limit]

    years = {int(v) for v in re.findall(r"(?<!\d)(20\d{2})(?!\d)", query)}
    # This snapshot has annual monetary amounts only. Avoid returning sales
    # revenue as a substitute for unit sales, quarterly data or a valuation.
    if re.search(r"销量|出货量|单价|售价|股价|市值|利润率|毛利率|季度|[Qq][1-4]|半年报", query):
        return []
    keywords = set(terms(query)) - _GENERIC
    if not years.issubset({2024, 2025, 2026}):
        return []
    if 2024 in years:
        # FY24 is only the comparison column of the FY25 statement.
        if len(years) == 1 and re.search(r"同比|增速|增长|增量", query):
            return []
        years.remove(2024)
        years.add(2025)

    def relevant(key):
        row = metrics.get(key)
        if not row:
            return False
        if years and row["year"] not in years:
            return False
        # Keep the scope tied to this snapshot, even for historical tasks.
        tokens = index.labels.get(key, set())
        return any(len(t) > 1 and not t[0].isdigit() for t in keywords & tokens)

    return [(key, score) for key, score in ranked if relevant(key)][:limit]


def rewrite_and_expand_query(query: str, *, available_entities: set[str] | None = None) -> dict[str, Any]:
    """Extract entities, years, ratio intents, and synonym-expanded sub-queries."""
    normalized = unicodedata.normalize("NFKC", query).casefold()
    entities: set[str] = set()
    if any(k in normalized for k in ("apple", "苹果", "iphone", "ipad", "mac", "大中华")):
        entities.add("Apple")
    if any(k in normalized for k in ("microsoft", "微软", "msft", "智能云", "azure", "生产力", "个人计算")):
        entities.add("Microsoft")
    if available_entities:
        try:
            from app.agent.live_sources import US_TICKER_ALIASES

            for alias, ticker in US_TICKER_ALIASES.items():
                if ticker in available_entities and alias in normalized:
                    entities.add(ticker)
        except Exception:
            pass
        for ent in available_entities:
            if len(ent) >= 2 and ent.casefold() in normalized:
                entities.add(ent)

    years = {int(v) for v in re.findall(r"(?<!\d)(20\d{2})(?!\d)", query)}

    inferred_ratios: list[tuple[str, str, str]] = []
    extra_parts: list[str] = []
    for pattern, ratio_spec in _RATIO_INTENTS:
        if pattern.search(query):
            inferred_ratios.append(ratio_spec)
            extra_parts.extend([ratio_spec[0], ratio_spec[1]])

    if re.search(r"盈利能力|盈利结构|盈利水平|赚钱能力|赚钱效率", query):
        extra_parts.extend(["毛利润", "营业利润", "净利润", "总营收"])
    if re.search(r"科研|研发强度|研发投入|技术投入|技术研发", query):
        extra_parts.extend(["研发费用", "Research and development"])
    if re.search(r"各业务|分部|业务结构", query):
        extra_parts.extend(["产品收入", "服务收入", "智能云收入", "生产力与业务流程收入"])

    concepts = extract_concepts(" ".join([query, *extra_parts]))
    # Add English/Chinese canonical aliases for detected concepts as an expansion query.
    concept_terms: list[str] = []
    for concept, aliases in _CONCEPTS:
        if concept in concepts:
            concept_terms.extend(aliases[:3])

    expanded: list[str] = [query]
    if extra_parts or concept_terms:
        expanded.append(" ".join(dict.fromkeys([*extra_parts, *concept_terms])))

    return {
        "original": query,
        "entities": sorted(entities),
        "years": sorted(years),
        "concepts": sorted(concepts),
        "inferred_ratios": inferred_ratios,
        "expanded_queries": expanded,
    }


class HybridIndex:
    """Hybrid BM25 + dense semantic vector index with RRF fusion and multi-signal reranker."""

    def __init__(self, materials: list[Any], metrics: dict[str, dict[str, Any]] | None = None):
        self.materials = list(materials)
        self.metrics = metrics or {}
        self.bm25 = build_index(self.materials)
        self.embedder = LocalSemanticEmbedder()

        self.keys: list[str] = []
        self.titles: dict[str, str] = {}
        self.texts: dict[str, str] = {}
        self.doc_concepts: dict[str, set[str]] = {}
        self.entities: dict[str, str] = {}
        self.years: dict[str, int] = {}
        self.full_text_lower = ""

        corpus_texts: list[str] = []
        for row in self.materials:
            tag = row.topic_tag
            title = re.sub(r" · 第 \d+–\d+ 字符$", "", row.title or "")
            body = row.content_text or ""
            self.keys.append(tag)
            self.titles[tag] = title
            self.texts[tag] = body
            combined = f"{title} {body}"
            self.doc_concepts[tag] = extract_concepts(combined)
            corpus_texts.append(f"{title} {title} {body}")
            if tag in self.metrics:
                self.entities[tag] = self.metrics[tag].get("entity") or "Apple"
                self.years[tag] = int(self.metrics[tag]["year"])
            elif "Apple" in title and "Microsoft" not in title:
                self.entities[tag] = "Apple"
            elif "Microsoft" in title and "Apple" not in title:
                self.entities[tag] = "Microsoft"

        self.full_text_lower = "\n".join(corpus_texts).casefold()
        self.matrix = self.embedder.encode(corpus_texts)
        self.available_entities = set(self.entities.values())
        self.available_years = {int(m["year"]) for m in self.metrics.values()}
        self.entity_years: dict[str, set[int]] = {}
        self.entity_base_years: dict[str, set[int]] = {}
        for m in self.metrics.values():
            ent = m.get("entity") or "Apple"
            yr = int(m["year"])
            self.entity_years.setdefault(ent, set()).add(yr)
        for ent, yrs in self.entity_years.items():
            self.entity_base_years[ent] = {y - 1 for y in yrs} - yrs
        # Base years that only exist as comparison column in structured statements.
        self.base_only_years = {y - 1 for y in self.available_years} - self.available_years
        non_caveat_docs = sum(
            1
            for row in self.materials
            if row.topic_tag not in self.metrics and getattr(row, "source_name", "") != "跨公司研究口径说明"
        )
        self.is_structured_financial = bool(self.metrics) and non_caveat_docs == 0

    def _vector_search(self, query: str, limit: int) -> list[tuple[str, float]]:
        if not self.keys or self.matrix.shape[0] == 0:
            return []
        q_vec = self.embedder.encode_one(query)
        sims = self.matrix @ q_vec
        pairs = [(self.keys[i], round(float(sims[i]), 5)) for i in range(len(self.keys)) if sims[i] > 0.08]
        return sorted(pairs, key=lambda item: (-item[1], item[0]))[:limit]

    def _scope_allows(self, query: str, rewrite: dict[str, Any]) -> tuple[bool, set[int], set[str], set[str]]:
        """Check domain scope on structured financial snapshots to prevent hallucinated answers."""
        if not self.is_structured_financial:
            return True, set(), set(), set()

        # Hard out-of-scope dimensions (e.g. headcount, unit sales, stock price, quarterly, inventory)
        oom = _OUT_OF_SCOPE_TERMS.search(query)
        if oom:
            return False, set(), set(), set()

        # Unknown region/country not present in financial table
        if re.search(r"日本|韩国|印度|德国|法国|英国|东南亚|拉美", query):
            return False, set(), set(), set()

        # If user asks about a company clearly not in this financial snapshot (e.g. Microsoft in Apple-only pack)
        req_entities = set(rewrite["entities"])
        if req_entities and self.available_entities:
            if not (req_entities & self.available_entities):
                return False, set(), set(), set()
            req_entities = req_entities & self.available_entities

        years = set(rewrite["years"])
        if req_entities:
            scoped_avail = set().union(*(self.entity_years.get(e, set()) for e in req_entities))
            scoped_base = set().union(*(self.entity_base_years.get(e, set()) for e in req_entities))
        else:
            scoped_avail = self.available_years
            scoped_base = self.base_only_years

        valid_years = scoped_avail | scoped_base
        if years and not years.issubset(valid_years):
            return False, set(), set(), set()

        target_years = set(years)
        for base_year in list(scoped_base):
            if base_year in target_years:
                if len(target_years) == 1 and re.search(r"同比|增速|增长|增量|变化|比率|率", query):
                    return False, set(), set(), set()
                target_years.remove(base_year)
                if base_year + 1 in scoped_avail:
                    target_years.add(base_year + 1)

        # Must have either a meaningful financial keyword, a semantic concept, or an inferred ratio intent
        keywords = set(terms(query)) - _GENERIC
        concepts = set(rewrite["concepts"])
        if not concepts and not rewrite["inferred_ratios"] and not any(len(t) > 1 and not t[0].isdigit() for t in keywords):
            return False, set(), set(), set()

        return True, target_years, req_entities, concepts

    def search(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        rewrite = rewrite_and_expand_query(query, available_entities=self.available_entities)
        allowed, target_years, target_entities, query_concepts = self._scope_allows(query, rewrite)
        if not allowed:
            return []

        rrf_scores: dict[str, float] = {k: 0.0 for k in self.keys}
        bm25_best: dict[str, float] = {}
        vec_best: dict[str, float] = {}

        for q_idx, sub_q in enumerate(rewrite["expanded_queries"]):
            weight = 1.0 if q_idx == 0 else 0.75
            b_hits = self.bm25.search(sub_q, len(self.keys))
            for rank, (key, score) in enumerate(b_hits, 1):
                rrf_scores[key] += weight * (1.0 / (60.0 + rank))
                bm25_best[key] = max(bm25_best.get(key, 0.0), score)

            v_hits = self._vector_search(sub_q, len(self.keys))
            for rank, (key, score) in enumerate(v_hits, 1):
                rrf_scores[key] += weight * (1.0 / (60.0 + rank))
                vec_best[key] = max(vec_best.get(key, 0.0), score)

        keywords = set(terms(query)) - _GENERIC
        # For ratio intents, ensure numerator/denominator concepts are prioritized.
        ratio_concepts: set[str] = set()
        for num_name, den_name, _ in rewrite["inferred_ratios"]:
            ratio_concepts |= extract_concepts(f"{num_name} {den_name}")
        all_query_concepts = query_concepts | ratio_concepts

        candidates: list[dict[str, Any]] = []
        for key in self.keys:
            b_score = bm25_best.get(key, 0.0)
            v_score = vec_best.get(key, 0.0)
            if b_score <= 0 and v_score <= 0.16:
                continue

            if self.is_structured_financial and key not in self.metrics:
                # Only retrieve口径/边界说明 rows when the user explicitly asks about reporting basis or scope.
                if not re.search(r"口径|差异|截止|边界|覆盖|包含维度", query):
                    continue
            if self.is_structured_financial and key in self.metrics:
                row_year = self.years.get(key)
                row_entity = self.entities.get(key)
                if target_years and row_year not in target_years:
                    continue
                if target_entities and row_entity not in target_entities:
                    continue

                label_tokens = self.bm25.labels.get(key, set())
                lexical_overlap = any(len(t) > 1 and not t[0].isdigit() for t in (keywords & label_tokens))
                concept_overlap = all_query_concepts & self.doc_concepts[key]
                # Gate structured rows strictly to avoid leaking unrelated metrics into candidate sets.
                if not lexical_overlap and not concept_overlap:
                    continue

            # Lightweight multi-signal reranker
            rerank = rrf_scores[key] * 45.0
            matched_concepts = sorted(all_query_concepts & self.doc_concepts[key])
            if matched_concepts:
                rerank += 0.85 * len(matched_concepts)
            if key in self.metrics:
                if target_years and self.years.get(key) in target_years:
                    rerank += 0.45
                if target_entities and self.entities.get(key) in target_entities:
                    rerank += 0.45
                # Slight bonus for exact label lexical match over concept-only match
                label_tokens = self.bm25.labels.get(key, set())
                if any(len(t) > 1 and not t[0].isdigit() for t in (keywords & label_tokens)):
                    rerank += 0.55
            else:
                # Non-metric document chunks (SaaS case, uploaded PDF/MD, caveats)
                title_tokens = set(terms(self.titles[key])) - _STOP
                rerank += 0.35 * len(keywords & title_tokens)
                # Slightly penalize pure caveat docs unless query explicitly mentions boundary/data coverage
                if "边界" in self.titles[key] and not re.search(r"员工|股价|季度|口径|边界|缺口", query):
                    rerank -= 0.4

            candidates.append(
                {
                    "id": key,
                    "score": round(rerank, 4),
                    "bm25": round(b_score, 4),
                    "vector": round(v_score, 4),
                    "rrf": round(rrf_scores[key], 5),
                    "rerank": round(rerank, 4),
                    "matched_concepts": matched_concepts,
                }
            )

        candidates.sort(key=lambda item: (-item["rerank"], item["id"]))
        return candidates[:limit]


def build_hybrid_index(materials: list[Any], metrics: dict[str, dict[str, Any]] | None = None) -> HybridIndex:
    return HybridIndex(materials, metrics)


def hybrid_search(
    index: HybridIndex,
    query: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    return index.search(query, limit=limit)
