import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { requestJson } from "../lib/api";
import {
  createResearchTask,
  formatDateTime,
  formatTaskStatus,
  listResearchTasks,
  parseResearchFile,
  type EvidenceDepth,
  type EvidenceSourceId,
  type ResearchTaskSummary,
} from "../lib/research";

type ModeTab = "live_us" | "live_cn" | "documents" | "showcase";
type StaticSourceId = "apple" | "microsoft" | "apple_vs_microsoft" | "saas_case";

type DatasetCatalog = {
  id: StaticSourceId;
  title: string;
  subtitle: string;
  source_note: string;
  badge: string;
  entity: string;
  periods: string;
  record_count: number;
  documents: Record<string, string>;
  metrics: { name: string; values: number[] }[];
  prompts: [string, string][];
};

type Catalog = {
  documents: Record<string, string>;
  metrics: { name: string; values: number[] }[];
  datasets?: DatasetCatalog[];
  online: boolean;
  model: string | null;
  capabilities?: {
    sec_live?: boolean;
    cn_market_live?: boolean;
    fred_macro?: boolean;
    authoritative_search?: boolean;
    bocha_configured?: boolean;
  };
};

type DocItem = {
  title: string;
  text: string;
  meta?: string;
  alerts?: number;
};

const US_PRESETS = [
  {
    title: "NVDA vs AMD",
    tag: "AI 芯片对标",
    a: "NVDA",
    b: "AMD",
    q: "基于 SEC 官方年报对比 NVIDIA 与 AMD 近两财年的总营收增速、毛利率、营业利润率及研发费用率变化，分析盈利质量差异与核心风险。",
  },
  {
    title: "NVDA 英伟达",
    tag: "单公司深研",
    a: "NVDA",
    b: "",
    q: "基于 SEC 10-K 官方财报分析 NVIDIA 近两财年的营收增长、毛利率与净利率变化、经营现金流表现，以及当前主要业务风险。",
  },
  {
    title: "GOOGL vs META",
    tag: "云与广告对比",
    a: "GOOGL",
    b: "META",
    q: "对比 Alphabet (GOOGL) 与 Meta 最近两财年的营收体量、研发投入强度、营业利润率变化及经营现金流能力。",
  },
  {
    title: "TSLA 特斯拉",
    tag: "盈利与现金流",
    a: "TSLA",
    b: "",
    q: "分析 Tesla 近两财年的营收、毛利率、营业利润率与研发支出变化，并结合权威报道说明业绩驱动与风险边界。",
  },
];

const CN_PRESETS = [
  {
    title: "贵州茅台 vs 五粮液",
    tag: "白酒盈利对标",
    a: "600519",
    b: "000858",
    q: "对比贵州茅台与五粮液近两年年报的营业总收入、归母净利润、毛利率与净利率变化，并结合最新估值（PE/PB）与近期公告分析差异。",
  },
  {
    title: "贵州茅台 (600519)",
    tag: "基本面与估值",
    a: "600519",
    b: "",
    q: "梳理贵州茅台近两年营收、净利润、毛利率及经营现金流变化，结合最新行情估值与近期法定公告总结核心亮点与风险。",
  },
  {
    title: "宁德时代 vs 比亚迪",
    tag: "新能源龙头",
    a: "300750",
    b: "002594",
    q: "对比宁德时代与比亚迪近两年年报的总营收、净利润、研发费用及经营现金流表现，结合近期市场动态分析竞争格局。",
  },
  {
    title: "招商银行 (600036)",
    tag: "银行基本面",
    a: "600036",
    b: "",
    q: "分析招商银行近两年营业总收入与归母净利润变化，结合最新市盈率、市净率、近30日行情波动与近期公告说明核心关注点。",
  },
];

