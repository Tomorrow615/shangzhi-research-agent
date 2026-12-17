# 贡献指南 · Contributing Guide

欢迎为 **商智深研（ShangZhi Research Agent）** 贡献代码、权威数据源连接器、前端体验优化或独立评测用例！为保证项目工程质量与评测可信度，请在提交 PR 前阅读并遵守以下约定。

---

## 1. 本地开发环境搭建

- **基础依赖**：Python `3.11+`、Node.js `22+`（附带 npm）。
- **一键初始化**（创建 `.venv`、安装后端依赖并构建用户端与管理端前端）：
  ```powershell
  # Windows
  python run.py --setup

  # macOS / Linux
  python3 run.py --setup
  ```
- **开发模式启动**：
  - 零密钥离线模式：`start.cmd`（Windows）或 `./start.sh`（macOS / Linux）
  - 在线模式（DeepSeek / OpenAI 兼容模型）：复制 `src/.env.example` 为 `src/.env.local` 并填入 `DEEPSEEK_API_KEY`，再执行 `deepseek.cmd` 或 `./start.sh --deepseek`。

---

## 2. 必过验收命令

提交代码前，请确保以下三项校验全部通过（CI 工作流会自动执行前两项）：

```powershell
# 1. 全量单元测试（63 项）+ 基线检查 + Agent 回放 + 完整 HTTP 端到端冒烟
.\.venv\Scripts\python.exe verify.py --http

# 2. 检索消融对比（BM25 vs Scoped vs Hybrid+Rerank）与 16 项端到端 Agent 基准
.\.venv\Scripts\python.exe evaluate.py --compare --agent

# 3. 若修改了前端代码，请重新构建并确保 TypeScript 零报错
cd src\frontend-user; npm run build
cd ..\frontend-admin; npm run build
```

> 运行 `verify.py --http` 前请先停止常驻演示服务（`stop.cmd` 或 `python run.py --stop`），避免 5173/5174/8000 端口冲突。

---

## 3. 扩展开发指引

### 接入新的官方/商业数据源

1. 在 `src/backend-api/app/agent/live_sources.py` 中实现数据源采集与标准化函数，所有原始文本与数值必须带明确出处（`source_name`、`source_url`、`unit`、`period`）。
2. 为避免污染静态财报对比或触发幻觉，请优先把财务指标统一折算为标准单位（如 `百万美元` 或 `亿元`），并使用 `Decimal` 进行解析。
3. 使用 `cache_get` / `cache_set` 为外部 API 添加本地 TTL 缓存，并在发生鉴权/限流错误时提供优雅降级，不可影响离线测试运行。
4. 在 `src/backend-api/tests/test_live_sources_and_agent.py` 中补充离线 Mock 单元测试（使用伪响应测试解析与异常分支，禁止依赖公网在 CI 中跑通）。

### 注册新的 Agent 工具

1. 所有 Agent 工具均须遵循**任务内只读隔离**与**严格 Pydantic 参数校验**原则，定义在 `src/backend-api/app/agent/tools.py`。
2. 涉及网页或外部非结构化正文返回的，必须经过 `scan_untrusted_text` 与 `strip_injected_clauses` 清洗，并包裹在 `<untrusted_evidence trust="data_only">` 中再送入模型上下文。
3. 任何可由确定性程序计算的金融公式，禁止交给 LLM 自由生成数字，应封装为确定性工具并保留底层 `SRC_*` 溯源映射。

---

## 4. 评测集与诚实性红线

- 本仓库将开发集（`evals/dev_retrieval.json`）与独立测试集（`evals/test_retrieval.json`）严格分离。
- **严禁针对 `evals/test_retrieval.json` 中的具体问题或实体硬编码同义词词典、特判规则或答案**。检索模块只能针对通用商业金融语义与公开规则进行优化，保持真实指标（包含已知失误案例）以便持续演进。

---

## 5. 代码与提交规范

- **安全边界**：绝不将 `src/.env.local`、`.local/*.sqlite3`、个人调试笔记或任何真实 API Key / Token 提交到 Git 仓库。
- **Commit 风格**：推荐使用 Conventional Commits（如 `feat:`、`fix:`、`docs:`、`test:`、`refactor:`）。
