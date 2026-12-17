import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { Brand } from "../components/UserShell";
import { useAuth } from "../context/AuthContext";
import { register } from "../lib/auth";

export function RegisterPage() {
  const navigate = useNavigate();
  const { authenticate, status } = useAuth();

  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalizedUsername = username.trim();
    const normalizedEmail = email.trim();
    const normalizedDisplayName = displayName.trim();

    if (normalizedUsername.length < 3) {
      setErrorMessage("用户名至少需要 3 个字符。");
      return;
    }
    if (normalizedEmail.length < 5) {
      setErrorMessage("请输入有效邮箱。");
      return;
    }
    if (password.length < 8) {
      setErrorMessage("密码至少需要 8 位。");
      return;
    }
    if (password !== confirmPassword) {
      setErrorMessage("两次输入的密码不一致。");
      return;
    }

    setIsSubmitting(true);
    setErrorMessage("");
    try {
      const payload = await register({
        username: normalizedUsername,
        email: normalizedEmail,
        password,
        displayName: normalizedDisplayName || undefined,
      });
      authenticate(payload);
      navigate("/workspace", { replace: true });
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "注册失败，请稍后重试。");
    } finally {
      setIsSubmitting(false);
    }
  }

  if (status === "checking") return <div className="lab-loading">正在检查会话…</div>;
  if (status === "authenticated") return <Navigate to="/workspace" replace />;

  return (
    <main className="lab-login">
      <section className="lab-welcome">
        <Brand />
        <div className="lab-welcome-body">
          <span className="lab-kicker">EVIDENCE-FIRST RESEARCH</span>
          <h1>
            开启您的
            <br />
            可核验投研工作台。
          </h1>
          <p>
            直连 SEC EDGAR、东方财富与美联储 FRED 官方数据源，自动计算衍生财务比率并保留每项结论的原始追溯路径。
          </p>
          <div className="lab-welcome-pills">
            <span>美股 SEC 10-K 实时解析</span>
            <span>A 股多年年报与行情</span>
            <span>逐句数字与引用核验</span>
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
          <span className="lab-kicker">CREATE ACCOUNT</span>
          <h2>注册账号</h2>
          <p>创建账号后即可保存您的调研任务、自上传文档与追问记录。</p>
        </div>

        <form onSubmit={handleSubmit}>
          <label>
            用户名
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="至少 3 个字符"
              autoComplete="username"
              required
            />
          </label>
          <label>
            显示名称
            <input
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              placeholder="如：研究分析师（可选）"
            />
          </label>
          <label>
            邮箱
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@company.com"
              autoComplete="email"
              required
            />
          </label>
          <label>
            密码
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="至少 8 位密码"
              autoComplete="new-password"
              required
            />
          </label>
          <label>
            确认密码
            <input
              type="password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="再次输入密码"
              autoComplete="new-password"
              required
            />
          </label>
          {errorMessage && (
            <p className="lab-error" role="alert">
              {errorMessage}
            </p>
          )}
          <button className="lab-submit" disabled={isSubmitting}>
            {isSubmitting ? "注册中…" : "创建账号并进入 →"}
          </button>
          <Link to="/login">已有账号？返回登录</Link>
        </form>
      </section>
    </main>
  );
}