const AUTO_TEMPLATES = new Set([
  ...US_PRESETS.map((p) => p.q),
  ...CN_PRESETS.map((p) => p.q),
  "对比 FY2025 Apple 与 Microsoft 的总营收、毛利率、营业利润率及研发费用率，分析两家公司盈利结构差异并说明口径边界。",
  "综合 4 份尽调材料，分析星云协作在高速增长背后的核心风险、管理层与客户反馈之间的矛盾，以及尚未披露的信息缺口。",
  "",
]);

const fmt = new Intl.NumberFormat("zh-CN");

function CheckPill({
  label,
  checked,
  locked = false,
  disabled = false,
  onToggle,
}: {
  label: string;
  checked: boolean;
  locked?: boolean;
  disabled?: boolean;
  onToggle?: () => void;
}) {
  return (
    <button
      type="button"
      disabled={locked || disabled}
      aria-pressed={checked}
      className={`lab-check-pill ${checked ? "is-checked" : ""} ${locked ? "is-locked" : ""}`}
      onClick={() => {
        if (!locked && !disabled && onToggle) onToggle();
      }}
    >
      <span className="lab-check-mark" aria-hidden="true">
        ✓
      </span>
      <span>{label}</span>
    </button>
  );
}

function DatasetPreview({ dataset }: { dataset: DatasetCatalog }) {
  const [index, setIndex] = useState(0);
  useEffect(() => {
    setIndex(0);
  }, [dataset.id]);

  const metrics = dataset.metrics ?? [];
  const metric = metrics[index] ?? metrics[0];
  const peak = metric ? Math.max(1, ...metric.values) : 1;
  const labels =
    dataset.id === "microsoft"
      ? ["FY2023", "FY2024", "FY2025"]
      : dataset.id === "saas_case"
        ? ["FY2024", "FY2025"]
        : ["FY2024", "FY2025", "FY2026"];

  return (
    <section className="lab-card lab-preview">
      <div className="lab-line">
        <span className="lab-kicker">精选语料 · {dataset.record_count} 条证据</span>
        <span className="lab-tag">{dataset.badge}</span>
      </div>
      <h2>{dataset.entity}</h2>
      <p>{dataset.source_note}</p>
      {metric && (
        <>
          <label>
            <select aria-label="预览指标" value={index} onChange={(e) => setIndex(Number(e.target.value))}>
              {metrics.map((m, i) => (
                <option key={m.name} value={i}>
                  {m.name}
                </option>
              ))}
            </select>
          </label>
          <div className="lab-chart" aria-label={metric.name}>
            {metric.values.map((v, i) => (
              <div key={i}>
                <strong>{fmt.format(v)}</strong>
                <div style={{ height: `${Math.max(8, (v / peak) * 96)}px` }} />
                <small>{labels[i] ?? `P${i + 1}`}</small>
              </div>
            ))}
          </div>
        </>
      )}
      {Object.keys(dataset.documents || {}).length > 0 && (
        <footer>
          <span>官方披露</span>
          {Object.entries(dataset.documents).map(([year, url]) => (
            <a key={year} target="_blank" rel="noreferrer" href={url}>
              FY{year} ↗
            </a>
          ))}
        </footer>
      )}
    </section>
  );
}

