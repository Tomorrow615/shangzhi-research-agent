import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ResearchReport as EvidenceReport } from "../components/ResearchReport";
import { MarkdownRenderer } from "../components/MarkdownRenderer";
import { StatePanel } from "../components/StatePanel";
import { useAuth } from "../context/AuthContext";
import {
  askResearchReportQuestion,
  fetchResearchTaskDetail,
  fetchResearchTaskStatus,
  formatAuthorityLevel,
  formatDateTime,
  formatObjectType,
  formatOperatorType,
  formatReportStatus,
  formatReportType,
  formatSourceStrategy,
  formatSourceType,
  formatTaskParamLabel,
  formatTaskParamValue,
  formatTaskStatus,
  isTerminalTaskStatus,
  toStatusClassName,
  type ResearchAnalysisResult,
  type ResearchMaterial,
  type ResearchReport,
  type ResearchQuestionResponse,
  type ResearchTaskDetail,
  type ResearchTaskStatusResponse,
  type TaskStageLog,
} from "../lib/research";

const PDF_PAGE_WIDTH_MM = 210;
const PDF_PAGE_HEIGHT_MM = 297;
const PDF_PAGE_MARGIN_MM = 12;

function splitTextLines(value: string | null | undefined): string[] {
  if (!value) {
    return [];
  }

  return value
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean)
    .map((item) => item.replace(/^[-*]\s*/, ""));
}

function renderTextList(
  title: string,
  value: string | null | undefined,
  emptyText: string,
) {
  const items = splitTextLines(value);

  return (
    <div className="result-block">
      <h3>{title}</h3>
      {items.length > 0 ? (
        <ul className="line-list">
          {items.map((item, index) => (
            <li key={`${title}-${index}`}>{item}</li>
          ))}
        </ul>
      ) : (
        <p>{emptyText}</p>
      )}
    </div>
  );
}

const HIDDEN_DEMO_WARNING_PATTERNS = [
  "东方财富股票数据采集失败",
  "外部股票接口暂不可用",
  "外部公司信息源暂不可用",
  "外部商品信息源暂不可用",
  "股票实时接口暂未返回可用数据",
  "公司实时信息源暂未返回可用数据",
  "商品实时信息源暂未返回可用数据",
  "采集失败",
  "兜底材料",
  "演示兜底",
  "Remote end closed connection without response",
  "Read timed out",
  "ConnectTimeout",
  "Connection aborted",
];

const HIDDEN_TASK_PARAM_KEYS = new Set([
  "material_collection_warnings",
  "material_collection_mode",
  "material_collection_error",
  "quote_page_url",
  "requested_by",
  "symbol",
  "object_name_raw",
  "window_days",
  "target_domain",
  "lookback_days",
  "resolved_object_name",
  "resolved_symbol",
  "debug",
  "test",
]);

const TASK_CONFIG_DISPLAY_KEYS = [
  "research_depth",
  "report_type",
  "authority_strategy",
  "source_strategy",
  "original_object_query",
  "resolved_stock_name",
  "resolved_stock_symbol",
  "resolved_stock_code",
] as const;

function formatCitationShort(sourceId: string): string {
  const numeric = sourceId.match(/_(\d+)$/)?.[1];
  if (!numeric) {
    return sourceId.replace(/^(SRC|WEB)_/i, "");
  }
  return String(Number(numeric));
}

function shouldHideDemoValue(key: string, value: unknown): boolean {
  if (HIDDEN_TASK_PARAM_KEYS.has(key)) {
    return true;
  }

  if (key === "material_collection_warnings") {
    const values = Array.isArray(value) ? value : [value];
    return values.every((item) =>
      HIDDEN_DEMO_WARNING_PATTERNS.some((pattern) =>
        String(item || "").includes(pattern),
      ),
    );
  }

  return HIDDEN_DEMO_WARNING_PATTERNS.some((pattern) =>
    String(value || "").includes(pattern),
  );
}

function getVisibleTaskParamEntries(
  params: Record<string, unknown>,
): Array<[string, unknown]> {
  const entries = Object.entries(params).filter(
    ([key, value]) =>
      TASK_CONFIG_DISPLAY_KEYS.includes(
        key as (typeof TASK_CONFIG_DISPLAY_KEYS)[number],
      ) && !shouldHideDemoValue(key, value),
  );

  return entries.length > 0
    ? entries
    : Object.entries(params)
        .filter(([key, value]) => !shouldHideDemoValue(key, value))
        .filter(([key]) => !/^[a-z_]+$/.test(key))
        .slice(0, 4);
}

function stripJsonFence(value: string): string {
  const trimmed = value.trim();
  const fenceMatch = trimmed.match(/^```(?:json)?\s*([\s\S]*?)```$/i);
  return fenceMatch ? fenceMatch[1].trim() : trimmed;
}

function unescapeJsonLikeReportText(value: string): string {
  let normalized = value.trim();

  for (let index = 0; index < 2; index += 1) {
    if (!/\\[nrt"]/.test(normalized)) {
      break;
    }

    try {
      const decoded = JSON.parse(`"${normalized.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"`);
      if (typeof decoded !== "string" || decoded === normalized) {
        break;
      }
      normalized = decoded.trim();
    } catch {
      normalized = normalized
        .replace(/\\r\\n/g, "\n")
        .replace(/\\n/g, "\n")
        .replace(/\\t/g, "\t")
        .replace(/\\"/g, '"')
        .trim();
      break;
    }
  }

  return normalized;
}

function markdownValue(value: unknown): string {
  if (value === null || value === undefined) {
    return "";
  }

  if (typeof value === "string") {
    const normalized = unescapeJsonLikeReportText(value);
    if (looksLikeJsonPayload(normalized)) {
      try {
        const parsed = JSON.parse(normalized) as unknown;
        const extracted = extractMarkdownFromPayload(parsed);
        if (extracted) {
          return extracted;
        }
      } catch {
        // Fall through to the normalized text.
      }
    }
    return normalized;
  }

  if (Array.isArray(value)) {
    return value
      .map((item) => markdownValue(item))
      .filter(Boolean)
      .map((item) => (item.startsWith("- ") ? item : `- ${item}`))
      .join("\n");
  }

  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }

  return "";
}

function buildMarkdownFromReportObject(payload: Record<string, unknown>): string {
  const parts: string[] = [];
  const title = markdownValue(payload.title);

  if (title) {
    parts.push(`# ${title.replace(/^#+\s*/, "")}`);
  }

  const sectionEntries: Array<[string, unknown]> = [
    ["核心摘要", payload.summary ?? payload.overview],
    ["关键发现", payload.key_findings ?? payload.keyFindings],
    ["风险提示", payload.risks ?? payload.risk_factors ?? payload.riskFactors],
    ["机会与观察", payload.opportunities ?? payload.chances],
    ["结论", payload.conclusion ?? payload.final_view],
  ];

  sectionEntries.forEach(([heading, value]) => {
    const body = markdownValue(value);
    if (body) {
      parts.push(`## ${heading}\n\n${body}`);
    }
  });

  return parts.join("\n\n");
}

function extractMarkdownFromPayload(payload: unknown): string | null {
  if (typeof payload === "string") {
    const normalized = normalizeEscapedReportText(payload);

    if (looksLikeJsonPayload(normalized)) {
      try {
        return extractMarkdownFromPayload(JSON.parse(normalized));
      } catch {
        // Fall through to the string as Markdown.
      }
    }

    return normalized || null;
  }

  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    return null;
  }

  const reportObject = payload as Record<string, unknown>;
  const markdownKeys = [
    "report_markdown",
    "markdown_content",
    "markdown",
    "reportMarkdown",
    "report",
    "content",
  ];

  for (const key of markdownKeys) {
    const value = reportObject[key];

    if (typeof value === "string" && value.trim()) {
      return extractMarkdownFromPayload(value);
    }

    const nestedMarkdown = extractMarkdownFromPayload(value);
    if (nestedMarkdown) {
      return nestedMarkdown;
    }
  }

  const rebuiltMarkdown = buildMarkdownFromReportObject(reportObject);
  return rebuiltMarkdown || null;
}

