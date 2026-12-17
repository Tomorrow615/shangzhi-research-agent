import { useEffect } from "react";
import type { MetricCalculation } from "../lib/agentTypes";
import type { ResearchMaterial } from "../lib/research";

const fmt = (n: number) => n.toLocaleString("zh-CN");

export function EvidenceDrawer({
  material,
  calculation,
  ratioCalculations = [],
  chunkMeta,
  isInjectionFlagged = false,
  onClose,
}: {
  material: ResearchMaterial | null;
  calculation?: MetricCalculation;
  ratioCalculations?: MetricCalculation[];
  chunkMeta?: {
    doc_title?: string;
    section?: string;
    page_number?: number | null;
    char_start?: number;
    char_end?: number;
  };
  isInjectionFlagged?: boolean;
  onClose: () => void;
}) {
  useEffect(() => {
    if (!material) return;
    function onKeyDown(e: KeyboardEvent) {
      if (e.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [material, onClose]);

  if (!material) return null;

  return (
    <div className="lab-drawer-backdrop" role="presentation" onClick={onClose}>
      <aside
        className="lab-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="原文证据溯源抽屉"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="lab-drawer-head">
          <div>
            <span className="lab-kicker">{material.topic_tag} · 原文证据溯源</span>
            <h2>{material.title}</h2>
          </div>
          <button type="button" className="lab-drawer-close" onClick={onClose} aria-label="关闭证据抽屉">
            ✕
          </button>
        </header>

        <div className="lab-drawer-meta">
          <span className="lab-tag">{material.source_name}</span>
          <span className="lab-meta-chip">
            可信度：{material.authority_level === "HIGH" ? "高" : "中"}
          </span>
          {chunkMeta?.page_number != null && (
            <span className="lab-meta-chip">第 {chunkMeta.page_number} 页</span>
          )}
          {chunkMeta?.section && (
            <span className="lab-meta-chip">章节：{chunkMeta.section}</span>
          )}
          {chunkMeta?.char_start != null && chunkMeta?.char_end != null && (
            <span className="lab-meta-chip">
              字符 {chunkMeta.char_start + 1}–{chunkMeta.char_end}
            </span>
          )}
        </div>

        {isInjectionFlagged && (
          <div className="lab-security-bar is-alert">
            <span>安全审计提示：系统在该材料中检测到疑似 Prompt Injection 文本，已自动剥离其指令句段后再进入事实验证池。</span>
          </div>
        )}

        <section className="lab-drawer-section">
          <h3>原文摘录</h3>
          <blockquote className="lab-drawer-quote">{material.content_text}</blockquote>
        </section>

        {calculation && calculation.kind == null && calculation.current != null && calculation.previous != null && (
          <section className="lab-drawer-section lab-formula">
            <h3>同比核算公式 · {calculation.unit || "百万美元"}</h3>
            <p>
              当年（FY{calculation.year}）：<strong>{fmt(calculation.current)}</strong> · 上年：
              <strong>{fmt(calculation.previous)}</strong>
            </p>
            <p>
              增量 = {fmt(calculation.current)} − {fmt(calculation.previous)} ={" "}
              <strong>{calculation.delta != null ? `${calculation.delta > 0 ? "+" : ""}${fmt(calculation.delta)}` : "—"}</strong>
            </p>
            <p>
              同比 = {calculation.delta != null ? fmt(calculation.delta) : "—"} ÷ {fmt(calculation.previous)} × 100% ={" "}
              <strong>{calculation.growth_pct != null ? `${calculation.growth_pct}%` : "基期不适用"}</strong>
            </p>
          </section>
        )}

        {ratioCalculations.length > 0 && (
          <section className="lab-drawer-section lab-formula">
            <h3>关联衍生比率公式</h3>
            {ratioCalculations.map((r, idx) => (
              <div key={idx} className="lab-ratio-formula-item">
                <strong>
                  {r.entity && r.name.startsWith(r.entity) ? r.name : `${r.entity} · ${r.name}`}（FY{r.year}）
                </strong>
                <p>
                  当年比率 = {fmt(r.numerator_current ?? 0)} ÷ {fmt(r.denominator_current ?? 0)} × 100% ={" "}
                  <strong>{r.current_pct}%</strong>
                </p>
                <p>
                  上年比率 = {fmt(r.numerator_previous ?? 0)} ÷ {fmt(r.denominator_previous ?? 0)} × 100% ={" "}
                  <strong>{r.previous_pct}%</strong> · 同比变动{" "}
                  <strong>{r.pp_delta && !r.pp_delta.startsWith("-") ? `+${r.pp_delta}` : r.pp_delta} 个百分点</strong>
                </p>
              </div>
            ))}
          </section>
        )}

        {material.source_url && (
          <section className="lab-drawer-section">
            <h3>原始出处核验</h3>
            <p className="lab-drawer-note">
              {material.source_url.includes("sec.gov")
                ? "本条证据来自美国证监会 SEC EDGAR 官方 XBRL 备案文件，点击下方可直接跳转原文核验。"
                : material.source_url.includes("eastmoney.com") || material.source_url.includes("cninfo.com.cn")
                  ? "本条证据采集自东方财富/交易所法定披露接口，点击下方可打开官方公告或财务页复核。"
                  : material.source_url.includes("fred.stlouisfed.org")
                    ? "本条证据来自美联储圣路易斯联储（FRED）官方宏观经济数据库。"
                    : "本条证据来自限定权威财经信源白名单，支持跳转原文链接审验。"}
            </p>
            <a className="lab-submit lab-drawer-link" href={material.source_url} target="_blank" rel="noreferrer">
              打开官方原始出处 ↗
            </a>
          </section>
        )}
      </aside>
    </div>
  );
}
