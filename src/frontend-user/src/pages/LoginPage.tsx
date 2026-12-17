import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { login } from "../lib/auth";
import { requestJson } from "../lib/api";
import { Brand } from "../components/UserShell";

export function LoginPage() {
  const navigate = useNavigate();
  const { state } = useLocation();
  const { authenticate, status } = useAuth();
  const [account, setAccount] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [env, setEnv] = useState("");
  const target = typeof state?.from === "string" && /^\/(?!\/)/.test(state.from) ? state.from : "/workspace";

  useEffect(() => {
    requestJson<{ environment: string }>("/health/live")
      .then((r) => setEnv(r.environment))
      .catch(() => setError("本地 API 未连接，请先启动服务。"));
  }, []);

  async function signIn(demo = false) {
    setBusy(true);
    setError("");
    try {
      authenticate(
        await login(demo ? { account: "demo", password: "demo-local" } : { account: account.trim(), password }),
      );
      navigate(target, { replace: true });
    } catch {
      setError("登录失败，请检查账号、密码和本地服务。");
    } finally {
      setBusy(false);
    }
  }

  if (status === "authenticated") return <Navigate to={target} replace />;
  if (status === "checking") return <div className="lab-loading">正在检查会话…</div>;

  return (
    <main className="lab-login">
      <section className="lab-welcome">
        <Brand />
        <div className="lab-welcome-body">
          <span className="lab-kicker">EVIDENCE-FIRST RESEARCH AGENT</span>
          <h1>
            让每个商业结论
            <br />
            都有据可核。
          </h1>
          <p>
            直连 SEC EDGAR、东方财富、巨潮公告与美联储 FRED 等官方信源：自主规划调研步骤、精确核算财报指标、
            交叉核验每项结论，并沿引用一键回溯至官方文件与原文页码。
          </p>
          <div className="lab-welcome-pills">
            <span>SEC & A股官方实时数据</span>
            <span>限定权威域名白名单</span>
            <span>精确财务指标与比率核算</span>
            <span>逐条结论引用回溯</span>
          </div>
        </div>
        <svg aria-hidden="true" viewBox="0 0 600 240" preserveAspectRatio="none">
          {Array.from({ length: 21 }, (_, i) => (
            <path
              key={i}
              fill="none"
              stroke="currentColor"
              strokeOpacity={0.18 + i * 0.02}
              d={`M-15 ${75 + i * 7} Q 108 ${10 + i * 13} 210 ${85 + i * 6} T 412 ${80 + i * 3} T 650 ${20 + i * 10}`}
            />
          ))}
        </svg>
      </section>

      <section className="lab-signin">
        <div className="lab-signin-head">
          <span className="lab-kicker">WORKSPACE ACCESS</span>
          <h2>登录研究工作台</h2>
          <p>
            {env === "deepseek"
              ? "当前已连接 DeepSeek 在线工具引擎，同时支持零费用本地检索。"
              : env === "offline"
                ? "当前为本机离线检索模式，无需 API 密钥即可体验完整研究流程。"
                : "连接中…"}
          </p>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void signIn();
          }}
        >
          <label>
            账号
            <input
              placeholder="用户名或邮箱"
              value={account}
              onChange={(e) => setAccount(e.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            密码
            <input
              type="password"
              placeholder="输入密码"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {error && (
            <p className="lab-error" role="alert">
              {error}
            </p>
          )}
          <button className="lab-submit" disabled={busy}>
            {busy ? "登录中…" : "登录工作台"}
          </button>
          {["deepseek", "offline"].includes(env) && (
            <button
              type="button"
              className="lab-secondary"
              disabled={busy}
              onClick={() => void signIn(true)}
            >
              使用本地演示账号进入（demo）
            </button>
          )}
          <Link to="/register">注册新账号</Link>
        </form>
      </section>
    </main>
  );
}