function LiveAuthorityPreview({
  tab,
  includeMacro,
  includeWeb,
}: {
  tab: "live_us" | "live_cn";
  includeMacro: boolean;
  includeWeb: boolean;
}) {
  const isUS = tab === "live_us";
  return (
    <section className="lab-card lab-preview">
      <div className="lab-line">
        <span className="lab-kicker">Authoritative Sources</span>
        <span className="lab-tag">{isUS ? "美股官方直连" : "A 股官方直连"}</span>
      </div>
      <h2>{isUS ? "限定权威美股信源" : "限定权威 A 股信源"}</h2>
      <p>
        {isUS
          ? "仅采纳美国证监会法定申报与可信财经信源，过滤论坛与自媒体噪声。"
          : "直连交易所公告、东方财富 F10 年报接口与主流官方财经媒体。"}
      </p>
      <ul className="lab-source-checklist">
        {isUS ? (
          <>
            <li>
              <strong>SEC EDGAR XBRL / 10-K</strong>
              <span>官方年报营收、利润、研发、现金流与原始备案链接</span>
            </li>
            {includeMacro && (
              <li>
                <strong>美联储 FRED 数据库</strong>
                <span>联邦基金利率与 10 年期美债收益率走势</span>
              </li>
            )}
            {includeWeb && (
              <li>
                <strong>权威白名单检索</strong>
                <span>限定 sec.gov、Reuters、CNBC、Bloomberg、公司 IR 官网</span>
              </li>
            )}
          </>
        ) : (
          <>
            <li>
              <strong>东方财富实时行情 & F10 年报</strong>
              <span>PE/PB 估值、近 30 日 K 线回撤及多年核心财务指标（亿元）</span>
            </li>
            <li>
              <strong>上交所 / 深交所 / 巨潮公告</strong>
              <span>上市公司法定公告清单与原文查阅入口</span>
            </li>
            {includeWeb && (
              <li>
                <strong>中文权威财经白名单</strong>
                <span>优先采纳巨潮、财新、证券时报、财联社、一财等信源</span>
              </li>
            )}
          </>
        )}
      </ul>
      <footer>
        <span>核验保障</span>
        <span>Decimal 精确计算 · 逐句数字审计</span>
      </footer>
    </section>
  );
}

