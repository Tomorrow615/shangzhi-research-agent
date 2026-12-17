import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import {
  deleteResearchTask,
  formatDateTime,
  formatObjectType,
  formatTaskStatus,
  listResearchTasks,
  OBJECT_TYPE_OPTIONS,
  type ObjectType,
  type ResearchTaskSummary,
  type TaskStatus,
} from "../lib/research";

function truncateText(value: string | null, maxLength = 120): string {
  if (!value) return "任务已创建，等待研究结果摘要沉淀。";
  const cleaned = value.replace(/\s*\[((?:SRC|WEB)_\d+)\]/g, "").replace(/\s{2,}/g, " ").trim();
  return cleaned.length <= maxLength ? cleaned : `${cleaned.slice(0, maxLength)}…`;
}

type StatusBucket = "" | "COMPLETED" | "RUNNING" | "FAILED";

export function TasksPage() {
  const { session } = useAuth();
  const accessToken = session?.accessToken ?? null;

  const [objectType, setObjectType] = useState<ObjectType | "">("");
  const [bucket, setBucket] = useState<StatusBucket>("");
  const [keyword, setKeyword] = useState("");
  const [tasks, setTasks] = useState<ResearchTaskSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [errorMessage, setErrorMessage] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);

  async function loadTasks(opts: { objectType?: ObjectType | ""; status?: TaskStatus | ""; keyword?: string } = {}) {
    if (!accessToken) return;
    setIsLoading(true);
    setErrorMessage("");
    try {
      const response = await listResearchTasks(accessToken, {
        limit: 50,
        offset: 0,
        objectType: opts.objectType,
        status: opts.status,
        keyword: opts.keyword,
      });
      setTasks(response.items);
      setTotal(response.total);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "任务列表加载失败。");
    } finally {
      setIsLoading(false);
    }
  }

  useEffect(() => {
    void loadTasks();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessToken]);

  async function handleDelete(taskId: number) {
    if (!accessToken) return;
    setDeletingId(taskId);
    setErrorMessage("");
    try {
      await deleteResearchTask(accessToken, taskId);
      setTasks((old) => old.filter((item) => item.id !== taskId));
      setTotal((n) => Math.max(0, n - 1));
      setConfirmDeleteId(null);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "删除任务失败。");
    } finally {
      setDeletingId(null);
    }
  }

  const counts = useMemo(() => {
    const completed = tasks.filter((t) => t.status === "COMPLETED").length;
    const running = tasks.filter((t) =>
      ["CREATED", "QUEUED", "COLLECTING", "PROCESSING", "ANALYZING", "REPORTING"].includes(t.status),
    ).length;
    const failed = tasks.filter((t) => t.status === "FAILED").length;
    return { all: total, completed, running, failed };
  }, [tasks, total]);

  const filteredTasks = useMemo(() => {
    const kw = keyword.trim().toLowerCase();
    return tasks.filter((t) => {
      if (objectType && t.object_type !== objectType) return false;
      if (bucket === "COMPLETED" && t.status !== "COMPLETED") return false;
      if (bucket === "FAILED" && t.status !== "FAILED") return false;
      if (
        bucket === "RUNNING" &&
        !["CREATED", "QUEUED", "COLLECTING", "PROCESSING", "ANALYZING", "REPORTING"].includes(t.status)
      ) {
        return false;
      }
      if (kw) {
        const hay = `${t.task_title} ${t.object_name} ${t.research_goal ?? ""} ${t.result_summary ?? ""}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [tasks, objectType, bucket, keyword]);

  return (
    <div className="lab-desk">
      <header className="lab-intro">
        <div>
          <h1>研究报告库</h1>
          <p className="lab-subtitle">归档历次商业调研报告，随时复查计算公式、官方来源与追问记录。</p>
        </div>
        <Link className="lab-submit" to="/workspace">
          ＋ 发起新调研
        </Link>
      </header>

      <section className="lab-card lab-archive-toolbar">
        <div className="lab-filter-pills" role="group" aria-label="按状态筛选">
          {(
            [
              ["", `全部 (${counts.all})`],
              ["COMPLETED", `已完成 (${counts.completed})`],
              ["RUNNING", `进行中 (${counts.running})`],
              ["FAILED", `失败 (${counts.failed})`],
            ] as Array<[StatusBucket, string]>
          ).map(([val, label]) => (
            <button
              key={label}
              type="button"
              aria-pressed={bucket === val}
              onClick={() => setBucket(val)}
            >
              {label}
            </button>
          ))}
        </div>

        <div className="lab-archive-search">
          <select
            aria-label="研究对象类型"
            value={objectType}
            onChange={(e) => setObjectType(e.target.value as ObjectType | "")}
          >
            <option value="">全部类型</option>
            {OBJECT_TYPE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <input
            aria-label="关键词筛选"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
            placeholder="搜索公司代码、标题或摘要…"
          />
          {(keyword || objectType || bucket) && (
            <button
              type="button"
              className="lab-link"
              style={{ flex: "none" }}
              onClick={() => {
                setKeyword("");
                setObjectType("");
                setBucket("");
              }}
            >
              重置
            </button>
          )}
        </div>
      </section>

      {errorMessage && <p className="lab-error">{errorMessage}</p>}

      {filteredTasks.length === 0 && !isLoading ? (
        <section className="lab-card lab-empty-state">
          <h3>暂无匹配的调研报告</h3>
          <p>调整上方筛选条件，或前往投研工作台发起一次新的公司/行业调研。</p>
          <Link className="lab-submit" to="/workspace">
            前往投研工作台 →
          </Link>
        </section>
      ) : (
        <section className="lab-task-grid">
          {filteredTasks.map((task) => (
            <article key={task.id} className="lab-card lab-task-card">
              <div className="lab-line">
                <span className="lab-kicker">{task.task_no}</span>
                <span className={`lab-tag ${task.status === "FAILED" ? "lab-tag-danger" : ""}`}>
                  {formatTaskStatus(task.status)} · {task.progress_percent}%
                </span>
              </div>
              <h2>
                <Link to={`/tasks/${task.id}`}>{task.task_title}</Link>
              </h2>
              <p className="lab-task-summary">{truncateText(task.result_summary || task.research_goal)}</p>

              <div className="lab-task-meta">
                <span>
                  {formatObjectType(task.object_type)} · {task.object_name}
                </span>
                <span>{formatDateTime(task.created_at)}</span>
              </div>

              <div className="lab-line lab-task-actions">
                <Link className="lab-submit lab-task-open" to={`/tasks/${task.id}`}>
                  查看报告 →
                </Link>
                {confirmDeleteId === task.id ? (
                  <div className="lab-line" style={{ gap: 8 }}>
                    <button
                      type="button"
                      className="lab-danger-btn"
                      disabled={deletingId === task.id}
                      onClick={() => void handleDelete(task.id)}
                    >
                      {deletingId === task.id ? "删除中…" : "确认删除"}
                    </button>
                    <button
                      type="button"
                      className="lab-link"
                      onClick={() => setConfirmDeleteId(null)}
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="lab-delete-ghost"
                    onClick={() => setConfirmDeleteId(task.id)}
                  >
                    删除
                  </button>
                )}
              </div>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
