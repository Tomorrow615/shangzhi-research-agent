import { useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  shortSourceLabel,
  type AgentRunData,
  type ClaimItem,
  type MetricCalculation,
} from "../lib/agentTypes";
import {
  askResearchReportQuestion,
  formatTaskStatus,
  type EvidenceSourceId,
  type ResearchQuestionResponse,
  type ResearchTaskDetail,
  type ResearchTaskStatusResponse,
} from "../lib/research";
import { AgentTimeline } from "./AgentTimeline";
import { EvidenceDrawer } from "./EvidenceDrawer";
import { ResearchCharts } from "./ResearchCharts";

type Follow = { question: string; response: ResearchQuestionResponse & { run: AgentRunData } };
type PlanConfig = {
  source: EvidenceSourceId;
  depth: string;
  online: boolean;
  chunk_meta?: Record<
    string,
    { doc_title?: string; section?: string; page_number?: number | null; char_start?: number; char_end?: number }
  >;
};

const fmt = (n: number) => n.toLocaleString("zh-CN");

const MODE_LABELS: Record<string, string> = {
  local: "本地数据核验",
  deepseek: "AI 深度研判",
  abstain: "信息不足已拒答",
};

const SOURCE_NAMES: Record<EvidenceSourceId, string> = {
  live_us: "SEC 官方财报与权威信源",
  live_cn: "A 股行情、年报与法定公告",
  apple: "Apple 公开财报",
  microsoft: "Microsoft 10-K",
  apple_vs_microsoft: "Apple vs Microsoft 对照",
  saas_case: "星云协作尽调包",
  documents: "自带资料",
};

const ERROR_MESSAGES: Record<string, string> = {
  no_match: "未找到匹配材料。请使用原文关键词，或确认所问实体/年份/指标在当前语料覆盖范围内。",
  model_error: "模型请求未完成。请检查网络和余额，或改用本地数据核验。",
  insufficient: "现有资料不足以回答这个问题，请补充资料或调整提问范围。",
  verification_failed: "生成的结论未通过引用与数字一致性核验，系统已自动拦截并隐藏未经核验的内容。",
  invalid_response: "模型返回格式不符合约定，本次没有展示结论。",
  tool_denied: "检测到未授权的工具调用请求，已安全拦截。",
  repeated_call: "已阻止重复执行相同工具。",
  no_evidence: "模型没有读取任何证据，未采纳其回答。",
  malformed_call: "模型返回的工具请求格式异常。",
  invalid_arguments: "工具参数校验失败。",
  tool_limit: "已达到工具调用轮数上限。",
  unavailable_source: "模型请求了候选集以外的材料编号。",
};

/** Format 5+ digit ungrouped financial numbers with thousand separators for editorial readability. */
function formatProseNumbers(text: string): string {
  return text.replace(/(?<![\d.,-])(\d{5,})(?:\.(\d+))?(?![\d])/g, (full, intPart, fracPart) => {
    const formatted = Number(intPart).toLocaleString("en-US");
    return fracPart !== undefined ? `${formatted}.${fracPart}` : formatted;
  });
}