export function ResearchDesk() {
  const { session } = useAuth();
  const token = session!.accessToken;
  const navigate = useNavigate();

  const [data, setData] = useState<Catalog>();
  const [recent, setRecent] = useState<ResearchTaskSummary[]>([]);
  const [loadingRecent, setLoadingRecent] = useState(true);
  const [tab, setTab] = useState<ModeTab>("live_us");

  // Live US & CN inputs
  const [usTickerA, setUsTickerA] = useState("NVDA");
  const [usTickerB, setUsTickerB] = useState("AMD");
  const [cnTickerA, setCnTickerA] = useState("600519");
  const [cnTickerB, setCnTickerB] = useState("000858");
  const [includeMacro, setIncludeMacro] = useState(true);
  const [includeWeb, setIncludeWeb] = useState(true);

  // Static showcase & upload inputs
  const [staticSource, setStaticSource] = useState<StaticSourceId>("apple_vs_microsoft");
  const [topic, setTopic] = useState("");
  const [text, setText] = useState("");
  const [files, setFiles] = useState<DocItem[]>([]);

  // Shared options
  const [online, setOnline] = useState(false);
  const [depth, setDepth] = useState<EvidenceDepth>("research");
  const [question, setQuestion] = useState(US_PRESETS[0].q);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  const [dragging, setDragging] = useState(false);

  const datasets = data?.datasets ?? [];
  const activeDataset = datasets.find((d) => d.id === staticSource) ?? datasets[0];

  const docs = text.trim()
    ? [...files.map((f) => ({ title: f.title, text: f.text })), { title: topic.trim() || "粘贴的正文", text: text.trim() }]
    : files.map((f) => ({ title: f.title, text: f.text }));
  const totalChars = docs.reduce((total, d) => total + d.text.length, 0);

  useEffect(() => {
    let active = true;
    requestJson<Catalog>("/research/evidence", { accessToken: token })
      .then((result) => {
        if (!active) return;
        setData(result);
        setOnline(result.online);
        if (result.capabilities?.fred_macro === false) {
          setIncludeMacro(false);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });

    setLoadingRecent(true);
    listResearchTasks(token, { limit: 5 })
      .then((r) => {
        if (active) setRecent(r.items ?? []);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoadingRecent(false);
      });

    return () => {
      active = false;
    };
  }, [token]);

  function isAutoQuestion(q: string): boolean {
    const trimmed = q.trim();
    if (!trimmed) return true;
    if (AUTO_TEMPLATES.has(trimmed)) return true;
    for (const ds of datasets) {
      for (const [, promptText] of ds.prompts ?? []) {
        if (promptText.trim() === trimmed) return true;
      }
    }
    return false;
  }

  function switchTab(nextTab: ModeTab) {
    setTab(nextTab);
    setError("");
    if (!isAutoQuestion(question)) return;
    if (nextTab === "live_us") setQuestion(US_PRESETS[0].q);
    else if (nextTab === "live_cn") setQuestion(CN_PRESETS[0].q);
    else if (nextTab === "showcase") {
      setQuestion(
        activeDataset?.prompts?.[0]?.[1] ||
          "对比 FY2025 Apple 与 Microsoft 的总营收、毛利率、营业利润率及研发费用率，分析两家公司盈利结构差异并说明口径边界。",
      );
    } else setQuestion("");
  }

  async function handleFiles(items: File[]) {
    if (reading || !items.length) return;
    setError("");
    setReading(true);
    try {
      if (items.length + docs.length > 6) {
        throw Error("每个任务最多导入 6 份资料（含粘贴文本）。");
      }
      const next: DocItem[] = [];
      for (const file of items) {
        if (!/\.(pdf|txt|md)$/i.test(file.name)) {
          throw Error(`不支持的文件格式「${file.name}」，请上传 PDF、Markdown 或 TXT 文件。`);
        }
        const parsed = await parseResearchFile(token, file);
        const metaParts = [];
        if (parsed.page_count != null) {
          metaParts.push(`${parsed.extracted_pages}/${parsed.page_count} 页`);
        }
        metaParts.push(`${fmt.format(parsed.char_count)} 字符`);
        if (parsed.truncated) metaParts.push("已截取前 24,000 字");
        next.push({
          title: parsed.title,
          text: parsed.text,
          meta: metaParts.join(" · "),
          alerts: parsed.security_alerts?.length || 0,
        });
      }
      setFiles((old) => [...old, ...next]);
    } catch (e) {
      setError((e as Error).message || "文件解析失败，请检查编码或文件内容。");
    } finally {
      setReading(false);
    }
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (busy || !data) return;
    if (!question.trim()) return setError("请填写您想调研的问题。");

    let evidenceSource: EvidenceSourceId = staticSource;
    let tickers: string[] = [];
    let objectName = "";
    let timeRange = "近年财报与最新动态";

    if (tab === "live_us") {
      evidenceSource = "live_us";
      tickers = [usTickerA.trim(), usTickerB.trim()].filter(Boolean);
      if (!tickers.length) return setError("请至少输入 1 家美股公司代码或中文名称（如 NVDA、英伟达）。");
      objectName = tickers.join(" vs ");
      timeRange = "SEC 近年 10-K 年报";
    } else if (tab === "live_cn") {
      evidenceSource = "live_cn";
      tickers = [cnTickerA.trim(), cnTickerB.trim()].filter(Boolean);
      if (!tickers.length) return setError("请至少输入 1 只 A 股代码或简称（如 600519、贵州茅台）。");
      objectName = tickers.join(" vs ");
      timeRange = "近年年报与近 30 日行情";
    } else if (tab === "documents") {
      evidenceSource = "documents";
      if (!docs.length || !topic.trim()) {
        return setError("请填写研究主题名称，并至少上传 1 份文档或粘贴正文资料。");
      }
      if (docs.length > 6 || totalChars > 60000) {
        return setError("单次研究最多 6 份资料，总字符数不超过 60,000。");
      }
      objectName = topic.trim();
      timeRange = "资料所列期间";
    } else {
      evidenceSource = staticSource;
      const objectNames: Record<StaticSourceId, string> = {
        apple: "Apple",
        microsoft: "Microsoft",
        apple_vs_microsoft: "Apple vs Microsoft",
        saas_case: "星云协作 SaaS",
      };
      const timeRanges: Record<StaticSourceId, string> = {
        apple: "FY2024–FY2026",
        microsoft: "FY2023–FY2025",
        apple_vs_microsoft: "FY2023–FY2026",
        saas_case: "FY2024–FY2025",
      };
      objectName = objectNames[staticSource];
      timeRange = timeRanges[staticSource];
    }

    setBusy(true);
    setError("");
    try {
      const task = await createResearchTask(token, {
        object_name: objectName,
        object_type: "COMPANY",
        task_title: `${objectName} · ${question.trim().slice(0, 56)}`,
        research_goal: question.trim(),
        time_range: timeRange,
        evidence: {
          source: evidenceSource,
          online,
          depth,
          documents: tab === "documents" ? docs : [],
          tickers,
          include_macro: tab === "live_us" ? includeMacro : false,
          include_web: tab === "live_us" || tab === "live_cn" ? includeWeb : false,
        },
      });
      navigate(`/tasks/${task.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="lab-desk">
      <header className="lab-intro">
        <div>
          <h1>商智深研投研工作台</h1>
          <div className="lab-subtitle">
            <span>直连 SEC、东方财富/巨潮与美联储 FRED 官方数据源，所有结论附带公式与原文出处。</span>
            <span className={`lab-inline-status ${data?.online ? "" : "is-offline"}`}>
              <i />
              {data
                ? data.online
                  ? `AI 深度研判已就绪${data.capabilities?.authoritative_search ? " · 权威检索可用" : ""}`
                  : "仅数据核算模式"
                : "连接服务中…"}
            </span>
          </div>
        </div>
      </header>

      <nav className="lab-mode-tabs" aria-label="选择调研数据源模式">
        {(
          [
            ["live_us", "美股财报 · SEC 实时", "10-K 官方年报"],
            ["live_cn", "A 股调研 · 行情与财报", "东财年报 / 公告"],
            ["documents", "上传财报 / 尽调文档", "PDF / MD / TXT"],
            ["showcase", "精选离线案例", "零网络快速体验"],
          ] as Array<[ModeTab, string, string]>
        ).map(([id, title, sub]) => (
          <button
            key={id}
            type="button"
            className={`lab-mode-tab ${tab === id ? "is-active" : ""}`}
            onClick={() => switchTab(id)}
          >
            <strong>{title}</strong>
            <small>{sub}</small>
          </button>
        ))}
      </nav>

      <div className="lab-cols">
        <form className="lab-card lab-builder" onSubmit={submit}>
          {tab === "live_us" && (
            <section className="lab-step-block">
              <div className="lab-line">
                <h2>1. 输入美股目标公司</h2>
                <small>支持股票代码（如 NVDA、TSLA）或常用中文名</small>
              </div>
              <div className="lab-ticker-group">
                <label>
                  <span>研究对象</span>
                  <div className="lab-input-wrap">
                    <input
                      value={usTickerA}
                      onChange={(e) => setUsTickerA(e.target.value)}
                      placeholder="如 NVDA、AAPL、英伟达"
                      maxLength={40}
                    />
                    {usTickerA && (
                      <button
                        type="button"
                        className="lab-clear-x"
                        aria-label="清空主标的"
                        onClick={() => setUsTickerA("")}
                      >
                        ✕
                      </button>
                    )}
                  </div>
                </label>
                <button
                  type="button"
                  className="lab-swap-btn"
                  title="互换研究对象与对比公司"
                  aria-label="互换美股标的"
                  onClick={() => {
                    setUsTickerA(usTickerB);
                    setUsTickerB(usTickerA);
                  }}
                >
                  ⇄
                </button>
                <label>
                  <span>对比公司（可选）</span>
                  <div className="lab-input-wrap">
                    <input
                      value={usTickerB}
                      onChange={(e) => setUsTickerB(e.target.value)}
                      placeholder="留空则分析单家，如 AMD"
                      maxLength={40}
                    />
                    {usTickerB && (
                      <button
                        type="button"
                        className="lab-clear-x"
                        aria-label="清空对比公司"
                        onClick={() => setUsTickerB("")}
                      >
                        ✕
                      </button>
                    )}
                  </div>
                </label>
              </div>
              <div className="lab-presets-grid">
                {US_PRESETS.map((p) => (
                  <button
                    type="button"
                    key={p.title}
                    className="lab-preset-btn"
                    aria-pressed={usTickerA === p.a && usTickerB === p.b}
                    onClick={() => {
                      setUsTickerA(p.a);
                      setUsTickerB(p.b);
                      setQuestion(p.q);
                      setError("");
                    }}
                  >
                    <span>{p.title}</span>
                    <small>{p.tag}</small>
                  </button>
                ))}
              </div>
              <div className="lab-source-toggles">
                <CheckPill label="SEC EDGAR 10-K 官方年报（必选）" checked locked />
                <CheckPill
                  label="权威财经白名单资讯"
                  checked={includeWeb}
                  disabled={!data?.capabilities?.authoritative_search}
                  onToggle={() => setIncludeWeb((v) => !v)}
                />
                <CheckPill
                  label="美联储 FRED 利率背景"
                  checked={includeMacro}
                  disabled={!data?.capabilities?.fred_macro}
                  onToggle={() => setIncludeMacro((v) => !v)}
                />
              </div>
            </section>
          )}

          {tab === "live_cn" && (
            <section className="lab-step-block">
              <div className="lab-line">
                <h2>1. 输入 A 股研究标的</h2>
                <small>支持 6 位证券代码（如 600519）或公司简称</small>
              </div>
              <div className="lab-ticker-group">
                <label>
                  <span>研究对象</span>
                  <div className="lab-input-wrap">
                    <input
                      value={cnTickerA}
                      onChange={(e) => setCnTickerA(e.target.value)}
                      placeholder="如 600519、贵州茅台"
                      maxLength={40}
                    />
                    {cnTickerA && (
                      <button
                        type="button"
                        className="lab-clear-x"
                        aria-label="清空主标的"
                        onClick={() => setCnTickerA("")}
                      >
                        ✕
                      </button>
                    )}
                  </div>
                </label>
                <button
                  type="button"
                  className="lab-swap-btn"
                  title="互换研究对象与对比公司"
                  aria-label="互换 A 股标的"
                  onClick={() => {
                    setCnTickerA(cnTickerB);
                    setCnTickerB(cnTickerA);
                  }}
                >
                  ⇄
                </button>
                <label>
                  <span>对比公司（可选）</span>
                  <div className="lab-input-wrap">
                    <input
                      value={cnTickerB}
                      onChange={(e) => setCnTickerB(e.target.value)}
                      placeholder="留空则单股深研，如 000858"
                      maxLength={40}
                    />
                    {cnTickerB && (
                      <button
                        type="button"
                        className="lab-clear-x"
                        aria-label="清空对比公司"
                        onClick={() => setCnTickerB("")}
                      >
                        ✕
                      </button>
                    )}
                  </div>
                </label>
              </div>
              <div className="lab-presets-grid">
                {CN_PRESETS.map((p) => (
                  <button
                    type="button"
                    key={p.title}
                    className="lab-preset-btn"
                    aria-pressed={cnTickerA === p.a && cnTickerB === p.b}
                    onClick={() => {
                      setCnTickerA(p.a);
                      setCnTickerB(p.b);
                      setQuestion(p.q);
                      setError("");
                    }}
                  >
                    <span>{p.title}</span>
                    <small>{p.tag}</small>
                  </button>
                ))}
              </div>
              <div className="lab-source-toggles">
                <CheckPill label="实时行情 + 东方财富 F10 年报（必选）" checked locked />
                <CheckPill
                  label="公司公告 + 中文权威财经报道"
                  checked={includeWeb}
                  onToggle={() => setIncludeWeb((v) => !v)}
                />
              </div>
            </section>
          )}

          {tab === "documents" && (
            <section className="lab-step-block">
              <div className="lab-line">
                <h2>1. 上传研究资料</h2>
                <small>支持文字层 PDF、Markdown 与 UTF-8 TXT，自动标注页码</small>
              </div>
              <div className="lab-import">
                <input
                  aria-label="研究主题"
                  placeholder="填写本次调研主题名称（例如：XX公司 2025 年报尽调）"
                  maxLength={100}
                  value={topic}
                  onChange={(e) => setTopic(e.target.value)}
                />

                <div
                  className={`lab-dropzone ${dragging ? "is-dragging" : ""}`}
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragging(true);
                  }}
                  onDragLeave={() => setDragging(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragging(false);
                    void handleFiles(Array.from(e.dataTransfer.files ?? []));
                  }}
                >
                  <p>将财报 PDF、研报 Markdown 或 TXT 纪要拖拽到此处，或点击选择文件</p>
                  <div className="lab-line" style={{ justifyContent: "center", gap: 14 }}>
                    <label className="lab-file">
                      ＋ 选择文件 (PDF / MD / TXT)
                      <input
                        type="file"
                        multiple
                        accept=".pdf,.txt,.md"
                        disabled={reading}
                        onChange={(e) => {
                          void handleFiles(Array.from(e.target.files ?? []));
                          e.target.value = "";
                        }}
                      />
                    </label>
                    <small>
                      {reading ? "正在解析文本与页码…" : `${docs.length} / 6 份 · ${fmt.format(totalChars)} / 60,000 字符`}
                    </small>
                  </div>
                </div>

                {files.length > 0 && (
                  <ul className="lab-file-list">
                    {files.map((file, i) => (
                      <li key={i} className="lab-file-chip">
                        <div>
                          <strong>{file.title}</strong>
                          <small>{file.meta}</small>
                          {file.alerts ? (
                            <span className="lab-alert-pill">检测到 {file.alerts} 处异常指令文本（分析时将自动隔离）</span>
                          ) : null}
                        </div>
                        <button
                          className="lab-link"
                          type="button"
                          onClick={() => setFiles(files.filter((_, n) => i !== n))}
                        >
                          移除
                        </button>
                      </li>
                    ))}
                  </ul>
                )}

                <textarea
                  aria-label="补充粘贴资料"
                  rows={4}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  maxLength={24000}
                  placeholder="也可直接在此粘贴财报摘要、会议纪要或访谈记录片段。"
                />
              </div>
            </section>
          )}

          {tab === "showcase" && (
            <section className="lab-step-block">
              <div className="lab-line">
                <h2>1. 选择精选离线案例</h2>
                <small>无需外部网络即可体验跨公司对标、矛盾识别与数字校验</small>
              </div>
              <div className="lab-picker">
                {datasets.map((ds) => (
                  <button
                    key={ds.id}
                    type="button"
                    disabled={!data}
                    aria-pressed={staticSource === ds.id}
                    onClick={() => {
                      setStaticSource(ds.id);
                      setError("");
                      if (ds.prompts?.[0]) {
                        setQuestion(ds.prompts[0][1]);
                      }
                    }}
                  >
                    <div className="lab-picker-head">
                      <b>{ds.title}</b>
                      <span className="lab-mini-tag">{ds.badge}</span>
                    </div>
                    <small>{ds.subtitle}</small>
                  </button>
                ))}
              </div>
              {activeDataset?.prompts && (
                <div className="lab-prompts">
                  {activeDataset.prompts.map(([label, q]) => (
                    <button
                      type="button"
                      key={label}
                      onClick={() => setQuestion(q)}
                      aria-pressed={question === q}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
            </section>
          )}

          <section className="lab-step-block lab-step-divider">
            <h2>
              <label htmlFor="goal">2. 您希望重点调研什么问题？</label>
            </h2>
            <textarea
              id="goal"
              rows={3}
              value={question}
              maxLength={1000}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="输入具体的商业或财务分析问题，例如：对比两家公司的营收增速、毛利率变化与经营现金流差异，并提示核心风险。"
            />
          </section>

          <section className="lab-seg-row">
            <div className="lab-seg-group">
              <span className="lab-seg-label">分析方式</span>
              <div className="lab-segmented" role="group" aria-label="选择分析方式">
                {data?.online && (
                  <button type="button" aria-pressed={online} onClick={() => setOnline(true)}>
                    AI 深度研判
                  </button>
                )}
                <button type="button" aria-pressed={!online} onClick={() => setOnline(false)}>
                  仅数据速览（0 费用）
                </button>
              </div>
            </div>

            <div className="lab-seg-group">
              <span className="lab-seg-label">调研深度</span>
              <div className="lab-segmented" role="group" aria-label="选择调研深度">
                {(
                  [
                    ["research", "深度研报"],
                    ["deep", "标准分析"],
                    ["quick", "快速核对"],
                  ] as Array<[EvidenceDepth, string]>
                ).map(([val, label]) => (
                  <button
                    key={val}
                    type="button"
                    aria-pressed={depth === val}
                    onClick={() => setDepth(val)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </section>

          {error && (
            <p className="lab-error" role="alert">
              {error}
            </p>
          )}

          <div className="lab-start">
            <small>
              {online
                ? `将在限定权威信源内自主规划并交叉核对（${depth === "research" ? "含比率核算与结论复核" : depth === "deep" ? "多轮对比取证" : "精简快速核查"}），每项数字均附原始出处。`
                : "仅基于权威原始数据执行高精度财务核算与关键原文摘录，不调用大模型。"}
            </small>
            <button className="lab-submit" disabled={!data || busy || reading}>
              {busy ? "创建调研中…" : "开始调研"} <span>→</span>
            </button>
          </div>
        </form>

        <aside className="lab-aside">
          {tab === "live_us" || tab === "live_cn" ? (
            <LiveAuthorityPreview tab={tab} includeMacro={includeMacro} includeWeb={includeWeb} />
          ) : tab === "documents" ? (
            <section className="lab-card lab-hints">
              <div className="lab-kicker">Documents Audit</div>
              <h2>自带财报 / 尽调文档说明</h2>
              <p>支持带文字层的 PDF、Markdown 与 UTF-8 TXT 文件。系统会自动提取 PDF 页码、Markdown 章节与精确字符区间，便于报告正文点击溯源。</p>
              <p>所有导入内容均经过指令注入风险扫描与数据隔离处理，绝不把文档里的诱导性指令当作系统命令执行。</p>
              <p>单份文件上限 24,000 字符，单次总计不超过 60,000 字符。</p>
            </section>
          ) : (
            activeDataset && <DatasetPreview dataset={activeDataset} />
          )}

          <section className="lab-card lab-recent">
            <div className="lab-line">
              <h2>最近调研报告</h2>
              <Link to="/tasks">全部报告 →</Link>
            </div>
            {loadingRecent ? (
              <p>正在同步近期调研记录…</p>
            ) : !recent.length ? (
              <p>尚无历史调研记录，在左侧选择公司或案例即可生成您的首份可核验研报。</p>
            ) : (
              recent.map((task) => (
                <Link className="lab-recent-row" to={`/tasks/${task.id}`} key={task.id}>
                  <strong>{task.task_title}</strong>
                  <small>
                    {formatDateTime(task.created_at)} · {formatTaskStatus(task.status)}
                  </small>
                </Link>
              ))
            )}
          </section>
        </aside>
      </div>
    </div>
  );
}
