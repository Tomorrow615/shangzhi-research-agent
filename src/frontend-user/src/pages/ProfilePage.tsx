import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { formatDateTime } from "../lib/research";

export function ProfilePage() {
  const { session } = useAuth();

  return (
    <div className="lab-desk">
      <header className="lab-intro">
        <div>
          <h1>个人中心</h1>
          <p className="lab-subtitle">查看当前账号会话信息与常用工作台入口。</p>
        </div>
        <Link className="lab-submit" to="/workspace">
          返回投研工作台 →
        </Link>
      </header>

      <div className="lab-picker">
        <section className="lab-card">
          <span className="lab-kicker">Account</span>
          <h2 style={{ marginTop: 4 }}>账号信息</h2>
          <dl className="lab-kv-list">
            <div>
              <dt>用户名</dt>
              <dd>{session?.user.username || "—"}</dd>
            </div>
            <div>
              <dt>显示名称</dt>
              <dd>{session?.user.displayName || "—"}</dd>
            </div>
            <div>
              <dt>角色权限</dt>
              <dd>{session?.user.roles.join(" / ") || "—"}</dd>
            </div>
            <div>
              <dt>创建时间</dt>
              <dd>{formatDateTime(session?.createdAt || null)}</dd>
            </div>
          </dl>
        </section>

        <section className="lab-card" style={{ display: "grid", gap: 12, alignContent: "start" }}>
          <span className="lab-kicker">Shortcuts</span>
          <h2>快速前往</h2>
          <p style={{ fontSize: 13.5, color: "var(--lab-muted)" }}>
            前往投研工作台发起美股 SEC / A 股或自有文档深度分析，或在报告库复查历史核验记录。
          </p>
          <div className="lab-actions" style={{ flexWrap: "wrap", marginTop: 6 }}>
            <Link className="lab-submit" to="/workspace">
              投研工作台
            </Link>
            <Link className="lab-secondary" to="/tasks">
              研究报告库
            </Link>
            <Link className="lab-secondary" to="/chat">
              快问助手
            </Link>
          </div>
        </section>
      </div>
    </div>
  );
}
