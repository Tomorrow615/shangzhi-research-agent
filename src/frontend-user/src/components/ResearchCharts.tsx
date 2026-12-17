import type { ResearchChartsData } from "../lib/agentTypes";

const fmt = (n: number) => n.toLocaleString("zh-CN");

function extractRatioGroupName(label: string, entity?: string): string {
  let cleaned = label.trim();
  if (entity) {
    cleaned = cleaned.replace(new RegExp(`^${entity.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}[\\s·\\-]*`, "i"), "");
  }
  cleaned = cleaned.replace(/^(?:FY)?20\d{2}[\s年·\-]*/i, "").trim();
  return cleaned || label;
}

export function ResearchCharts({
  charts,
  onSelectSource,
}: {
  charts?: ResearchChartsData;
  onSelectSource: (sourceId: string) => void;
}) {
  if (!charts) return null;
  const growth = charts.growth_comparison ?? [];
  const ratios = charts.ratio_comparison ?? [];
  const cross = charts.entity_comparison ?? [];

  if (!growth.length && !ratios.length && !cross.length) {
    return null;
  }

  // Group derived ratios by metric name (e.g. 毛利率 / 营业利润率) for clean 2-col symmetry
  const ratioGroups = ratios.reduce<Array<{ title: string; items: typeof ratios }>>((acc, item) => {
    const title = extractRatioGroupName(item.label, item.entity);
    const existing = acc.find((g) => g.title === title);
    if (existing) existing.items.push(item);
    else acc.push({ title, items: [item] });
    return acc;
  }, []);

  const maxGrowth = Math.max(
    10,
    ...growth.map((item) => Math.abs(item.growth_pct ?? 0)),
  );
  const maxCrossVal = Math.max(
    1,
    ...cross.flatMap((item) => [item.value_a, item.value_b]),
  );

  return (
    <section className="lab-charts-panel" aria-label="研究数据可视化">
      {ratioGroups.length > 0 && (
        <div className="lab-chart-block">
          <div className="lab-line">
            <h3>衍生比率核算对比</h3>
            <small>当年 % vs 上年 % · 点击卡片核对分子原文</small>
          </div>
          <div className="lab-ratio-groups">
            {ratioGroups.map((group) => {
              const groupMax = Math.max(25, ...group.items.map((x) => x.current_pct));
              return (
                <div key={group.title} className="lab-ratio-group">
                  <span className="lab-ratio-group-title">{group.title}</span>
                  <div className="lab-ratio-grid-2">
                    {group.items.map((item) => {
                      const up = item.pp_delta >= 0;
                      const barPct = Math.min(100, Math.max(6, (item.current_pct / groupMax) * 100));
                      return (
                        <button
                          type="button"
                          key={item.id}
                          className="lab-kpi-tile"
                          onClick={() => item.source_id && onSelectSource(item.source_id)}
                        >
                          <div className="lab-line">
                            <span className="lab-kpi-entity">
                              {item.entity || "指标"} · FY{item.year}
                            </span>
                            <span className={up ? "lab-delta-up" : "lab-delta-down"}>
                              {up ? "+" : ""}
                              {item.pp_delta.toFixed(2)} pp
                            </span>
                          </div>
                          <strong>{item.current_pct.toFixed(2)}%</strong>
                          <small>上年 {item.previous_pct.toFixed(2)}%</small>
                          <div className="lab-ratio-track" aria-hidden="true">
                            <span style={{ width: `${barPct}%` }} />
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {cross.length > 0 && (
        <div className="lab-chart-block">
          <div className="lab-line">
            <h3>跨公司 / 双维指标对照</h3>
            <small>{cross[0]?.unit || "百万美元"} · 点击条形核对原始数据</small>
          </div>
          <div className="lab-cross-list">
            {cross.map((item) => (
              <div key={item.id} className="lab-cross-card">
                <div className="lab-line">
                  <strong>{item.label}</strong>
                  {item.multiple != null && (
                    <span className="lab-tag">体量比 {item.multiple.toFixed(2)}×</span>
                  )}
                </div>
                <div className="lab-bar-pair">
                  <button
                    type="button"
                    className="lab-bar-row"
                    onClick={() => item.source_id_a && onSelectSource(item.source_id_a)}
                  >
                    <span className="lab-bar-label">{item.entity_a}</span>
                    <span className="lab-bar-track">
                      <span
                        className="lab-bar-fill lab-bar-a"
                        style={{ width: `${Math.max(4, (item.value_a / maxCrossVal) * 100)}%` }}
                      />
                    </span>
                    <span className="lab-bar-val">
                      {fmt(item.value_a)}
                      {item.growth_a != null ? ` (${item.growth_a > 0 ? "+" : ""}${item.growth_a}%)` : ""}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="lab-bar-row"
                    onClick={() => item.source_id_b && onSelectSource(item.source_id_b)}
                  >
                    <span className="lab-bar-label">{item.entity_b}</span>
                    <span className="lab-bar-track">
                      <span
                        className="lab-bar-fill lab-bar-b"
                        style={{ width: `${Math.max(4, (item.value_b / maxCrossVal) * 100)}%` }}
                      />
                    </span>
                    <span className="lab-bar-val">
                      {fmt(item.value_b)}
                      {item.growth_b != null ? ` (${item.growth_b > 0 ? "+" : ""}${item.growth_b}%)` : ""}
                    </span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {growth.length > 0 && (
        <div className="lab-chart-block">
          <div className="lab-line">
            <h3>同比增速对比</h3>
            <small>标明财年与当期规模 · 点击核对官方公式</small>
          </div>
          <div className="lab-growth-bars">
            {growth.slice(0, 8).map((item) => {
              const pct = item.growth_pct ?? 0;
              const width = Math.min(100, Math.max(4, (Math.abs(pct) / maxGrowth) * 100));
              const entityPrefix = item.entity && item.entity !== "Apple" ? `${item.entity} · ` : "";
              const labelText = `${entityPrefix}${item.name} (FY${item.year})`;
              return (
                <button
                  type="button"
                  key={item.source_id}
                  className="lab-bar-row"
                  onClick={() => onSelectSource(item.source_id)}
                >
                  <span className="lab-bar-label" title={labelText}>
                    {labelText}
                  </span>
                  <span className="lab-bar-track">
                    <span
                      className={`lab-bar-fill ${pct < 0 ? "lab-bar-neg" : "lab-bar-a"}`}
                      style={{ width: `${width}%` }}
                    />
                  </span>
                  <span className={`lab-bar-val ${pct < 0 ? "lab-down" : "lab-up"}`}>
                    <span className="lab-bar-subval">{fmt(item.current)}</span>
                    {item.growth_pct == null ? "—" : `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
