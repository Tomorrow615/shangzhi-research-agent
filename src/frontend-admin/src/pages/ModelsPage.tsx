import { useEffect, useState, type FormEvent } from "react";

import { StatePanel } from "../components/StatePanel";
import { useAdminAuth } from "../context/AdminAuthContext";
import {
  createAdminModel,
  disableAdminModel,
  formatDateTime,
  listAdminModels,
  setAdminModelDefault,
  updateAdminModel,
  updateAdminModelStatus,
  type AdminModelConfig,
  type AdminModelConfigPayload,
} from "../lib/admin";

type EnabledFilter = "all" | "enabled";
type EditorMode = "create" | "edit" | null;

const DEFAULT_CONFIG_TEXT = JSON.stringify(
  { temperature: 0.2, max_output_tokens: 4096 },
  null,
  2,
);

function buildInitialForm(model?: AdminModelConfig) {
  return {
    provider_code: model?.provider_code || "openai-compatible",
    model_name: model?.model_name || "gemini-2.5-flash-image",
    display_name: model?.display_name || "Packy Gemini 2.5 Flash Image",
    scene_type: model?.scene_type || "GENERAL",
    api_base_url: model?.api_base_url || "https://www.packyapi.com/v1",
    api_key: "",
    is_enabled: model?.is_enabled ?? true,
    is_default: model?.is_default ?? false,
    config_json: model
      ? JSON.stringify(model.config_json || {}, null, 2)
      : DEFAULT_CONFIG_TEXT,
  };
}