function conciseHeadline(objectName: string): string {
  // Trim boilerplate legal suffixes so SEC titles read cleanly as report headers
  return objectName
    .replace(/\s+(?:CORP|INC|CO|LTD|HOLDINGS|GROUP|NV|PLC)\.?(?=\s*\()/gi, "")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function ClaimList({
  claims,
  onOpen,
}: {
  claims: ClaimItem[];
  onOpen: (id: string) => void;
}) {
  return (
    <div className="lab-claims">
      {claims.map((c, i) => (
        <p key={i}>
          {formatProseNumbers(c.text)}{" "}
          {c.source_ids.map((id) => (
            <button
              type="button"
              key={id}
              className="lab-cite"
              aria-label={`查看引用 ${id}`}
              onClick={() => onOpen(id)}
            >
              {shortSourceLabel(id)}
            </button>
          ))}
        </p>
      ))}
    </div>
  );
}

function CalculationTables({
  calculations,
  growthMeta,
  onOpen,
}: {
  calculations: Record<string, MetricCalculation>;
  growthMeta?: Array<{ source_id: string; entity: string }>;
  onOpen: (id: string) => void;
}) {
  const entries = Object.entries(calculations);
  const standard = entries.filter(([, m]) => m.kind == null);
  const ratios = entries.filter(([, m]) => m.kind === "ratio");
  const cross = entries.filter(([, m]) => m.kind === "cross_compare");
  const entityBySource = new Map((growthMeta ?? []).map((g) => [g.source_id, g.entity]));

  if (!entries.length) return null;

  return (
    <div className="lab-tables-stack">
      {ratios.length > 0 && (
        <div className="lab-table-box">
          <div className="lab-line">
            <h3>衍生比率核算明细</h3>
            <small>精确计算 · 点击行核对分子原文</small>
          </div>
          <div className="lab-table-scroll">
            <table>
              <thead>
                <tr>
                  <th>实体与比率</th>
                  <th>财年</th>
                  <th>上年</th>
                  <th>当年</th>
                  <th>同比变动</th>
                </tr>
              </thead>
              <tbody>
                {ratios.map(([key, r]) => {
                  const up = !(r.pp_delta ?? "").startsWith("-");
                  return (
                    <tr key={key} onClick={() => r.numerator_id && onOpen(r.numerator_id)}>
                      <td>
                        <button type="button" className="lab-row-trigger">
                          {r.entity && r.name.startsWith(r.entity) ? r.name : `${r.entity} · ${r.name}`}
                        </button>
                        <small>
                          {r.numerator_name} ÷ {r.denominator_name} · 核对 ›
                        </small>
                      </td>
                      <td>FY{r.year}</td>
                      <td>{r.previous_pct}%</td>
                      <td>{r.current_pct}%</td>
                      <td className={up ? "lab-up" : "lab-down"}>
                        {up ? "+" : ""}
                        {r.pp_delta} pp
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {cross.length > 0 && (
        <div className="lab-table-box">
          <div className="lab-line">
            <h3>跨公司 / 双维对比明细</h3>
            <small>{cross[0][1].unit || "百万美元"} · 点击行核对来源</small>
          </div>
          <div className="lab-table-scroll">
            <table>
              <thead>
                <tr>
                  <th>对比维度</th>
                  <th>{cross[0][1].entity_a || "对象 A"}</th>
                  <th>{cross[0][1].entity_b || "对象 B"}</th>
                  <th>当期差值</th>
                  <th>体量倍数</th>
                </tr>
              </thead>
              <tbody>
                {cross.map(([key, c]) => (
                  <tr key={key} onClick={() => c.source_id_a && onOpen(c.source_id_a)}>
                    <td>
                      <button type="button" className="lab-row-trigger">
                        {c.name}
                      </button>
                      {c.caveat && <small>{c.caveat}</small>}
                    </td>
                    <td>{c.metric_a ? fmt(c.metric_a.current) : "—"}</td>
                    <td>{c.metric_b ? fmt(c.metric_b.current) : "—"}</td>
                    <td>{c.current_diff != null ? `${c.current_diff > 0 ? "+" : ""}${fmt(c.current_diff)}` : "—"}</td>
                    <td>{c.multiple != null ? `${c.multiple}×` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {standard.length > 0 && (
        <div className="lab-table-box">
          <div className="lab-line">
            <h3>原始财务指标同比明细</h3>
            <small>{standard[0][1].unit || "百万美元"} · 点击任意行核对公式与官方出处</small>
          </div>
          <div className="lab-table-scroll">
            <table>
              <thead>
                <tr>
                  <th>指标</th>
                  <th>上年</th>
                  <th>当年</th>
                  <th>增量</th>
                  <th>同比</th>
                </tr>
              </thead>
              <tbody>
                {standard.map(([key, m]) => {
                  const entity = m.entity || entityBySource.get(key);
                  const displayName = entity && entity !== "Apple" ? `${entity} · ${m.name}` : m.name;
                  return (
                    <tr key={key} onClick={() => onOpen(key)}>
                      <td>
                        <button type="button" className="lab-row-trigger">
                          {displayName}
                        </button>
                        <small>
                          FY{m.year}
                          {m.unit ? ` · ${m.unit}` : ""} · 核对 ›
                        </small>
                      </td>
                      <td>{m.previous != null ? fmt(m.previous) : "—"}</td>
                      <td>{m.current != null ? fmt(m.current) : "—"}</td>
                      <td>{m.delta != null ? `${m.delta > 0 ? "+" : ""}${fmt(m.delta)}` : "—"}</td>
                      <td className={(m.delta ?? 0) < 0 ? "lab-down" : "lab-up"}>
                        {m.growth_pct == null ? "—" : `${m.growth_pct}%`}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

function Findings({
  run,
  open,
  coverageBar,
  isFollowUp = false,
}: {
  run: AgentRunData;
  open: (id: string) => void;
  coverageBar?: React.ReactNode;
  isFollowUp?: boolean;
}) {
  const sections = run.sections ?? [];
  const risks = run.risks ?? [];
  const gaps = run.information_gaps ?? [];

  return (
    <>
      <div className="lab-line">
        <div className="lab-line" style={{ gap: 10 }}>
          <h2>{isFollowUp ? "追问结论" : run.mode === "local" ? "相关证据与核算报告" : "深度研究报告"}</h2>
          <span className="lab-tag">{MODE_LABELS[run.mode] || run.mode}</span>
          {run.repaired_count ? (
            <span className="lab-tag lab-tag-accent">复核修正 {run.repaired_count} 条</span>
          ) : null}
        </div>
      </div>

      {!isFollowUp && coverageBar}

      {run.reason && (
        <p className="lab-warning">
          {ERROR_MESSAGES[run.reason] || "工具调用未按预期完成，本次未展示未经核验的结论。"}
        </p>
      )}

      {!isFollowUp && run.executive_summary && run.claims.length > 0 && (
        <div className="lab-summary-box">
          <span className="lab-kicker">核心摘要</span>
          <p>{formatProseNumbers(run.executive_summary)}</p>
        </div>
      )}

      {!isFollowUp && run.charts && <ResearchCharts charts={run.charts} onSelectSource={open} />}

      {sections.length > 0 ? (
        <div className="lab-sections-stack">
          {sections.map((sec, idx) => (
            <section key={idx} className="lab-report-section">
              <h3>{sec.title}</h3>
              <ClaimList claims={sec.claims} onOpen={open} />
            </section>
          ))}
        </div>
      ) : (
        run.claims.length > 0 && <ClaimList claims={run.claims} onOpen={open} />
      )}

      <CalculationTables
        calculations={run.calculations}
        growthMeta={run.charts?.growth_comparison}
        onOpen={open}
      />

      {risks.length > 0 && (
        <section className="lab-report-section lab-risk-box">
          <h3>风险提示与交叉核验</h3>
          <ClaimList claims={risks} onOpen={open} />
        </section>
      )}

      {gaps.length > 0 && (
        <section className="lab-gap-box">
          <h3>信息缺口与研究边界</h3>
          <ul>
            {gaps.map((g, idx) => (
              <li key={idx}>{g}</li>
            ))}
          </ul>
        </section>
      )}

      {run.claims.length > 0 && (
        <small className="lab-footnote">
          每条数字结论均经已读证据与精确公式白名单逐条核验。点击上标编号可随时打开右侧抽屉核对原文与官方链接。
        </small>
      )}
    </>
  );
}

function download(name: string, body: string) {
  const url = URL.createObjectURL(new Blob([body], { type: "text/plain;charset=utf-8" }));
  const el = document.createElement("a");
  el.href = url;
  el.download = name;
  el.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ResearchReport({
  task,
  status,
  refresh,
  error,
}: {
  task: ResearchTaskDetail;
  status: ResearchTaskStatusResponse;
  refresh: () => void;
  error: string;
}) {
  const { session } = useAuth();
  const plan = task.task_params.agent as PlanConfig;
  const run = status.latest_analysis_result?.structured_payload?.run as AgentRunData | undefined;
  const liveRun = status.live_run as Partial<AgentRunData> | null | undefined;

  const [source, setSource] = useState<string>();
  const [library, setLibrary] = useState(true);
  const [filter, setFilter] = useState("");
  const [draft, setDraft] = useState("");
  const [asking, setAsking] = useState(false);
  const [qaError, setQAError] = useState("");
  const [newest, setNewest] = useState<Follow[]>([]);
  const [focus, setFocus] = useState<AgentRunData>();
  const monitor = useRef<HTMLElement>(null);

  const evidence = status.materials.find((m) => m.topic_tag === source);
  const saved = status.stage_logs
    .map((log) => log.detail_data)
    .filter((d) => d.question && d.response) as Follow[];
  const history = [...newest, ...saved.slice().reverse()];
  const current = focus ?? run;
  const ready = !!status.latest_report && !!run;

  const followExamples: Record<EvidenceSourceId, string[]> = {
    live_us: [
      "对比最近两年的毛利率、营业利润率与研发费用率变化",
      "分析经营活动现金流与净利润的匹配度及核心风险",
      "上述财报覆盖之外还有哪些未披露信息边界？",
    ],
    live_cn: [
      "近两年营业总收入、归母净利润和经营现金流表现如何？",
      "结合最新估值（PE/PB）与近30日最大回撤评估当前关注风险",
      "近期公司公告与权威财经资讯揭示了哪些新动向？",
    ],
    apple: [
      "FY2026 研发费用和总营收谁增长更快？",
      "FY2026 苹果净利率是多少？",
      "FY2026 员工人数是多少？",
    ],
    microsoft: [
      "FY2025 智能云业务收入增速是多少？",
      "FY2025 微软毛利率变化了多少？",
      "FY2025 微软员工人数是多少？",
    ],
    apple_vs_microsoft: [
      "FY2025 微软智能云和苹果服务收入谁增速更快？",
      "FY2025 两家公司的营业利润率差值是多少？",
      "FY2025 Apple 和 Microsoft 的员工人数是多少？",
    ],
    saas_case: [
      "为什么 FY2025 毛利率会下降？",
      "公司未披露哪些核心指标？",
    ],
    documents: [],
  };

  async function ask(e: React.FormEvent) {
    e.preventDefault();
    if (!draft.trim() || asking || !session) return;
    const question = draft.trim();
    setAsking(true);
    setQAError("");
    try {
      const response = (await askResearchReportQuestion(session.accessToken, task.id, {
        question,
      })) as Follow["response"];
      setNewest((old) => [{ question, response }, ...old]);
      setDraft("");
      setFocus(response.run);
      setLibrary(false);
    } catch (e) {
      setQAError((e as Error).message);
    } finally {
      setAsking(false);
    }
  }

  function showTrace(r: AgentRunData) {
    setFocus(r);
    setLibrary(false);
    monitor.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  function select(id: string, r: AgentRunData) {
    setFocus(r);
    setSource(id);
  }

  const activeCalcs = current?.calculations ?? {};
  const ratioCalcsForSource = source
    ? Object.values(activeCalcs).filter(
        (c) => c.kind === "ratio" && (c.numerator_id === source || c.denominator_id === source),
      )
    : [];
  const isFlagged = Boolean(source && current?.security?.flagged_ids?.includes(source));

  const sourceGroups = Object.entries(
    status.materials.reduce<Record<string, { count: number; high: boolean }>>((acc, m) => {
      const k = m.source_name || "公开材料";
      const prev = acc[k] ?? { count: 0, high: false };
      acc[k] = { count: prev.count + 1, high: prev.high || m.authority_level === "HIGH" };
      return acc;
    }, {}),
  );

  const coverageBar =
    sourceGroups.length > 0 ? (
      <div className="lab-coverage-bar no-print">
        <span className="lab-kicker" style={{ marginRight: 4 }}>
          权威信源 ({status.materials.length})
        </span>
        {sourceGroups.map(([sname, info]) => (
          <button
            type="button"
            key={sname}
            className={`lab-cov-pill ${info.high ? "is-high" : ""}`}
            onClick={() => {
              setLibrary(true);
              setFilter(sname);
              monitor.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
            }}
          >
            {sname} ({info.count})
          </button>
        ))}
      </div>
    ) : null;

  return (
    <div className="lab-desk">
      <header className="lab-intro lab-report-intro no-print">
        <div>
          <div className="lab-report-crumbs">
            <Link className="lab-back" to="/workspace">
              ← 返回工作台
            </Link>
            <span>·</span>
            <span>{SOURCE_NAMES[plan.source] || plan.source}</span>
            <span>·</span>
            <span>{plan.depth === "research" ? "深度研报" : plan.depth === "deep" ? "标准分析" : "快速核对"}</span>
          </div>
          <h1>{conciseHeadline(task.object_name)}</h1>
          {task.research_goal && (
            <div className="lab-report-prompt-quote">
              <strong>调研问题：</strong>
              {task.research_goal}
            </div>
          )}
        </div>
        {ready && (
          <div className="lab-actions">
            <button
              type="button"
              className="lab-secondary"
              onClick={() =>
                download(
                  `${task.task_no}.json`,
                  JSON.stringify({ question: task.research_goal, run, history }, null, 2),
                )
              }
            >
              轨迹 JSON
            </button>
            <button type="button" className="lab-secondary" onClick={() => window.print()}>
              打印 / PDF
            </button>
            <button
              type="button"
              className="lab-submit"
              onClick={() => download(`${task.task_no}.md`, status.latest_report!.markdown_content!)}
            >
              导出报告 ↓
            </button>
          </div>
        )}
      </header>

      {error && <p className="lab-error">{error}</p>}

      {!ready ? (
        <div className="lab-cols">
          <section className="lab-card lab-progress" aria-live="polite">
            <div className="lab-line">
              <h2>{formatTaskStatus(status.status)}</h2>
              <span className="lab-tag">{status.progress_percent}%</span>
            </div>
            <progress value={status.progress_percent} max={100} />
            <div className="lab-stage-feed">
              {status.stage_logs.map((s) => (
                <p key={s.id}>{s.message}</p>
              ))}
            </div>
            {status.error_message && <p className="lab-error">{status.error_message}</p>}
            <button type="button" className="lab-link" onClick={refresh}>
              立即刷新状态
            </button>
          </section>

          <aside className="lab-card lab-monitor">
            {liveRun ? (
              <AgentTimeline run={liveRun} onSelectSource={setSource} live />
            ) : (
              <div className="lab-empty-trace">
                <h3>等待研究计划生成</h3>
                <p>后台正在采集权威数据源并执行安全扫描，此处将实时更新研究步骤与证据读取轨迹。</p>
              </div>
            )}
          </aside>
        </div>
      ) : (
        <div className="lab-cols">
          <div className="lab-aside">
            <section className="lab-card lab-report-sheet">
              <Findings run={run} coverageBar={coverageBar} open={(id) => select(id, run)} />
              <div className="lab-line no-print" style={{ paddingTop: 12, borderTop: "1px solid var(--lab-rule)" }}>
                <button type="button" className="lab-link" onClick={() => showTrace(run)}>
                  查看主报告 Agent 轨迹 →
                </button>
                <small>任务编号：{task.task_no}</small>
              </div>
            </section>

            <section className="lab-card lab-qa no-print">
              <div className="lab-line">
                <h2>基于当前报告继续追问</h2>
                <small>支持多轮上下文指代，未在证据覆盖内的问题将自动拒答</small>
              </div>
              <form onSubmit={ask}>
                <textarea
                  aria-label="追问问题"
                  rows={2}
                  value={draft}
                  disabled={asking}
                  maxLength={2000}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder="继续追问具体指标、比率变化或验证信息缺口边界…"
                />
                {followExamples[plan.source]?.length > 0 && (
                  <div className="lab-prompts">
                    {followExamples[plan.source].map((q) => (
                      <button type="button" key={q} disabled={asking} onClick={() => setDraft(q)}>
                        {q}
                      </button>
                    ))}
                  </div>
                )}
                <div className="lab-line">
                  <small>{plan.online ? `AI 核验追问 · 最多 ${run.budget} 轮` : "本地数据核验 · 0 费用"}</small>
                  <button className="lab-submit" disabled={asking || !draft.trim()}>
                    {asking ? "核对取证中…" : "发送追问 ↑"}
                  </button>
                </div>
                {qaError && (
                  <p role="alert" className="lab-error">
                    {qaError}
                  </p>
                )}
              </form>

              <div aria-live="polite">
                {history.map(({ question, response }, i) => (
                  <article key={i}>
                    <h3>Q：{question}</h3>
                    <Findings run={response.run} open={(id) => select(id, response.run)} isFollowUp />
                    <button
                      type="button"
                      className="lab-link"
                      style={{ marginTop: 10 }}
                      onClick={() => showTrace(response.run)}
                    >
                      查看本次追问轨迹 →
                    </button>
                  </article>
                ))}
              </div>
            </section>
          </div>

          <aside ref={monitor} className="lab-card lab-monitor no-print">
            <div className="lab-monitor-tabs" role="tablist" aria-label="右侧核验面板切换">
              <button type="button" aria-pressed={library} onClick={() => setLibrary(true)}>
                原文证据库 ({status.materials.length})
              </button>
              <button type="button" aria-pressed={!library} onClick={() => setLibrary(false)}>
                调研与核验轨迹
              </button>
            </div>

            {library ? (
              <div className="lab-library">
                <div className="lab-line" style={{ gap: 8, marginBottom: 10 }}>
                  <input
                    aria-label="筛选证据"
                    placeholder="按编号、标题、实体或正文筛选"
                    value={filter}
                    onChange={(e) => setFilter(e.target.value)}
                  />
                  {filter && (
                    <button
                      type="button"
                      className="lab-link"
                      style={{ flex: "none", width: "auto" }}
                      onClick={() => setFilter("")}
                    >
                      清空
                    </button>
                  )}
                </div>
                {status.materials
                  .filter((m) =>
                    `${m.title}${m.content_text}${m.topic_tag}${m.source_name}`
                      .toLowerCase()
                      .includes(filter.toLowerCase()),
                  )
                  .map((m) => (
                    <button
                      type="button"
                      key={m.id}
                      className={`lab-library-item ${m.topic_tag === source ? "is-selected" : ""}`}
                      onClick={() => setSource(m.topic_tag!)}
                    >
                      <span className="lab-library-meta">
                        <span>{shortSourceLabel(m.topic_tag!)}</span>
                        <span>{m.source_name}</span>
                      </span>
                      <strong>{m.title}</strong>
                      <small>{m.summary}</small>
                    </button>
                  ))}
              </div>
            ) : (
              current && (
                <>
                  <div className="lab-trace-context">
                    <small>
                      当前查看：
                      {current === run
                        ? " 主研究报告"
                        : ` 追问「${history.find((h) => h.response.run === current)?.question || ""}」`}
                    </small>
                  </div>
                  <AgentTimeline run={current} onSelectSource={setSource} />
                </>
              )
            )}
          </aside>
        </div>
      )}

      <EvidenceDrawer
        material={evidence ?? null}
        calculation={source ? activeCalcs[source] : undefined}
        ratioCalculations={ratioCalcsForSource}
        chunkMeta={source ? plan.chunk_meta?.[source] : undefined}
        isInjectionFlagged={isFlagged}
        onClose={() => setSource(undefined)}
      />
    </div>
  );
}
