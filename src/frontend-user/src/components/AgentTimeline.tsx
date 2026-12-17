import { useState } from "react";
import { shortSourceLabel, type AgentRunData, type AgentStepEvent, type PlanStep } from "../lib/agentTypes";

const fmt = (n: number) => n.toLocaleString("zh-CN");

const STEP_LABELS: Record<string, string> = {
  security_scan: "文档安全边界扫描",
  bm25: "BM25 词法召回",
  hybrid: "混合检索 + 重排 (BM25 + 向量 + RRF)",
  plan: "制定 / 更新研究计划",
  list_corpus_index: "浏览语料目录索引",
  read_materials: "读取原文证据",
  compare_metrics: "计算同比增速与增量",
  calculate_ratio: "计算衍生财务比率",
  cross_compare: "执行跨维度对比",
  search_materials: "补充多轮检索",
  search_authoritative_web: "检索权威外部信源",
  tool_error: "工具错误恢复",
  reflect: "事实验证反思修复",
  verify: "最终引用与数字校验",
  blocked: "执行已中止",
};

const PLAN_STATUS_LABELS: Record<PlanStep["status"], string> = {
  pending: "待执行",
  in_progress: "进行中",
  done: "已完成",
  gap: "信息缺口",
};

const REJECT_LABELS: Record<string, string> = {
  unread_source: "引用了未读取的来源",
  unsupported_number: "数字或单位在原文中无直接对应",
  metric_mismatch: "实体或指标与数值口径不匹配",
  invalid_format: "引用标注格式异常",
};