export function ModelsPage() {
  const { session } = useAdminAuth();
  const accessToken = session?.accessToken ?? null;

  const [keyword, setKeyword] = useState("");
  const [enabledFilter, setEnabledFilter] = useState<EnabledFilter>("all");

  const [models, setModels] = useState<AdminModelConfig[]>([]);
  const [total, setTotal] = useState(0);
  const [errorMessage, setErrorMessage] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [editorMode, setEditorMode] = useState<EditorMode>(null);
  const [editingModel, setEditingModel] = useState<AdminModelConfig | null>(null);
  const [form, setForm] = useState(buildInitialForm());

  async function loadModels(
    nextKeyword = keyword,
    nextEnabledFilter = enabledFilter,
  ) {
    if (!accessToken) {
      setErrorMessage("当前管理员会话不可用，请重新登录。");
      return;
    }

    setIsLoading(true);
    setErrorMessage("");

    try {
      const response = await listAdminModels(accessToken, {
        keyword: nextKeyword,
        enabledOnly: nextEnabledFilter === "enabled",
        limit: 50,
        offset: 0,
      });
      setModels(response.items);
      setTotal(response.total);
      setLastUpdatedAt(new Date().toISOString());
    } catch (error) {
      setErrorMessage(
        error instanceof Error ? error.message : "模型列表加载失败，请稍后重试。",
      );
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    const token = accessToken;
    if (!token) {
      return;
    }
    const resolvedAccessToken: string = token;

    let cancelled = false;

    async function bootstrap() {
      setIsLoading(true);
      setErrorMessage("");

      try {
        const response = await listAdminModels(resolvedAccessToken, {
          limit: 50,
          offset: 0,
        });
        if (cancelled) {
          return;
        }

        setModels(response.items);
        setTotal(response.total);
        setLastUpdatedAt(new Date().toISOString());
      } catch (error) {
        if (cancelled) {
          return;
        }

        setErrorMessage(
          error instanceof Error ? error.message : "模型列表加载失败，请稍后重试。",
        );
      } finally {
        if (!cancelled) {
          setIsLoading(false);
        }
      }
    }

    void bootstrap();

    return () => {
      cancelled = true;
    };
  }, [accessToken]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await loadModels(keyword, enabledFilter);
  }

  async function handleReset() {
    setKeyword("");
    setEnabledFilter("all");
    await loadModels("", "all");
  }

  function startCreate() {
    setEditorMode("create");
    setEditingModel(null);
    setForm(buildInitialForm());
    setSuccessMessage("");
    setErrorMessage("");
  }

  function startEdit(model: AdminModelConfig) {
    setEditorMode("edit");
    setEditingModel(model);
    setForm(buildInitialForm(model));
    setSuccessMessage("");
    setErrorMessage("");
  }

  function closeEditor() {
    setEditorMode(null);
    setEditingModel(null);
    setForm(buildInitialForm());
  }

  function buildPayload(): AdminModelConfigPayload {
    let configJson: Record<string, unknown> = {};
    try {
      configJson = JSON.parse(form.config_json || "{}") as Record<string, unknown>;
    } catch {
      throw new Error("配置 JSON 格式不正确。");
    }

    return {
      provider_code: form.provider_code.trim(),
      model_name: form.model_name.trim(),
      display_name: form.display_name.trim(),
      scene_type: form.scene_type.trim() || "GENERAL",
      api_base_url: form.api_base_url.trim() || null,
      api_key: form.api_key.trim() || null,
      is_enabled: form.is_enabled,
      is_default: form.is_default,
      config_json: configJson,
    };
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!accessToken) {
      return;
    }

    setErrorMessage("");
    setSuccessMessage("");

    try {
      const payload = buildPayload();
      if (editingModel) {
        await updateAdminModel(accessToken, editingModel.id, payload);
        setSuccessMessage("模型配置已更新，用户端刷新后即可同步。");
      } else {
        await createAdminModel(accessToken, payload);
        setSuccessMessage("模型配置已新增，用户端刷新后即可看到。");
      }

      closeEditor();
      await loadModels();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "模型保存失败。");
    }
  }

  async function handleToggle(model: AdminModelConfig) {
    if (!accessToken) {
      return;
    }

    await updateAdminModelStatus(accessToken, model.id, !model.is_enabled);
    await loadModels();
  }

  async function handleDefault(model: AdminModelConfig) {
    if (!accessToken) {
      return;
    }

    await setAdminModelDefault(accessToken, model.id);
    await loadModels();
  }

  async function handleDisable(model: AdminModelConfig) {
    if (!accessToken) {
      return;
    }

    await disableAdminModel(accessToken, model.id);
    await loadModels();
  }

  return (
    <div className="page-section">
      <header className="page-title">
        <p className="eyebrow">模型配置</p>
        <h1>模型配置中心</h1>
        {/* <p>
          当前页面调用 <code>/admin/models</code>，可按关键字和是否启用过滤，
          方便管理员快速查看当前模型配置情况。
        </p> */}
        <div className="page-meta-line">
          <p className="field-hint">
            最近刷新：{formatDateTime(lastUpdatedAt)}
          </p>
          <div className="button-row button-row-tight">
            <button
              type="button"
              className="button-secondary"
              onClick={() => {
                void loadModels();
              }}
              disabled={isLoading}
            >
              刷新模型
            </button>
          </div>
        </div>
      </header>

      <section className="section-card">
        <form className="form-grid" onSubmit={handleSubmit}>
          <div className="field-row">
            <label className="field">
              <span>关键字</span>
              <input
                value={keyword}
                onChange={(event) => setKeyword(event.target.value)}
                placeholder="模型名称、展示名或提供方"
              />
            </label>

            <label className="field">
              <span>启用状态</span>
              <select
                value={enabledFilter}
                onChange={(event) =>
                  setEnabledFilter(event.target.value as EnabledFilter)
                }
              >
                <option value="all">全部</option>
                <option value="enabled">仅启用</option>
              </select>
            </label>
          </div>

          {errorMessage ? (
            <p className="form-message form-message-error">{errorMessage}</p>
          ) : null}

          {successMessage ? (
            <p className="form-message form-message-success">{successMessage}</p>
          ) : null}

          <div className="toolbar-inline">
            <p className="field-hint">
              当前共返回 <strong>{total}</strong> 条模型记录。
            </p>
            <div className="button-row button-row-tight">
              <button
                type="button"
                className="button-secondary"
                disabled={isLoading || models.some((model) => Boolean(model.config_json?.managed_locally))}
                onClick={startCreate}
              >
                新增模型配置
              </button>
              <button
                type="submit"
                className="button-primary"
                disabled={isLoading}
              >
                {isLoading ? "正在加载..." : "应用筛选"}
              </button>
              <button
                type="button"
                className="button-secondary"
                onClick={() => {
                  void loadModels();
                }}
                disabled={isLoading}
              >
                刷新
              </button>
              <button
                type="button"
                className="button-ghost"
                onClick={() => {
                  void handleReset();
                }}
                disabled={isLoading}
              >
                清空筛选
              </button>
            </div>
          </div>
        </form>
      </section>

      {editorMode ? (
        <section className="section-card">
          <div className="toolbar-inline">
            <div>
              <h2>{editorMode === "edit" ? "编辑模型" : "新增模型"}</h2>
              <p className="field-hint">
                支持 PackyAPI、DeepSeek、通义千问等 OpenAI-Compatible 模型；API Key 不会在前端明文回显。
              </p>
            </div>
            <button type="button" className="button-ghost" onClick={closeEditor}>
              收起
            </button>
          </div>

          <form className="form-grid" onSubmit={handleSave}>
            <div className="field-row">
              <label className="field">
                <span>展示名称</span>
                <input
                  value={form.display_name}
                  onChange={(event) =>
                    setForm({ ...form, display_name: event.target.value })
                  }
                  placeholder="例如：DeepSeek V4 Flash / 通义千问 Plus"
                />
              </label>

              <label className="field">
              <span>模型名称</span>
              <input
                value={form.model_name}
                onChange={(event) =>
                  setForm({ ...form, model_name: event.target.value })
                }
                  placeholder="例如：gemini-2.5-flash-image"
              />
            </label>
          </div>

            <div className="field-row">
              <label className="field">
                <span>接口格式</span>
                <select
                  value={form.provider_code}
                  onChange={(event) =>
                    setForm({ ...form, provider_code: event.target.value })
                  }
                >
                  <option value="gemini">Gemini</option>
                  <option value="openai-compatible">OpenAI-Compatible</option>
                </select>
              </label>

              <label className="field">
                <span>适用场景</span>
                <select
                  value={form.scene_type}
                  onChange={(event) =>
                    setForm({ ...form, scene_type: event.target.value })
                  }
                >
                  <option value="GENERAL">通用</option>
                  <option value="STOCK_RESEARCH">股票调研</option>
                  <option value="COMPANY_RESEARCH">公司调研</option>
                  <option value="COMMODITY_RESEARCH">商品调研</option>
                </select>
              </label>
            </div>

            <label className="field">
              <span>API Base URL</span>
              <input
                value={form.api_base_url}
                onChange={(event) =>
                  setForm({ ...form, api_base_url: event.target.value })
                }
                placeholder="PackyAPI: https://www.packyapi.com/v1"
              />
            </label>

            <label className="field">
              <span>API Key</span>
              <input
                value={form.api_key}
                onChange={(event) => setForm({ ...form, api_key: event.target.value })}
                placeholder={editingModel ? "不填则保留原 Key" : "请输入 Key"}
              />
            </label>

            <label className="field">
              <span>调用参数 JSON</span>
              <textarea
                rows={5}
                value={form.config_json}
                onChange={(event) =>
                  setForm({ ...form, config_json: event.target.value })
                }
              />
            </label>

            <div className="field-row">
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={form.is_enabled}
                  onChange={(event) =>
                    setForm({ ...form, is_enabled: event.target.checked })
                  }
                />
                <span>启用模型</span>
              </label>
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={form.is_default}
                  onChange={(event) =>
                    setForm({ ...form, is_default: event.target.checked })
                  }
                />
                <span>设为默认</span>
              </label>
            </div>

            <div className="button-row">
              <button type="submit" className="button-primary">
                {editorMode === "edit" ? "保存修改" : "新增模型"}
              </button>
              <button type="button" className="button-secondary" onClick={closeEditor}>
                取消
              </button>
            </div>
          </form>
        </section>
      ) : null}

      {isLoading && models.length === 0 ? (
        <StatePanel
          eyebrow="模型状态"
          title="正在加载模型列表"
          description="当前正在同步模型配置与筛选结果，请稍候。"
        />
      ) : null}

      {models.length === 0 && !isLoading ? (
        <StatePanel
          eyebrow="模型状态"
          title="当前没有匹配的模型"
          description="你可以调整关键字或启用状态后重新查询。"
          tone={errorMessage ? "danger" : "warning"}
          actions={
            <button
              type="button"
              className="button-primary"
              onClick={() => {
                void loadModels();
              }}
            >
              再刷新一次
            </button>
          }
        />
      ) : null}

      <section className="data-grid">
        {models.map((model) => (
          <article key={model.id} className="data-card">
            <div className="data-card-header">
              <div>
                <p className="eyebrow">模型 #{model.id}</p>
                <h2>{model.display_name}</h2>
              </div>
              <div className="chip-row">
                <span className={model.is_enabled ? "tag-chip tag-positive" : "tag-chip"}>
                  {model.is_enabled ? "已启用" : "未启用"}
                </span>
                {model.is_default ? (
                  <span className="tag-chip tag-warm">默认模型</span>
                ) : null}
              </div>
            </div>

            <dl className="meta-grid meta-grid-compact">
              <div>
                <dt>提供方</dt>
                <dd>{model.provider_code}</dd>
              </div>
              <div>
                <dt>模型名</dt>
                <dd>{model.model_name}</dd>
              </div>
              <div>
                <dt>场景</dt>
                <dd>{model.scene_type}</dd>
              </div>
              <div>
                <dt>更新时间</dt>
                <dd>{formatDateTime(model.updated_at)}</dd>
              </div>
              <div>
                <dt>API Base URL</dt>
                <dd>{model.api_base_url || "未配置"}</dd>
              </div>
              <div>
                <dt>API Key</dt>
                <dd>{model.config_json?.managed_locally ? (model.provider_code === "local" ? "无需密钥" : "本机环境变量") : model.api_key_masked || "未配置"}</dd>
              </div>
            </dl>

            <p className="field-hint">
              当前配置项数量：{Object.keys(model.config_json || {}).length}
            </p>

            <div className="button-row button-row-tight">
              {model.config_json?.managed_locally ? (
                <span className="field-hint">本地模型由启动参数管理，网页仅供查看。</span>
              ) : <>
              <button type="button" className="button-secondary" onClick={() => startEdit(model)}>
                编辑
              </button>
              <button
                type="button"
                className="button-secondary"
                onClick={() => {
                  void handleToggle(model);
                }}
              >
                {model.is_enabled ? "禁用" : "启用"}
              </button>
              {!model.is_default ? (
                <button
                  type="button"
                  className="button-secondary"
                  onClick={() => {
                    void handleDefault(model);
                  }}
                >
                  设为默认
                </button>
              ) : null}
              <button
                type="button"
                className="button-ghost"
                onClick={() => {
                  void handleDisable(model);
                }}
              >
                软删除
              </button>
              </>}
            </div>
          </article>
        ))}
      </section>
    </div>
  );
}
