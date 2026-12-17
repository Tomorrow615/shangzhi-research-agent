import { useEffect, useState, type FormEvent, type KeyboardEvent } from "react";

import { MarkdownRenderer } from "../components/MarkdownRenderer";
import { useAuth } from "../context/AuthContext";
import {
  fetchChatOptions,
  sendChatCompletion,
  type ChatAnswerMode,
  type ChatCitation,
  type ChatMessage,
  type ChatModeOption,
  type ChatModelOption,
  type ChatObjectType,
} from "../lib/chat";

interface UiChatMessage extends ChatMessage {
  id: string;
  citations?: ChatCitation[];
  note?: string | null;
}

const CHAT_SCOPES: Array<{
  value: ChatObjectType;
  label: string;
}> = [
  { value: "STOCK", label: "股票市场" },
  { value: "COMPANY", label: "公司经营" },
  { value: "COMMODITY", label: "大宗商品" },
];

const PROMPT_SUGGESTIONS: Record<ChatObjectType, string[]> = {
  STOCK: [
    "半导体板块对比营收增速与研发费用率时，最应关注哪几个财务口径？",
    "分析高股息白酒龙头时，PE、PB 与现金流该如何交叉观察？",
    "如何快速排查上市公司年报中的一次性收益水分？",
  ],
  COMPANY: [
    "帮我搭一份对比两家 SaaS 或科技公司的商业尽调提纲。",
    "净收入留存率（NRR）下滑但新客增长很快，通常意味着什么信号？",
    "阅读公司 10-K 年报时，先重点核查哪几张表和附注？",
  ],
  COMMODITY: [
    "美联储实际利率变化一般如何影响黄金价格中枢？",
    "跟踪原油与化工周期品时，应该优先关注哪些供需与库存指标？",
    "拆解一个大宗商品价格中短期波动的分析框架。",
  ],
};

function createMessageId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function buildUiMessage(role: ChatMessage["role"], content: string): UiChatMessage {
  return {
    id: createMessageId(),
    role,
    content,
  };
}

function findModeByCode(modes: ChatModeOption[], code: ChatAnswerMode): ChatModeOption | undefined {
  return modes.find((item) => item.code === code);
}

function cleanModelLabel(name: string): string {
  return name.replace(/（经典模式使用模拟材料）/g, "").trim();
}