export function AgentTimeline({
  run,
  onSelectSource,
  live = false,
}: {
  run: Partial<AgentRunData>;
  onSelectSource: (sourceId: string) => void;
  live?: boolean;
}) {
  const [expanded, setExpanded] = useState(true);
  const [showRetrievalDetail, setShowRetrievalDetail] = useState<number | null>(null);

  const usage = run.usage ?? { calls: 0, prompt_tokens: 0, completion_tokens: 0 };
  const totalTokens = usage.prompt_tokens + usage.completion_tokens;
  const rawPlan = run.plan ?? [];
  const isFinishedSuccess = !live && run.mode !== "abstain" && (run.claims?.length ?? 0) > 0;
  const plan = isFinishedSuccess
    ? rawPlan.map((step) => ({
        ...step,
        status: step.status === "gap" ? ("gap" as const) : ("done" as const),
      }))
    : rawPlan;
  const events = (run.events ?? []) as AgentStepEvent[];
  const readIds = run.read_ids ?? [];
  const security = run.security;

  return (
    <div className="lab-trace">
      <div className="lab-line">
        <div className="lab-line" style={{ gap: 8 }}>
          <h2>{live ? "实时研究轨迹" : "调研与核验轨迹"}</h2>
          {live && <span className="lab-live-dot">运行中</span>}
        </div>
        <div className="lab-line" style={{ gap: 10 }}>
          {run.duration_ms != null && <small>{(run.duration_ms / 1000).toFixed(1)} s</small>}
          <button type="button" className="lab-link" onClick={() => setExpanded((v) => !v)}>
            {expanded ? "收起详情" : "展开详情"}
          </button>
        </div>
      </div>

      <div className="lab-stats lab-stats-4">
        <span>
          <strong>
            {usage.calls} / {run.budget ?? 0}
          </strong>
          模型请求
        </span>
        <span>
          <strong>{fmt(totalTokens)}</strong>
          Tokens
        </span>
        <span>
          <strong>{readIds.length}</strong>
          已读证据
        </span>
        <span>
          <strong>
            {run.cost_estimate_cny != null ? `¥${run.cost_estimate_cny.toFixed(4)}` : "¥0.0000"}
          </strong>
          估算费用
        </span>
      </div>

      {security && (
        <div className={`lab-security-bar ${security.status === "quarantined" ? "is-alert" : "is-clean"}`}>
          <span>
            {security.status === "quarantined"
              ? `安全隔离：检测到 ${security.flagged_ids.length} 份材料含异常指令文本，已剥离并隔离`
              : `安全扫描通过 · 已核验 ${security.scanned_docs} 份材料`}
          </span>
        </div>
      )}

      {plan.length > 0 && (
        <div className="lab-plan-box">
          <div className="lab-line">
            <h3>动态研究计划</h3>
            <small>
              {plan.filter((s) => s.status === "done").length} / {plan.length} 完成
            </small>
          </div>
          <ul className="lab-plan-list">
            {plan.map((step) => (
              <li key={step.id} className={`lab-plan-item is-${step.status}`}>
                <span className="lab-plan-badge">{PLAN_STATUS_LABELS[step.status]}</span>
                <div>
                  <strong>{step.title}</strong>
                  {step.note && <small>{step.note}</small>}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {expanded && (
        <ol className="lab-timeline-list">
          {events.map((step, i) => {
            const isModel = step.name === "model";
            const title = isModel
              ? step.action === "tool"
                ? "模型自主决策 · 调用工具"
                : step.action === "reflect"
                  ? "模型反思自纠错"
                  : "模型综合结论"
              : STEP_LABELS[step.name] || step.name;

            const rejectCounts =
              step.name === "verify" && step.rejected?.length
                ? Object.entries(
                    step.rejected.reduce<Record<string, number>>((acc, code) => {
                      acc[code] = (acc[code] ?? 0) + 1;
                      return acc;
                    }, {}),
                  )
                : [];

            return (
              <li key={i} className={`lab-tl-item ${step.name === "blocked" ? "is-error" : ""}`}>
                <div className="lab-line">
                  <strong>{title}</strong>
                  {step.ms != null && <small>{step.ms} ms</small>}
                </div>

                {step.name === "security_scan" && (
                  <small>
                    扫描 {step.scanned_docs ?? 0} 份材料 · 风险标记 {step.flagged_ids?.length ?? 0} 份
                  </small>
                )}

                {(step.name === "bm25" || step.name === "hybrid") && (
                  <>
                    <small>
                      从 {step.count} 条材料中召回 {step.ids?.length ?? 0} 条候选
                      {step.rewrite?.inferred_ratios?.length
                        ? ` · 识别比率意图 (${step.rewrite.inferred_ratios.map((r) => r[2]).join("、")})`
                        : ""}
                    </small>
                    {step.details && step.details.length > 0 && (
                      <button
                        type="button"
                        className="lab-link lab-mini-btn"
                        onClick={() => setShowRetrievalDetail(showRetrievalDetail === i ? null : i)}
                      >
                        {showRetrievalDetail === i ? "隐藏 RRF 打分明细" : "查看 BM25 / 向量 / RRF 打分"}
                      </button>
                    )}
                    {showRetrievalDetail === i && step.details && (
                      <div className="lab-score-breakdown">
                        {step.details.slice(0, 5).map((d) => (
                          <div key={d.id} className="lab-score-row">
                            <span>{shortSourceLabel(d.id)}</span>
                            <small>
                              BM25 {d.bm25.toFixed(2)} · Vec {d.vector.toFixed(2)} · Rerank {d.rerank.toFixed(2)}
                            </small>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                )}

                {isModel && (
                  <small>
                    {run.model} · 输入 {fmt(step.prompt_tokens ?? 0)} / 输出 {fmt(step.completion_tokens ?? 0)} Tokens
                  </small>
                )}

                {(step.name === "search_materials" || step.name === "search_authoritative_web") && step.query && (
                  <small>
                    检索词：「{step.query}」{step.ids?.length ? ` · 命中 ${step.ids.length} 条权威材料` : ""}
                  </small>
                )}

                {step.name === "calculate_ratio" && step.label && (
                  <small>
                    计算衍生比率：{step.label}（{step.calc_id}）
                  </small>
                )}

                {step.name === "cross_compare" && <small>双指标交叉比对（{step.calc_id}）</small>}

                {step.name === "tool_error" && (
                  <small>
                    工具 {step.tool} 参数异常 ({step.code})，已反馈给模型自我修正
                  </small>
                )}

                {step.name === "reflect" && (
                  <small>
                    {step.status === "retrying"
                      ? `拦截 ${step.rejected_count} 条未达标草稿，触发反思修复`
                      : `反思完成：未达标条目 ${step.before_rejected ?? 0} → ${step.after_rejected ?? 0}（修复 ${step.repaired ?? 0} 条）`}
                  </small>
                )}

                {step.name === "verify" && (
                  <>
                    <small>
                      通过核验 {step.accepted ?? 0} 条 · 拦截 {step.rejected?.length ?? 0} 条
                      {step.repaired ? ` · 反思修复 ${step.repaired} 条` : ""}
                    </small>
                    {rejectCounts.map(([code, cnt]) => (
                      <small key={code} className="lab-down">
                        已拦截：{REJECT_LABELS[code] || "引用格式异常"}
                        {cnt > 1 ? ` ×${cnt}` : ""}
                      </small>
                    ))}
                  </>
                )}

                {step.name === "blocked" && (
                  <small className="lab-down">执行因 {step.reason || "安全或预算限制"} 安全中止</small>
                )}

                {step.ids && step.ids.length > 0 && (
                  <div className="lab-refs">
                    {step.ids.map((id) => (
                      <button type="button" key={id} onClick={() => onSelectSource(id)}>
                        {shortSourceLabel(id)}
                        {step.scores?.[id] != null ? ` · ${step.scores[id].toFixed(2)}` : ""}
                      </button>
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
