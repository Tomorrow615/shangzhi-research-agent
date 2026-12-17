import { useEffect, useState } from "react";

import { StatePanel } from "../components/StatePanel";
import { useAdminAuth } from "../context/AdminAuthContext";
import {
  formatObjectType,
  listAdminSources,
  updateAdminSource,
  updateAdminSourceStatus,
  type AdminSourceConfig,
  type AdminSourceConfigPayload,
  type ObjectType,
} from "../lib/admin";

const AUTHORITY_OPTIONS = [
  { value: "", label: "全部" },
  { value: "HIGH", label: "高权威" },
  { value: "MEDIUM", label: "标准可信" },
  { value: "LOW", label: "辅助参考" },
];

function formatAuthority(value: string): string {
  return AUTHORITY_OPTIONS.find((item) => item.value === value)?.label || value;
}

export function SourcesPage() {
  const { session } = useAdminAuth();
  const accessToken = session?.accessToken ?? null;
  const [sources, setSources] = useState<AdminSourceConfig[]>([]);
  const [keyword, setKeyword] = useState("");
  const [objectType, setObjectType] = useState<ObjectType | "">("");
  const [authorityLevel, setAuthorityLevel] = useState("");
  const [enabledOnly, setEnabledOnly] = useState(false);
  const [editing, setEditing] = useState<AdminSourceConfig | null>(null);
  const [errorMessage, setErrorMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);

  async function loadSources() {
    if (!accessToken) return;
    setIsLoading(true);
    setErrorMessage("");
    try {
      const response = await listAdminSources(accessToken, {
        keyword,
        objectType,
        authorityLevel,
        enabledOnly,
        limit: 100,
        offset: 0,
      });
      setSources(response.items);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "信息源加载失败。");
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    if (accessToken) {
      void loadSources();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  async function handleToggle(source: AdminSourceConfig) {
    if (!accessToken) return;
    await updateAdminSourceStatus(accessToken, source.id, !source.is_enabled);
    await loadSources();
  }

  async function handleSave(source: AdminSourceConfig) {
    if (!accessToken) return;
    let strategyJson: Record<string, unknown> = source.strategy_json || {};
    const payload: AdminSourceConfigPayload = {
      source_name: source.source_name,
      object_type: source.object_type,
      source_type: source.source_type,
      base_url: source.base_url,
      authority_level: source.authority_level,
      priority_weight: Number(source.priority_weight),
      is_enabled: source.is_enabled,
      strategy_json: strategyJson,
    };
    await updateAdminSource(accessToken, source.id, payload);
    setEditing(null);
    await loadSources();
  }

  return (
    <div className="page-section">
      <header className="page-title">
        <p className="eyebrow">信息源配置</p>
        <h1>信息源配置中心</h1>
      </header>

      <section className="section-card">
        <div className="field-row">
          <label className="field">
            <span>关键字</span>
            <input
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              placeholder="信息源名称、编码或 URL"
            />
          </label>
          <label className="field">
            <span>对象类型</span>
            <select
              value={objectType}
              onChange={(event) => setObjectType(event.target.value as ObjectType | "")}
            >
              <option value="">全部</option>
              <option value="STOCK">股票</option>
              <option value="COMPANY">公司</option>
              <option value="COMMODITY">商品</option>
            </select>
          </label>
          <label className="field">
            <span>权威度</span>
            <select
              value={authorityLevel}
              onChange={(event) => setAuthorityLevel(event.target.value)}
            >
              {AUTHORITY_OPTIONS.map((item) => (
                <option key={item.value || "all"} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="toolbar-inline">
          <label className="check-row">
            <input
              type="checkbox"
              checked={enabledOnly}
              onChange={(event) => setEnabledOnly(event.target.checked)}
            />
            <span>仅看启用</span>
          </label>
          <button type="button" className="button-primary" onClick={() => void loadSources()}>
            应用筛选
          </button>
        </div>
        {errorMessage ? <p className="form-message form-message-error">{errorMessage}</p> : null}
      </section>

      {isLoading && sources.length === 0 ? (
        <StatePanel eyebrow="信息源" title="正在加载信息源" description="请稍候。" />
      ) : null}

      <section className="data-grid source-config-grid">
        {sources.map((source) => {
          const isEditing = editing?.id === source.id;
          const row = isEditing ? editing : source;
          return (
            <article key={source.id} className="data-card">
              <div className="data-card-header">
                <div>
                  <p className="eyebrow">{source.source_code}</p>
                  {isEditing ? (
                    <input
                      value={row.source_name}
                      onChange={(event) => setEditing({ ...row, source_name: event.target.value })}
                    />
                  ) : (
                    <h2>{source.source_name}</h2>
                  )}
                </div>
                <div className="chip-row">
                  <span className={source.is_enabled ? "tag-chip tag-positive" : "tag-chip"}>
                    {source.is_enabled ? "已启用" : "未启用"}
                  </span>
                  <span className="tag-chip tag-warm">{formatAuthority(source.authority_level)}</span>
                </div>
              </div>

              {isEditing ? (
                <div className="form-grid">
                  <div className="field-row">
                    <label className="field">
                      <span>权威度</span>
                      <select
                        value={row.authority_level}
                        onChange={(event) => setEditing({ ...row, authority_level: event.target.value })}
                      >
                        <option value="HIGH">高权威</option>
                        <option value="MEDIUM">标准可信</option>
                        <option value="LOW">辅助参考</option>
                      </select>
                    </label>
                    <label className="field">
                      <span>优先级权重</span>
                      <input
                        type="number"
                        value={row.priority_weight}
                        onChange={(event) => setEditing({ ...row, priority_weight: Number(event.target.value) })}
                      />
                    </label>
                  </div>
                  <label className="field">
                    <span>Base URL</span>
                    <input
                      value={row.base_url || ""}
                      onChange={(event) => setEditing({ ...row, base_url: event.target.value || null })}
                    />
                  </label>
                  <label className="check-row">
                    <input
                      type="checkbox"
                      checked={row.is_enabled}
                      onChange={(event) => setEditing({ ...row, is_enabled: event.target.checked })}
                    />
                    <span>启用信息源</span>
                  </label>
                  <div className="button-row">
                    <button type="button" className="button-primary" onClick={() => void handleSave(row)}>
                      保存
                    </button>
                    <button type="button" className="button-ghost" onClick={() => setEditing(null)}>
                      取消
                    </button>
                  </div>
                </div>
              ) : (
                <>
                  <dl className="meta-grid meta-grid-compact">
                    <div><dt>对象类型</dt><dd>{formatObjectType(source.object_type)}</dd></div>
                    <div><dt>来源类型</dt><dd>{source.source_type}</dd></div>
                    <div><dt>权威度</dt><dd>{formatAuthority(source.authority_level)}</dd></div>
                    <div><dt>权重</dt><dd>{source.priority_weight}</dd></div>
                    <div><dt>Base URL</dt><dd>{source.base_url || "未配置"}</dd></div>
                  </dl>
                  <div className="button-row button-row-tight">
                    <button type="button" className="button-secondary" onClick={() => setEditing(source)}>
                      编辑权威度
                    </button>
                    <button type="button" className="button-secondary" onClick={() => void handleToggle(source)}>
                      {source.is_enabled ? "禁用" : "启用"}
                    </button>
                  </div>
                </>
              )}
            </article>
          );
        })}
      </section>
    </div>
  );
}
