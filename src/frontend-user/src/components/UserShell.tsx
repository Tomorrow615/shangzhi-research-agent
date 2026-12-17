import { Link, NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

export function Brand() {
  return (
    <span className="lab-brand">
      <svg width="32" height="32" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <rect width="36" height="36" rx="10" fill="#0a5c4f" />
        <path d="M8 26V16M15 26V11M22 26V19M29 26V9" stroke="#b9ebd2" strokeWidth="2.8" strokeLinecap="round" />
        <path d="M6 20L15 14L22 17L30 9.5" stroke="#ffffff" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span>
        商智深研
        <small className="lab-brand-sub">Financial Research</small>
      </span>
    </span>
  );
}

const navigation = [
  ["/workspace", "投研工作台"],
  ["/tasks", "研究报告库"],
  ["/chat", "快问助手"],
];

export function UserShell() {
  const { session, clearSession } = useAuth();
  const name = session?.user.displayName || session?.user.username || "用户";
  return (
    <div className="lab-site">
      <header className="lab-header">
        <div className="lab-bar">
          <Link to="/workspace">
            <Brand />
          </Link>
          <nav aria-label="用户端导航">
            {navigation.map(([url, label]) => (
              <NavLink key={url} to={url}>
                {label}
              </NavLink>
            ))}
          </nav>
          <div className="lab-account">
            <Link to="/profile" className="lab-user-pill">
              <span>{name[0]}</span>
              <b>{name}</b>
            </Link>
            <button type="button" className="lab-logout-btn" onClick={clearSession}>
              退出
            </button>
          </div>
        </div>
      </header>
      <main className="lab-main">
        <Outlet />
      </main>
    </div>
  );
}