export function ChatPage() {
  const { session } = useAuth();
  const accessToken = session?.accessToken ?? null;

  const [selectedScope, setSelectedScope] = useState<ChatObjectType>("STOCK");
  const [modelOptions, setModelOptions] = useState<ChatModelOption[]>([]);
  const [modeOptions, setModeOptions] = useState<ChatModeOption[]>([]);
  const [selectedModel, setSelectedModel] = useState("");
  const [selectedMode, setSelectedMode] = useState<ChatAnswerMode>("AUTO");
  const [messages, setMessages] = useState<UiChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [submitError, setSubmitError] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isLoadingOptions, setIsLoadingOptions] = useState(false);

  useEffect(() => {
    const token = accessToken;
    if (!token) return;
    let cancelled = false;

    async function loadOptions() {
      setIsLoadingOptions(true);
      try {
        const response = await fetchChatOptions(token!, selectedScope);
        if (cancelled) return;
        setModelOptions(response.models);
        setModeOptions(response.modes);
        setSelectedModel((cur) => {
          if (cur && response.models.some((item) => item.value === cur)) return cur;
          return response.default_model || response.models[0]?.value || "";
        });
        setSelectedMode((cur) => {
          const matched = findModeByCode(response.modes, cur);
          if (matched?.is_available) return cur;
          const def = findModeByCode(response.modes, response.default_mode);
          return def?.is_available ? response.default_mode : "CHAT";
        });
      } catch (error) {
        if (!cancelled) {
          setSubmitError(error instanceof Error ? error.message : "对话配置加载失败，请稍后重试。");
        }
      } finally {
        if (!cancelled) setIsLoadingOptions(false);
      }
    }

    void loadOptions();
    return () => {
      cancelled = true;
    };
  }, [accessToken, selectedScope]);

  async function submitMessage(content: string) {
    if (!accessToken) {
      setSubmitError("当前会话不可用，请重新登录。");
      return;
    }
    const trimmed = content.trim();
    if (!trimmed) return;

    const nextMessages = [...messages, buildUiMessage("user", trimmed)];
    setMessages(nextMessages);
    setDraft("");
    setSubmitError("");
    setIsSubmitting(true);

    try {
      const response = await sendChatCompletion(accessToken, {
        model: selectedModel || undefined,
        answer_mode: selectedMode,
        object_type: selectedMode === "CHAT" ? undefined : selectedScope,
        include_citations: true,
        allow_web_fallback: selectedMode === "WEB_FALLBACK",
        messages: nextMessages.map((m) => ({ role: m.role, content: m.content })),
      });
      setSelectedModel((cur) => cur || response.model);
      setMessages([
        ...nextMessages,
        {
          ...buildUiMessage("assistant", response.reply),
          citations: response.citations,
          note: response.note,
        },
      ]);
    } catch (error) {
      setSubmitError(error instanceof Error ? error.message : "回复生成失败，请稍后重试。");
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await submitMessage(draft);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (!isSubmitting && draft.trim()) {
        void submitMessage(draft);
      }
    }
  }

  const promptSuggestions = PROMPT_SUGGESTIONS[selectedScope];

  return (
    <div className="lab-desk lab-chat-shell">
      <header className="lab-intro">
        <div>
          <h1>快问助手</h1>
          <p className="lab-subtitle">轻量探讨商业分析框架、财报指标口径或研究提纲；正式取证对比请使用「投研工作台」。</p>
        </div>
      </header>

      <section className="lab-card lab-chat-top">
        <div className="lab-segmented" role="group" aria-label="讨论领域">
          {CHAT_SCOPES.map((item) => (
            <button
              key={item.value}
              type="button"
              aria-pressed={item.value === selectedScope}
              onClick={() => setSelectedScope(item.value)}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="lab-chat-controls">
          <select
            aria-label="模型"
            value={selectedModel}
            onChange={(e) => setSelectedModel(e.target.value)}
            disabled={isSubmitting || isLoadingOptions}
          >
            {modelOptions.length === 0 ? (
              <option value="">{isLoadingOptions ? "加载中…" : "默认模型"}</option>
            ) : (
              modelOptions.map((item) => (
                <option key={item.value} value={item.value}>
                  {cleanModelLabel(item.display_name)}
                </option>
              ))
            )}
          </select>

          <select
            aria-label="回答模式"
            value={selectedMode}
            onChange={(e) => setSelectedMode(e.target.value as ChatAnswerMode)}
            disabled={isSubmitting || isLoadingOptions}
          >
            {modeOptions.length === 0 ? (
              <option value="AUTO">自动</option>
            ) : (
              modeOptions.map((item) => (
                <option key={item.code} value={item.code} disabled={!item.is_available}>
                  {item.label}
                </option>
              ))
            )}
          </select>
        </div>
      </section>

      <section className="lab-card lab-chat-board">
        {messages.length === 0 ? (
          <div className="lab-chat-empty">
            <span className="lab-kicker">Quick Advisory</span>
            <h2>想先聊哪方面的研究思路？</h2>
            <p>可直接输入商业问题，或点击下方任一灵感卡片快速填入。</p>
            <div className="lab-chat-suggestions">
              {promptSuggestions.map((item) => (
                <button key={item} type="button" onClick={() => setDraft(item)}>
                  {item}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="lab-chat-stream">
            {messages.map((message) => (
              <article
                key={message.id}
                className={`lab-chat-msg ${message.role === "user" ? "is-user" : "is-assistant"}`}
              >
                <div className="lab-chat-msg-head">{message.role === "user" ? "你" : "商智助手"}</div>
                {message.role === "assistant" ? (
                  <>
                    <MarkdownRenderer content={message.content} />
                    {message.citations && message.citations.length > 0 && (
                      <div className="lab-prompts" style={{ marginTop: 10 }}>
                        {message.citations.map((item) => (
                          <a
                            key={`${message.id}-${item.source_id}`}
                            className="lab-cov-pill is-high"
                            href={item.source_url || undefined}
                            target={item.source_url ? "_blank" : undefined}
                            rel={item.source_url ? "noreferrer" : undefined}
                          >
                            {item.source_id} · {item.title}
                          </a>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  <p>{message.content}</p>
                )}
              </article>
            ))}

            {isSubmitting && (
              <article className="lab-chat-msg is-assistant">
                <div className="lab-chat-msg-head">商智助手</div>
                <p>正在整理分析思路…</p>
              </article>
            )}
          </div>
        )}

        {submitError && <p className="lab-error">{submitError}</p>}

        <form className="lab-chat-composer" onSubmit={handleSubmit}>
          <textarea
            aria-label="输入咨询问题"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder="输入商业或指标相关问题（Enter 发送，Shift+Enter 换行）…"
            rows={3}
            disabled={isSubmitting}
          />
          <div className="lab-line">
            <small>提示：需要直连 SEC / A 股财报并生成可核验研报，请前往投研工作台。</small>
            <div className="lab-actions">
              <button
                type="button"
                className="lab-secondary"
                onClick={() => {
                  setMessages([]);
                  setSubmitError("");
                }}
                disabled={messages.length === 0 && !submitError}
              >
                清空记录
              </button>
              <button type="submit" className="lab-submit" disabled={!accessToken || !draft.trim() || isSubmitting}>
                {isSubmitting ? "发送中…" : "发送 ↑"}
              </button>
            </div>
          </div>
        </form>
      </section>
    </div>
  );
}