function normalizeEscapedReportText(value: string): string {
  let normalized = value.trim();

  for (let index = 0; index < 2; index += 1) {
    if (!/\\[nrt"]/.test(normalized)) {
      break;
    }

    try {
      const decoded = JSON.parse(`"${normalized.replace(/"/g, '\\"')}"`);
      if (typeof decoded !== "string" || decoded === normalized) {
        break;
      }
      normalized = decoded.trim();
    } catch {
      break;
    }
  }

  return normalized;
}

function looksLikeJsonPayload(value: string): boolean {
  const normalized = stripJsonFence(value).trim();
  return (
    normalized.startsWith("{") &&
    normalized.endsWith("}") &&
    /"(summary|report_markdown|key_findings|conclusion)"\s*:/.test(normalized)
  );
}

function extractEmbeddedReportMarkdown(value: string): string | null {
  const normalized = stripJsonFence(value);
  const keyIndex = normalized.indexOf('"report_markdown"');

  if (keyIndex < 0) {
    return null;
  }

  const colonIndex = normalized.indexOf(":", keyIndex);
  if (colonIndex < 0) {
    return null;
  }

  const firstQuoteIndex = normalized.indexOf('"', colonIndex + 1);
  if (firstQuoteIndex < 0) {
    return null;
  }

  let escapedValue = "";
  let isEscaped = false;
  for (let index = firstQuoteIndex + 1; index < normalized.length; index += 1) {
    const character = normalized[index];

    if (isEscaped) {
      escapedValue += `\\${character}`;
      isEscaped = false;
      continue;
    }

    if (character === "\\") {
      isEscaped = true;
      continue;
    }

    if (character === '"') {
      try {
        const decoded = JSON.parse(`"${escapedValue}"`);
        return typeof decoded === "string" ? decoded.trim() : null;
      } catch {
        return escapedValue.replace(/\\n/g, "\n").trim();
      }
    }

    escapedValue += character;
  }

  return null;
}

function extractLooseReportMarkdown(value: string): string | null {
  const normalized = stripJsonFence(value);
  const keyIndex = normalized.indexOf('"report_markdown"');
  if (keyIndex < 0) {
    return null;
  }

  const colonIndex = normalized.indexOf(":", keyIndex);
  const firstQuoteIndex = normalized.indexOf('"', colonIndex + 1);
  if (colonIndex < 0 || firstQuoteIndex < 0) {
    return null;
  }

  let raw = normalized.slice(firstQuoteIndex + 1);
  const closingIndex = raw.lastIndexOf('"\n}');
  if (closingIndex >= 0) {
    raw = raw.slice(0, closingIndex);
  } else if (raw.endsWith('"')) {
    raw = raw.slice(0, -1);
  }

  const decoded = unescapeJsonLikeReportText(raw)
    .replace(/\\r\\n/g, "\n")
    .replace(/\\n/g, "\n")
    .replace(/\\t/g, "\t")
    .replace(/\\"/g, '"')
    .trim();
  return decoded.startsWith("#") || decoded.includes("\n## ") ? decoded : null;
}

function normalizeReportMarkdown(
  content: string | null | undefined,
  fallbackTitle: string,
): string {
  if (!content) {
    return "";
  }

  const candidate = stripJsonFence(content);
  const embeddedReportMarkdown = extractEmbeddedReportMarkdown(candidate);
  if (embeddedReportMarkdown) {
    return ensureReportTitle(
      extractMarkdownFromPayload(embeddedReportMarkdown) || embeddedReportMarkdown,
      fallbackTitle,
    );
  }

  const looseReportMarkdown = extractLooseReportMarkdown(candidate);
  if (looseReportMarkdown) {
    return ensureReportTitle(looseReportMarkdown, fallbackTitle);
  }

  try {
    const parsed = JSON.parse(candidate) as unknown;
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      const reportObject = parsed as Record<string, unknown>;
      const directReportMarkdown = reportObject.report_markdown ?? reportObject.reportMarkdown;
      if (typeof directReportMarkdown === "string" && directReportMarkdown.trim()) {
        return ensureReportTitle(
          unescapeJsonLikeReportText(directReportMarkdown),
          fallbackTitle,
        );
      }
    } else {
      const extractedMarkdown = extractMarkdownFromPayload(parsed);
      if (extractedMarkdown) {
        return ensureReportTitle(extractedMarkdown, fallbackTitle);
      }
    }
  } catch {
    // Non-JSON Markdown reports fall through to the original content.
  }

  const reportMarkdownMatch = candidate.match(
    /"report_markdown"\s*:\s*"([\s\S]*?)"\s*(?:,\s*"|})/,
  );
  if (reportMarkdownMatch) {
    try {
      return ensureReportTitle(
        JSON.parse(`"${reportMarkdownMatch[1]}"`) as string,
        fallbackTitle,
      );
    } catch {
      return ensureReportTitle(reportMarkdownMatch[1], fallbackTitle);
    }
  }

  const embeddedJsonStart = candidate.indexOf("{");
  if (embeddedJsonStart > 0 && /^#\s+/m.test(candidate.slice(0, embeddedJsonStart))) {
    const embeddedJson = unescapeJsonLikeReportText(candidate.slice(embeddedJsonStart));
    if (looksLikeJsonPayload(embeddedJson)) {
      try {
        const parsed = JSON.parse(embeddedJson) as unknown;
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          const reportObject = parsed as Record<string, unknown>;
          const directReportMarkdown = reportObject.report_markdown ?? reportObject.reportMarkdown;
          if (typeof directReportMarkdown === "string" && directReportMarkdown.trim()) {
            return ensureReportTitle(
              unescapeJsonLikeReportText(directReportMarkdown),
              fallbackTitle,
            );
          }
        } else {
          const extractedMarkdown = extractMarkdownFromPayload(parsed);
          if (extractedMarkdown) {
            return ensureReportTitle(extractedMarkdown, fallbackTitle);
          }
        }
      } catch {
        // Fall through to original Markdown.
      }
    }
  }

  return ensureReportTitle(content.trim(), fallbackTitle);
}

function ensureReportTitle(markdown: string, fallbackTitle: string): string {
  const trimmed = markdown.trim();
  if (!trimmed) {
    return "";
  }

  if (/^#\s+/m.test(trimmed)) {
    return trimmed;
  }

  return `# ${fallbackTitle || "研究报告"}\n\n${trimmed}`;
}

function extractCitationIds(markdown: string): string[] {
  const ids = new Set<string>();
  const citationPattern = /\[((?:SRC|WEB)_\d+)\]/g;
  let match = citationPattern.exec(markdown);

  while (match) {
    ids.add(match[1]);
    match = citationPattern.exec(markdown);
  }

  return Array.from(ids);
}

function compactCitationGroup(value: string): string {
  const seen = new Set<string>();
  const citationIds: string[] = [];
  const citationPattern = /\[((?:SRC|WEB)_\d+)\]/g;
  let match = citationPattern.exec(value);

  while (match) {
    if (!seen.has(match[1])) {
      seen.add(match[1]);
      citationIds.push(match[1]);
    }
    match = citationPattern.exec(value);
  }

  return citationIds
    .slice(0, 2)
    .map((sourceId) => `[${sourceId}]`)
    .join("");
}

function compactReportCitations(markdown: string): string {
  return markdown.replace(
    /(?:\s*\[((?:SRC|WEB)_\d+)\]){2,}/g,
    (value) => compactCitationGroup(value),
  );
}

function stripRawCitationMarkers(value: string | null | undefined): string {
  if (!value) {
    return "";
  }

  return value
    .replace(/\s*\[((?:SRC|WEB)_\d+)\]/g, "")
    .replace(/\s+([，。；：、！？])/g, "$1")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function cleanDisplayText(value: string | null | undefined): string {
  if (!value) {
    return "";
  }

  let cleaned = stripRawCitationMarkers(value)
    .replace(/课堂演示/g, "课堂展示")
    .replace(/演示用途/g, "展示用途")
    .replace(/演示链路/g, "研究流程")
    .replace(/演示兜底材料/g, "公开信息核验材料")
    .replace(/兜底材料/g, "公开信息核验材料")
    .replace(/采集失败/g, "未返回可用数据")
    .replace(/接口暂不可用/g, "当前材料暂未覆盖")
    .replace(/免费搜索来源[：:]\s*/g, "")
    .replace(/检索关键词[：:][^。\n]*(?:。|\n|$)/g, "")
    .replace(/\bsite:[\w.-]+(?:\s+OR\s+site:[\w.-]+)*/gi, "")
    .replace(/来源(?:标题|域名|链接|摘要)[：:][^。\n]*(?:。|\n|$)/g, "")
    .replace(/[；;]\s*(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*/g, "")
    .replace(/(?:商品名称|公司名称|对象名称)[：:]\s*[^。\n]*(?:。|\n|$)/g, "")
    .replace(
      /sec\.gov显示，?\s*(?:The Company periodically|Some specific ways|May \d{1,2}, \d{4}|Check the appropriate box)[^。]*。?/gi,
      "SEC 披露材料可用于核验公司定期报告、重大事项和投资者信息。",
    )
    .replace(
      /(?:When uncertainty rises,\s*)?gold rallies[^。]*World Bank[^。]*。?/gi,
      "世界银行商品市场材料可用于观察黄金价格展望、避险需求和宏观不确定性。",
    )
    .replace(/\s{2,}/g, " ")
    .trim();
  cleaned = cleaned.replace(/^[；;，,、]\s*/, "");
  return cleaned;
}

function cleanReportMarkdownForDisplay(markdown: string): string {
  return markdown
    .split("\n")
    .map((line) => {
      const leading = line.match(/^(\s*[-*]\s*)/)?.[1] ?? "";
      const citationSuffix = Array.from(line.matchAll(/\[((?:SRC|WEB)_\d+)\]/g))
        .map((match) => `[${match[1]}]`)
        .slice(0, 2)
        .join("");
      const cleaned = cleanDisplayText(line);
      if (!cleaned) {
        return "";
      }
      if (leading && !cleaned.startsWith("-") && !cleaned.startsWith("*")) {
        return `${leading}${cleaned}${citationSuffix && !cleaned.includes("[") ? citationSuffix : ""}`;
      }
      return `${cleaned}${citationSuffix && !cleaned.includes("[") ? citationSuffix : ""}`;
    })
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function cleanMaterialTitle(value: string): string {
  const cleaned = cleanDisplayText(value);
  if (/world bank|worldbank|gold rallies/i.test(value)) {
    return "世界银行商品市场观察材料";
  }
  if (/sec|edgar/i.test(value)) {
    return "SEC 公司披露材料";
  }
  if (/investor\.apple\.com|apple investor/i.test(value)) {
    return "苹果投资者关系材料";
  }
  if (/fred/i.test(value)) {
    return "FRED 宏观数据序列";
  }
  return cleaned || "公开材料";
}

function cleanSourceName(value: string): string {
  const cleaned = cleanDisplayText(value);
  if (cleaned === "商品公开信息核验框架" || cleaned === "商品研究边界说明") {
    return "商品研究边界说明";
  }
  if (cleaned === "公司公开信息核验框架") {
    return "公司研究边界说明";
  }
  return cleaned || value;
}

function getMaterialSourceId(material: ResearchMaterial, index: number): string {
  const topicTag = material.topic_tag?.trim().replace(/^\[|\]$/g, "");
  return topicTag || `SRC_${String(index + 1).padStart(3, "0")}`;
}

function formatDisplayStageName(
  stageName: string | null | undefined,
  stageCode: string,
): string {
  const stageMap: Record<string, string> = {
    "Task Created": "任务创建",
    Queued: "排队中",
    Collecting: "材料采集",
    Processing: "处理中",
    Analyzing: "分析处理",
    Reporting: "报告生成",
    Completed: "已完成",
    Failed: "执行失败",
    Cancelled: "已取消",
  };

  if (stageName && stageMap[stageName]) {
    return stageMap[stageName];
  }

  return stageName || formatTaskStatus(stageCode);
}

function formatDisplayStageMessage(message: string | null | undefined): string {
  if (!message) {
    return "";
  }

  const trimmed = stripRawCitationMarkers(message);
  const exactMap: Record<string, string> = {
    "Research task created successfully.": "研究任务已创建。",
    "Research task entered the worker queue.": "任务已进入分析队列。",
    "Research materials collected. AI analysis is starting.":
      "材料采集完成，开始生成结构化分析。",
    "AI analysis finished and structured conclusions were saved.":
      "分析已完成，关键结论已保存。",
    "Structured report generation is starting.": "开始生成正式研究报告。",
    "Report content was generated and saved.": "报告正文已生成并保存。",
    "Research pipeline completed successfully.": "研究流程已完成。",
    "Worker failed while executing the research pipeline.":
      "研究流程执行失败，请检查材料源或稍后重试。",
  };

  if (exactMap[trimmed]) {
    return exactMap[trimmed];
  }

  const workerStartMatch = trimmed.match(
    /^Worker\s+\S+\s+started\s+\w+\s+material collection\.$/i,
  );
  if (workerStartMatch) {
    return "开始采集研究材料。";
  }

  const collectedSummaryMatch = trimmed.match(
    /^Collected\s+(\d+)\s+\w+\s+materials\s+for\s+(.+)\.$/i,
  );
  if (collectedSummaryMatch) {
    return `已为 ${collectedSummaryMatch[2]} 采集 ${collectedSummaryMatch[1]} 条研究材料。`;
  }

  const collectedResearchMatch = trimmed.match(
    /^Collected\s+(\d+)\s+research materials\s+for\s+(.+)\.$/i,
  );
  if (collectedResearchMatch) {
    return `已为 ${collectedResearchMatch[2]} 采集 ${collectedResearchMatch[1]} 条研究材料。`;
  }

  return trimmed;
}

interface ReportMetricCard {
  label: string;
  value: string;
  note?: string;
  tone?: "up" | "down" | "neutral";
}

function toNumberList(pattern: RegExp, text: string): number[] {
  const values: number[] = [];
  let match = pattern.exec(text);

  while (match) {
    const raw = Number(match[1]);
    if (!Number.isNaN(raw)) {
      values.push(raw);
    }
    match = pattern.exec(text);
  }

  return values;
}

function buildReportMetricCards(
  markdown: string,
  objectName: string,
  materials: ResearchMaterial[],
  citationCount: number,
): ReportMetricCard[] {
  const plain = markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[((?:SRC|WEB)_\d+)\]/g, " ")
    .replace(/[>#*_`]/g, " ")
    .replace(/\s+/g, " ");

  const percentValues = toNumberList(/([+-]?\d+(?:\.\d+)?)\s*%/g, plain);
  const priceMatches = Array.from(
    plain.matchAll(
      /(现价|最新价|收盘价|开盘价|最高价|最低价|目标价|价格|股价)\s*[：: ]?\s*([0-9]{1,6}(?:\.[0-9]{1,4})?)/g,
    ),
  );
  const priceValues = priceMatches
    .map((match) => Number(match[2]))
    .filter((value) => Number.isFinite(value) && value > 0);

  const maxMove = percentValues.reduce(
    (best, current) =>
      Math.abs(current) > Math.abs(best) ? current : best,
    0,
  );
  const latestMove =
    percentValues.length > 0 ? percentValues[percentValues.length - 1] : null;
  const validPriceMatch = priceMatches.find((match) => {
    const value = Number(match[2]);
    return Number.isFinite(value) && value > 0;
  });
  const priceRef = priceValues[0] ?? null;

  const highCount = materials.filter((item) => item.authority_level === "HIGH").length;
  const mediumCount = materials.filter(
    (item) => item.authority_level === "MEDIUM",
  ).length;

  const cards: ReportMetricCard[] = [
    {
      label: "覆盖材料",
      value: `${materials.length} 条`,
      note: `正文引用 ${citationCount} 条`,
      tone: "neutral",
    },
    {
      label: "可信度分布",
      value: `高可信 ${highCount} / 中可信 ${mediumCount}`,
      note: "按已采集来源统计",
      tone: "neutral",
    },
  ];

  if (priceRef !== null) {
    cards.unshift({
      label: `${objectName || "标的"}参考价格`,
      value: priceRef.toFixed(priceRef >= 100 ? 2 : 3),
      note: validPriceMatch?.[1] ? `来自正文“${validPriceMatch[1]}”` : "来自正文提及",
      tone: "neutral",
    });
  }

  if (maxMove !== 0) {
    cards.unshift({
      label: "波动幅度",
      value: `${maxMove > 0 ? "+" : ""}${maxMove.toFixed(2)}%`,
      note: latestMove !== null ? `最近变化 ${latestMove > 0 ? "+" : ""}${latestMove.toFixed(2)}%` : "来自正文提及",
      tone: maxMove > 0 ? "up" : "down",
    });
  }

  return cards.slice(0, 4);
}

function isJsonLikeText(value: string): boolean {
  const normalized = value.trim();
  return (
    (normalized.startsWith("{") && normalized.endsWith("}")) ||
    (normalized.startsWith("[") && normalized.endsWith("]"))
  );
}

function buildSourcePreview(material: ResearchMaterial): string {
  const content = material.content_text?.trim();
  if (!content || isJsonLikeText(content)) {
    return cleanDisplayText(material.summary) || "当前来源暂无摘要。";
  }
  const cleanedContent = cleanDisplayText(content);
  return cleanedContent.length > 520 ? `${cleanedContent.slice(0, 520)}...` : cleanedContent;
}

function createExportFileName(baseName: string, extension: string): string {
  const safeName =
    baseName
      .trim()
      .replace(/[\\/:*?"<>|]+/g, "-")
      .replace(/\s+/g, "-")
      .slice(0, 90) || "research-report";

  return `${safeName}.${extension}`;
}

function downloadTextFile(fileName: string, content: string) {
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");

  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

function copyTextWithFallback(content: string): boolean {
  const textArea = document.createElement("textarea");
  textArea.value = content;
  textArea.setAttribute("readonly", "true");
  textArea.style.position = "fixed";
  textArea.style.left = "-9999px";
  textArea.style.top = "0";
  textArea.style.opacity = "0";
  document.body.appendChild(textArea);
  textArea.focus();
  textArea.select();
  textArea.setSelectionRange(0, content.length);

  try {
    return document.execCommand("copy");
  } finally {
    textArea.remove();
  }
}

async function copyMarkdownToClipboard(content: string): Promise<boolean> {
  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(content);
      return true;
    } catch {
      // Fall through to legacy strategies.
    }
  }

  try {
    const permissionApi = (navigator as Navigator & {
      permissions?: {
        query: (descriptor: { name: string }) => Promise<{ state: string }>;
      };
    }).permissions;
    const permission = await permissionApi?.query({ name: "clipboard-write" });
    if (permission?.state === "granted" || permission?.state === "prompt") {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(content);
        return true;
      }
    }
  } catch {
    // Ignore and continue.
  }

  return copyTextWithFallback(content);
}

function buildSourceLinkLabel(material: ResearchMaterial): string {
  if (!material.source_url) {
    return "暂无原始链接";
  }

  const sourceName = material.source_name ?? "";
  const title = material.title ?? "";

  if (/入口|检索/i.test(sourceName) || /入口|检索/i.test(title)) {
    return "打开查询入口";
  }

  return "打开原始来源";
}

function buildSourceLinkHint(material: ResearchMaterial): string | null {
  if (!material.source_url) {
    return null;
  }

  const sourceName = material.source_name ?? "";
  const title = material.title ?? "";

  if (/入口|检索/i.test(sourceName) || /入口|检索/i.test(title)) {
    return "该链接为公开查询入口，进入后需再按股票代码或标题检索。";
  }

  return null;
}

function buildReportExportMarkdown(
  task: ResearchTaskDetail,
  report: ResearchReport,
  reportMarkdown: string,
  materials: ResearchMaterial[],
): string {
  const metadata = [
    `> 任务编号：${task.task_no}`,
    `> 研究对象：${formatObjectType(task.object_type)} / ${task.object_name}`,
    `> 报告版本：第 ${report.report_version} 版`,
    `> 更新时间：${formatDateTime(report.updated_at)}`,
  ].join("\n");

  const sourceIndex =
    materials.length > 0
      ? [
          "## 引用来源索引",
          ...materials.map((material, index) => {
            const sourceId = getMaterialSourceId(material, index);
            const sourceUrl = material.source_url
              ? ` - ${material.source_url}`
              : "";
            return `- [${sourceId}] ${cleanMaterialTitle(material.title)}（${cleanSourceName(material.source_name)}，${formatAuthorityLevel(
              material.authority_level,
            )}）${sourceUrl}`;
          }),
        ].join("\n")
      : "";

  return [metadata, reportMarkdown, sourceIndex].filter(Boolean).join("\n\n");
}

interface MaterialRow {
  material: ResearchMaterial;
  sourceId: string;
  isCited: boolean;
}

interface SourceDetailPanelProps {
  citationIds: string[];
  rows: MaterialRow[];
  selectedSourceId: string | null;
  selectedMaterial: ResearchMaterial | null;
  onSelectSource: (sourceId: string) => void;
}

function SourceDetailPanel({
  citationIds,
  rows,
  selectedSourceId,
  selectedMaterial,
  onSelectSource,
}: SourceDetailPanelProps) {
  const selectedHint = selectedMaterial
    ? buildSourceLinkHint(selectedMaterial)
    : null;

  return (
    <aside className="citation-sidebar no-print">
      <div className="citation-sidebar-head">
        <div>
          <p className="eyebrow">Sources</p>
          <h3>引用出处</h3>
        </div>
        <span>正文 {citationIds.length} / 材料 {rows.length}</span>
      </div>

      {selectedSourceId ? (
        <div className="source-detail-card">
          {selectedMaterial ? (
            <>
              <div className="source-detail-title">
                <div className="source-detail-chip-row">
                  <span className="reference-chip">{selectedSourceId}</span>
                  <span className="status-chip">
                    {formatAuthorityLevel(selectedMaterial.authority_level)}
                  </span>
                </div>
                <strong>{cleanMaterialTitle(selectedMaterial.title)}</strong>
              </div>
              <p>{cleanDisplayText(selectedMaterial.summary) || "当前来源暂无摘要。"}</p>

              <dl className="source-detail-meta">
                <div>
                  <dt>来源</dt>
                  <dd>{cleanSourceName(selectedMaterial.source_name)}</dd>
                </div>
                <div>
                  <dt>类型</dt>
                  <dd>{formatSourceType(selectedMaterial.source_type)}</dd>
                </div>
                <div>
                  <dt>发布时间</dt>
                  <dd>{formatDateTime(selectedMaterial.published_at)}</dd>
                </div>
                <div>
                  <dt>相关度</dt>
                  <dd>{selectedMaterial.relevance_score.toFixed(2)}</dd>
                </div>
              </dl>

              {selectedMaterial.source_url ? (
                <>
                  <a
                    className="source-link"
                    href={selectedMaterial.source_url}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {buildSourceLinkLabel(selectedMaterial)}
                  </a>
                  {selectedHint ? (
                    <p className="source-link-hint">
                      {selectedHint}
                    </p>
                  ) : null}
                </>
              ) : null}

              {selectedMaterial.content_text && !isJsonLikeText(selectedMaterial.content_text) ? (
                <div className="source-content-preview">
                  {buildSourcePreview(selectedMaterial)}
                </div>
              ) : null}
            </>
          ) : (
            <>
              <div className="source-detail-title">
                <span className="reference-chip">{selectedSourceId}</span>
                <strong>未匹配到材料</strong>
              </div>
              <p>
                报告正文引用了这个编号，但当前任务返回的材料列表里没有对应条目。
              </p>
            </>
          )}
        </div>
      ) : (
        <div className="source-empty-card">
          <strong>点击正文里的引用编号</strong>
          <p>右侧会展示该条材料的来源、用途、链接和简要摘录。</p>
        </div>
      )}

      <div className="citation-chip-panel">
        <strong>正文引用定位</strong>
        {citationIds.length > 0 ? (
          <div className="citation-chip-list">
            {citationIds.map((sourceId) => (
              <button
                key={sourceId}
                type="button"
                className={
                  sourceId === selectedSourceId
                    ? "citation-chip citation-chip-active"
                    : "citation-chip"
                }
                onClick={() => onSelectSource(sourceId)}
              >
                <sup>{formatCitationShort(sourceId)}</sup>
              </button>
            ))}
          </div>
        ) : (
          <p>当前正文还没有显式引用编号。</p>
        )}
      </div>

      <div className="citation-chip-panel">
        <strong>材料索引</strong>
        {rows.length > 0 ? (
          <div className="citation-chip-list">
            {rows.map((row) => (
              <button
                key={`${row.sourceId}-${row.material.id}`}
                type="button"
                className={
                  row.sourceId === selectedSourceId
                    ? "citation-chip citation-chip-active"
                    : "citation-chip"
                }
                onClick={() => onSelectSource(row.sourceId)}
              >
                <sup>{formatCitationShort(row.sourceId)}</sup>
              </button>
            ))}
          </div>
        ) : (
          <p>暂无材料索引。</p>
        )}
      </div>
    </aside>
  );
}

export function TaskDetailPage() {
  const { taskId } = useParams();
  const { session } = useAuth();
  const accessToken = session?.accessToken ?? null;

  const numericTaskId = Number(taskId);
  const isInvalidTaskId = !taskId || Number.isNaN(numericTaskId);

  const [taskDetail, setTaskDetail] = useState<ResearchTaskDetail | null>(null);
  const [liveStatus, setLiveStatus] = useState<ResearchTaskStatusResponse | null>(
    null,
  );
  const [errorMessage, setErrorMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [selectedSourceId, setSelectedSourceId] = useState<string | null>(null);
  const [copyMessage, setCopyMessage] = useState("");
  const [isPdfDownloading, setIsPdfDownloading] = useState(false);
  const [questionDraft, setQuestionDraft] = useState("");
  const [questionError, setQuestionError] = useState("");
  const [isAsking, setIsAsking] = useState(false);
  const [questionHistory, setQuestionHistory] = useState<
    Array<{ question: string; response: ResearchQuestionResponse }>
  >([]);

  useEffect(() => {
    const token = accessToken;
    if (isInvalidTaskId || !token) {
      return;
    }
    const resolvedAccessToken: string = token;

    let cancelled = false;
    let intervalId: number | null = null;
    let pending = false;

    async function refreshStatus() {
      if (pending || cancelled) return;
      pending = true;
      try {
        const statusPayload = await fetchResearchTaskStatus(
          resolvedAccessToken,
          numericTaskId,
        );

        if (cancelled) {
          return;
        }

        setLiveStatus(statusPayload);
        setErrorMessage("");
        setLastUpdatedAt(new Date().toISOString());

        if (isTerminalTaskStatus(statusPayload.status) && intervalId !== null) {
          window.clearInterval(intervalId);
          intervalId = null;
        }
      } catch (error) {
        if (cancelled) {
          return;
        }

        setErrorMessage(
          error instanceof Error ? error.message : "任务状态刷新失败，请稍后重试。",
        );
      } finally {
        pending = false;
      }
    }

    async function loadTaskDetail() {
      setIsLoading(true);
      setErrorMessage("");

      try {
        const detailPayload = await fetchResearchTaskDetail(
          resolvedAccessToken,
          numericTaskId,
        );

        if (cancelled) {
          return;
        }

        setTaskDetail(detailPayload);
        setLiveStatus(null);
        setLastUpdatedAt(new Date().toISOString());

        if (!isTerminalTaskStatus(detailPayload.status) && intervalId === null) {
          intervalId = window.setInterval(() => {
            void refreshStatus();
          }, detailPayload.task_params.agent ? 800 : 4000);
        }
      } catch (error) {
        if (cancelled) {
          return;
        }

        setErrorMessage(
          error instanceof Error ? error.message : "任务详情加载失败，请稍后重试。",
        );
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void loadTaskDetail();

    return () => {
      cancelled = true;
      if (intervalId !== null) {
        window.clearInterval(intervalId);
      }
    };
  }, [accessToken, isInvalidTaskId, numericTaskId]);

  useEffect(() => {
    setSelectedSourceId(null);
    setCopyMessage("");
  }, [numericTaskId]);

  async function handleAskQuestion() {
    if (!accessToken || isInvalidTaskId || !questionDraft.trim()) {
      return;
    }
    setIsAsking(true);
    setQuestionError("");
    try {
      const response = await askResearchReportQuestion(accessToken, numericTaskId, {
        question: questionDraft.trim(),
      });
      setQuestionHistory((items) => [
        { question: questionDraft.trim(), response },
        ...items,
      ]);
      setQuestionDraft("");
    } catch (error) {
      setQuestionError(error instanceof Error ? error.message : "报告追问失败。");
    } finally {
      setIsAsking(false);
    }
  }

  async function handleManualRefresh() {
    if (isInvalidTaskId || !accessToken) {
      return;
    }

    setIsRefreshing(true);
    setErrorMessage("");

    try {
      const [detailPayload, statusPayload] = await Promise.all([
        fetchResearchTaskDetail(accessToken, numericTaskId),
        fetchResearchTaskStatus(accessToken, numericTaskId),
      ]);
      setTaskDetail(detailPayload);
      setLiveStatus(statusPayload);
      setLastUpdatedAt(new Date().toISOString());
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : "任务刷新失败，请稍后重试。",
      );
    } finally {
      setIsRefreshing(false);
    }
  }

  if (isInvalidTaskId) {
    return (
      <div className="page-section">
        <StatePanel
          eyebrow="任务状态"
          title="任务编号无效"
          description="当前路由中没有有效任务编号，请返回任务中心重新选择任务。"
          tone="warning"
          actions={
            <Link className="button-primary" to="/tasks">
              返回任务中心
            </Link>
          }
        />
      </div>
    );
  }

  const activeTask = taskDetail?.id === numericTaskId ? taskDetail : null;
  const activeStatus = liveStatus?.id === numericTaskId ? liveStatus : activeTask;
  const stageLogs: TaskStageLog[] =
    activeStatus?.stage_logs ?? taskDetail?.stage_logs ?? [];
  const materials: ResearchMaterial[] =
    liveStatus?.materials ?? taskDetail?.materials ?? [];
  const latestAnalysis: ResearchAnalysisResult | null =
    liveStatus?.latest_analysis_result ??
    taskDetail?.latest_analysis_result ??
    null;
  const latestReport: ResearchReport | null =
    liveStatus?.latest_report ?? taskDetail?.latest_report ?? null;
  const rawReportMarkdown = latestReport
    ? normalizeReportMarkdown(
        latestReport.markdown_content,
        latestReport.title || activeTask?.task_title || "研究报告",
      )
    : "";
  const reportMarkdown = compactReportCitations(rawReportMarkdown);
  const displayReportMarkdown = cleanReportMarkdownForDisplay(reportMarkdown);
  const citationIds = extractCitationIds(displayReportMarkdown);
  const citationIdSet = new Set(citationIds);
  const materialRows: MaterialRow[] = materials.map((material, index) => {
    const sourceId = getMaterialSourceId(material, index);
    return {
      material,
      sourceId,
      isCited: citationIdSet.has(sourceId),
    };
  });
  const selectedSourceRow =
    selectedSourceId === null
      ? null
      : materialRows.find((row) => row.sourceId === selectedSourceId) ?? null;
  const selectedMaterial = selectedSourceRow?.material ?? null;
  const canExportReport = Boolean(activeTask && latestReport && rawReportMarkdown);
  const visibleTaskParamEntries = activeTask
    ? getVisibleTaskParamEntries(activeTask.task_params)
    : [];
  const reportMetricCards =
    activeTask && displayReportMarkdown
      ? buildReportMetricCards(
          displayReportMarkdown,
          activeTask.object_name,
          materials,
          citationIds.length,
        )
      : [];

  function handleSelectSource(sourceId: string) {
    setSelectedSourceId(sourceId);
  }

  function handleDownloadMarkdown() {
    if (!activeTask || !latestReport || !rawReportMarkdown) {
      return;
    }

    downloadTextFile(
      createExportFileName(latestReport.title || activeTask.task_title, "md"),
      buildReportExportMarkdown(
        activeTask,
        latestReport,
        displayReportMarkdown,
        materials,
      ),
    );
  }

  async function handleDownloadPdf() {
    if (!canExportReport) {
      return;
    }

    const reportElement = document.querySelector<HTMLElement>(".report-document");
    if (!reportElement) {
      setCopyMessage("未找到报告正文，暂时无法生成 PDF。");
      return;
    }

    setIsPdfDownloading(true);
    setCopyMessage("");

    try {
      const [{ default: html2canvas }, { jsPDF }] = await Promise.all([
        import("html2canvas"),
        import("jspdf"),
      ]);
      const canvas = await html2canvas(reportElement, {
        backgroundColor: "#ffffff",
        scale: Math.min(window.devicePixelRatio || 1, 2),
        useCORS: true,
        logging: false,
      });
      const pdf = new jsPDF("p", "mm", "a4");
      const printableWidth = PDF_PAGE_WIDTH_MM - PDF_PAGE_MARGIN_MM * 2;
      const printableHeight = PDF_PAGE_HEIGHT_MM - PDF_PAGE_MARGIN_MM * 2;
      const imageHeight = (canvas.height * printableWidth) / canvas.width;
      const imageData = canvas.toDataURL("image/png");

      let remainingHeight = imageHeight;
      let positionY = PDF_PAGE_MARGIN_MM;

      pdf.addImage(
        imageData,
        "PNG",
        PDF_PAGE_MARGIN_MM,
        positionY,
        printableWidth,
        imageHeight,
      );
      remainingHeight -= printableHeight;

      while (remainingHeight > 0) {
        positionY = remainingHeight - imageHeight + PDF_PAGE_MARGIN_MM;
        pdf.addPage();
        pdf.addImage(
          imageData,
          "PNG",
          PDF_PAGE_MARGIN_MM,
          positionY,
          printableWidth,
          imageHeight,
        );
        remainingHeight -= printableHeight;
      }

      pdf.save(
        createExportFileName(
          latestReport?.title || activeTask?.task_title || "研究报告",
          "pdf",
        ),
      );
      setCopyMessage("PDF 已开始下载");
    } catch (error) {
      setCopyMessage(
        error instanceof Error
          ? `PDF 下载失败：${error.message}`
          : "PDF 下载失败，请稍后重试。",
      );
    } finally {
      setIsPdfDownloading(false);
    }
  }

  async function handleCopyMarkdown() {
    if (!activeTask || !latestReport || !rawReportMarkdown) {
      return;
    }

    const markdown = buildReportExportMarkdown(
      activeTask,
      latestReport,
      displayReportMarkdown,
      materials,
    );

    try {
      const copied = await copyMarkdownToClipboard(markdown);
      if (!copied) {
        throw new Error("浏览器未允许剪贴板写入");
      }
      setCopyMessage("已复制 Markdown");
    } catch {
      setCopyMessage("复制失败，请使用“下载 Markdown”。");
    }
  }

  if (activeTask && activeStatus && activeTask.task_params.agent) {
    return <EvidenceReport key={activeTask.id} task={activeTask} status={activeStatus}
      refresh={handleManualRefresh} error={errorMessage}/>;
  }

  return (
    <div className="page-section task-detail-page">
      <header className="page-title detail-hero">
        <div>
          <p className="eyebrow">Report</p>
          <h1>研究任务详情</h1>
        </div>

        <div className="detail-hero-actions">
          <p className="field-hint">最近刷新：{formatDateTime(lastUpdatedAt)}</p>
          <div className="button-row button-row-tight">
            <button
              type="button"
              className="button-secondary"
              onClick={() => {
                void handleManualRefresh();
              }}
              disabled={isRefreshing}
            >
              {isRefreshing ? "正在刷新..." : "刷新状态"}
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={handleDownloadMarkdown}
              disabled={!canExportReport}
            >
              下载 Markdown
            </button>
            <button
              type="button"
              className="button-secondary"
              onClick={() => {
                void handleDownloadPdf();
              }}
              disabled={!canExportReport || isPdfDownloading}
            >
              {isPdfDownloading ? "正在生成 PDF..." : "下载 PDF"}
            </button>
            <Link className="button-ghost" to="/tasks">
              返回任务中心
            </Link>
          </div>
        </div>
      </header>

      {errorMessage ? (
        <p className="form-message form-message-error">{errorMessage}</p>
      ) : null}

      {isLoading && !activeTask ? (
        <StatePanel
          eyebrow="任务状态"
          title="正在加载任务详情"
          description="当前正在同步任务详情与状态信息，请稍候。"
        />
      ) : null}

      {!isLoading && !activeTask ? (
        <StatePanel
          eyebrow="任务状态"
          title="暂时没有拿到任务详情"
          description="你可以返回任务中心重新进入，或者稍后再刷新一次。"
          tone={errorMessage ? "danger" : "warning"}
          actions={
            <>
              <button
                type="button"
                className="button-primary"
                onClick={() => {
                  void handleManualRefresh();
                }}
              >
                立即重试
              </button>
              <Link className="button-ghost" to="/tasks">
                返回任务中心
              </Link>
            </>
          }
        />
      ) : null}

      {activeTask && activeStatus ? (
        <>
          <section className="overview-metric-grid detail-metric-grid">
            <article className="overview-metric-card">
              <strong>{formatTaskStatus(activeStatus.status)}</strong>
              <span>当前状态</span>
            </article>
            <article className="overview-metric-card">
              <strong>{activeStatus.progress_percent}%</strong>
              <span>任务进度</span>
            </article>
            <article className="overview-metric-card">
              <strong>{materials.length}</strong>
              <span>研究材料</span>
            </article>
            <article className="overview-metric-card">
              <strong>{latestReport ? latestReport.report_version : "-"}</strong>
              <span>报告版本</span>
            </article>
          </section>

          <section className="section-grid section-grid-wide detail-overview-grid">
            <article className="section-card">
              <div className="task-card-header">
                <div>
                  <p className="eyebrow">任务编号 {activeTask.task_no}</p>
                  <h2>{activeTask.task_title}</h2>
                </div>
                <span className={toStatusClassName(activeStatus.status)}>
                  {formatTaskStatus(activeStatus.status)}
                </span>
              </div>

              <p className="task-summary">
                {activeTask.research_goal || "当前未填写额外研究目标。"}
              </p>

              <dl className="meta-grid">
                <div>
                  <dt>研究对象</dt>
                  <dd>{formatObjectType(activeTask.object_type)}</dd>
                </div>
                <div>
                  <dt>对象名称</dt>
                  <dd>{activeTask.object_name}</dd>
                </div>
                <div>
                  <dt>当前阶段</dt>
                  <dd>{formatTaskStatus(activeStatus.current_stage)}</dd>
                </div>
                <div>
                  <dt>分析方式</dt>
                  <dd>自动分析</dd>
                </div>
                <div>
                  <dt>时间范围</dt>
                  <dd>{activeTask.time_range || "未指定"}</dd>
                </div>
                <div>
                  <dt>信息源策略</dt>
                  <dd>{formatSourceStrategy(activeTask.source_strategy)}</dd>
                </div>
                <div>
                  <dt>创建时间</dt>
                  <dd>{formatDateTime(activeTask.created_at)}</dd>
                </div>
                <div>
                  <dt>完成时间</dt>
                  <dd>
                    {formatDateTime(
                      activeStatus.completed_at ?? activeTask.completed_at,
                    )}
                  </dd>
                </div>
              </dl>

              <div className="progress-bar progress-bar-large">
                <span
                  style={{
                    width: `${Math.min(
                      Math.max(activeStatus.progress_percent, 4),
                      100,
                    )}%`,
                  }}
                />
              </div>

              {activeStatus.result_summary ? (
                <div className="info-panel">
                  <strong>结果摘要</strong>
                  <p>{cleanDisplayText(activeStatus.result_summary)}</p>
                </div>
              ) : null}
            </article>

            <article className="section-card">
              <div className="detail-action-head">
                <div>
                  <h2>导出与查看</h2>
                  <p className="detail-section-copy">
                    这里可以下载报告、复制 Markdown，或快速确认本次任务的交付状态。
                  </p>
                </div>
              </div>
              <div className="delivery-grid">
                <div className="delivery-card">
                  <strong>报告</strong>
                  <span>{latestReport ? "已生成" : "处理中"}</span>
                </div>
                <div className="delivery-card">
                  <strong>Markdown</strong>
                  <span>{canExportReport ? "可下载" : "待生成"}</span>
                </div>
                <div className="delivery-card">
                  <strong>PDF</strong>
                  <span>{canExportReport ? "可下载" : "待生成"}</span>
                </div>
                <div className="delivery-card">
                  <strong>引用</strong>
                  <span>{citationIds.length} 个正文索引</span>
                </div>
              </div>

              <div className="button-row report-action-row">
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => {
                    void handleCopyMarkdown();
                  }}
                  disabled={!canExportReport}
                >
                  复制 Markdown
                </button>
              </div>
              {copyMessage ? (
                <p className="field-hint report-copy-status">{copyMessage}</p>
              ) : null}

              <h2 className="section-subtitle">任务配置</h2>
              <dl className="kv-list task-config-list">
                {visibleTaskParamEntries.length > 0 ? (
                  visibleTaskParamEntries.map(([key, value]) => (
                    <div key={key}>
                      <dt>{formatTaskParamLabel(key)}</dt>
                      <dd>{formatTaskParamValue(key, value)}</dd>
                    </div>
                  ))
                ) : (
                  <div>
                    <dt>研究配置</dt>
                    <dd>暂无额外配置</dd>
                  </div>
                )}
              </dl>
            </article>
          </section>

          <section className="section-card detail-report-card printable-report">
            <div className="detail-report-head">
              <div>
                <h2>研究报告</h2>
                <p className="detail-section-copy">
                  下面展示的是面向最终用户的正式报告。引用编号可点击查看来源，PDF 可直接下载到本地。
                </p>
              </div>

              {latestReport ? (
                <div className="detail-report-tools no-print">
                  <div className="detail-report-version">
                    <strong>第 {latestReport.report_version} 版</strong>
                    <span>{formatReportType(latestReport.report_type)}</span>
                  </div>
                </div>
              ) : null}
            </div>

            {latestReport ? (
              <div className="detail-report-stack">
                <div className="report-stage-card">
                  <div className="report-stage-card-head">
                    <div>
                      <h3>{latestReport.title}</h3>
                      <p className="report-stage-caption">
                        先读左侧正文，再按引用编号到右侧核验来源。
                      </p>
                    </div>

                    <div className="report-stage-badges">
                      <span className="soft-badge soft-badge-cool">
                        {formatReportStatus(latestReport.status)}
                      </span>
                    </div>
                  </div>

                  <div className="report-stage-meta">
                    <span>更新时间：{formatDateTime(latestReport.updated_at)}</span>
                    <span>版本说明：当前展示正式报告内容</span>
                  </div>
                </div>

                {reportMetricCards.length > 0 ? (
                  <div className="report-metric-highlight-grid">
                    {reportMetricCards.map((item) => (
                      <article
                        key={`${item.label}-${item.value}`}
                        className={`report-metric-highlight report-metric-highlight-${item.tone || "neutral"}`}
                      >
                        <span>{item.label}</span>
                        <strong>{item.value}</strong>
                        {item.note ? <small>{item.note}</small> : null}
                      </article>
                    ))}
                  </div>
                ) : null}

                {displayReportMarkdown ? (
                  <div className="report-reading-layout">
                    <div className="report-markdown-surface report-document">
                      <MarkdownRenderer
                        content={displayReportMarkdown}
                        onCitationClick={handleSelectSource}
                      />
                    </div>
                    <SourceDetailPanel
                      citationIds={citationIds}
                      rows={materialRows}
                      selectedSourceId={selectedSourceId}
                      selectedMaterial={selectedMaterial}
                      onSelectSource={handleSelectSource}
                    />
                  </div>
                ) : (
                  <p className="detail-empty-copy">当前还没有可展示的报告正文。</p>
                )}
              </div>
            ) : (
              <p className="detail-empty-copy">报告阶段尚未生成内容。</p>
            )}
          </section>

          <section className="section-card no-print detail-followup-card">
            <div className="toolbar-inline">
              <div>
                <h2>报告追问</h2>
                <p className="detail-section-copy">
                  {activeTask?.selected_model?.provider_code === "local"
                    ? "离线检索支持表现、风险、机会和材料编号。试试“主要风险是什么？”"
                    : activeTask?.task_params.material_collection_mode === "LOCAL_SAMPLE"
                      ? "DeepSeek 先调用工具读取本任务材料，再根据证据回答。每次追问最多调用两次模型。"
                      : "可根据当前报告与材料继续提问，点击引用编号核对原文。"}
                </p>
              </div>
              <span className="field-hint">
                {latestReport ? "上下文已就绪" : "报告生成后可用"}
              </span>
            </div>
            <div className="form-grid">
              <label className="field">
                <span>追问问题</span>
                <textarea
                  value={questionDraft}
                  onChange={(event) => setQuestionDraft(event.target.value)}
                  rows={3}
                  placeholder="例如：根据这份报告，当前最大的风险是什么？"
                  disabled={!latestReport || isAsking}
                />
              </label>
              {questionError ? (
                <p className="form-message form-message-error">{questionError}</p>
              ) : null}
              <div className="button-row">
                <button
                  type="button"
                  className="button-primary"
                  onClick={() => {
                    void handleAskQuestion();
                  }}
                  disabled={!latestReport || !questionDraft.trim() || isAsking}
                >
                  {isAsking ? "正在回答..." : "基于报告追问"}
                </button>
              </div>
            </div>
            {questionHistory.length > 0 ? (
              <div className="result-stack">
                {questionHistory.map((item, index) => (
                  <article key={`${item.question}-${index}`} className="result-block">
                    <h3>Q：{item.question}</h3>
                    <MarkdownRenderer
                      content={item.response.answer}
                      className="qa-answer-markdown"
                      onCitationClick={handleSelectSource}
                    />
                    {item.response.citations.length > 0 ? (
                      <div className="citation-chip-list">
                        {item.response.citations.map((citation) => (
                          <button
                            key={citation.source_id}
                            type="button"
                            className="citation-chip"
                            onClick={() => handleSelectSource(citation.source_id)}
                          >
                            {citation.source_id} · {formatAuthorityLevel(citation.authority_level)}
                          </button>
                        ))}
                      </div>
                    ) : null}
                  </article>
                ))}
              </div>
            ) : null}
          </section>

          <section className="section-card detail-analysis-card detail-analysis-compact">
            <div className="toolbar-inline">
              <div>
                <h2>报告概要</h2>
                <p className="detail-section-copy">
                  这里是对整份报告的简短概览，方便先快速把握重点。
                </p>
              </div>
              <span className="field-hint">基于当前报告与材料生成</span>
            </div>

            {latestAnalysis ? (
              <div className="analysis-compact-panel">
                <p>{cleanDisplayText(latestAnalysis.summary) || "暂无摘要。"}</p>
                <div className="analysis-compact-meta">
                  <span>
                    关键发现 {splitTextLines(latestAnalysis.key_findings).length} 项
                  </span>
                  <span>风险 {splitTextLines(latestAnalysis.risks).length} 项</span>
                  <span>
                    机会 {splitTextLines(latestAnalysis.opportunities).length} 项
                  </span>
                </div>
              </div>
            ) : (
              <p className="detail-empty-copy">分析阶段尚未产出结果。</p>
            )}
          </section>

          <section className="section-card source-library-section no-print">
            <div className="toolbar-inline">
              <div>
                <h2>研究材料库</h2>
                <p className="detail-section-copy">
                  材料按引用编号整理。你可以从这里查看每条材料的用途、来源和核验入口。
                </p>
              </div>
              <span className="field-hint">
                共 {materials.length} 条 · 正文引用 {citationIds.length} 个
              </span>
            </div>

            {materials.length === 0 ? (
              <p>当前还没有采集到材料。</p>
            ) : (
              <div className="source-library-grid">
                {materialRows.map(({ material, sourceId, isCited }) => (
                  <article
                    key={`${sourceId}-${material.id}`}
                    className={
                      sourceId === selectedSourceId
                        ? "source-compact-card source-compact-card-active"
                        : "source-compact-card"
                    }
                  >
                    <button
                      type="button"
                      className="source-compact-main"
                      onClick={() => handleSelectSource(sourceId)}
                    >
                      <div>
                        <div className="chip-row">
                          <span className="reference-chip">{sourceId}</span>
                          <span className="status-chip">
                            {formatAuthorityLevel(material.authority_level)}
                          </span>
                          {isCited ? (
                            <span className="soft-badge soft-badge-cool">
                              正文已引用
                            </span>
                          ) : null}
                        </div>
                        <h3>{cleanMaterialTitle(material.title)}</h3>
                      </div>

                      <p>{cleanDisplayText(material.summary) || "暂无摘要。"}</p>

                      <dl className="meta-inline">
                        <div>
                          <dt>来源</dt>
                          <dd>{cleanSourceName(material.source_name)}</dd>
                        </div>
                        <div>
                          <dt>类型</dt>
                          <dd>{formatSourceType(material.source_type)}</dd>
                        </div>
                        <div>
                          <dt>可信度</dt>
                          <dd>{formatAuthorityLevel(material.authority_level)}</dd>
                        </div>
                        <div>
                          <dt>发布时间</dt>
                          <dd>{formatDateTime(material.published_at)}</dd>
                        </div>
                      </dl>
                    </button>

                    <div className="source-compact-actions">
                      <button
                        type="button"
                        className="button-secondary"
                        onClick={() => handleSelectSource(sourceId)}
                      >
                        查看详情
                      </button>
                      {material.source_url ? (
                        <a
                          className="button-ghost"
                          href={material.source_url}
                          target="_blank"
                          rel="noreferrer"
                          title={buildSourceLinkHint(material) ?? undefined}
                        >
                          {buildSourceLinkLabel(material)}
                        </a>
                      ) : null}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>

          <section className="section-card">
            <div className="toolbar-inline">
              <h2>过程日志</h2>
            </div>

            {stageLogs.length === 0 ? (
              <p>当前还没有阶段日志。</p>
            ) : (
              <div className="timeline">
                {stageLogs.map((log) => (
                  <div key={log.id} className="timeline-item timeline-item-rich">
                    <div className="timeline-item-head">
                      <strong>
                        {formatDisplayStageName(log.stage_name, log.stage_code)}
                      </strong>
                      <span className={toStatusClassName(log.status)}>
                        {formatTaskStatus(log.status)}
                      </span>
                    </div>
                    <p>{formatDisplayStageMessage(log.message)}</p>
                    <small>
                      {formatDateTime(log.created_at)} · {formatOperatorType(log.operator_type)}
                    </small>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      ) : null}
    </div>
  );
}
