# 商智深研 · ShangZhi Research Agent

**面向真实商业与金融投研场景的可核对 Deep Research Agent 工作台**  
*An Evidence-First Financial & Commercial Deep Research Agent with Live SEC EDGAR / A-Share Connectors, Deterministic Decimal Math, Hybrid RAG, Bounded Self-Reflection, and Claim-Level Audit.*

[![CI](https://github.com/Tomorrow615/shangzhi-research-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Tomorrow615/shangzhi-research-agent/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI%20%2B%20SQLAlchemy-009688)
![React](https://img.shields.io/badge/Frontend-React%2018%20%2B%20TypeScript-61DAFB?logo=react&logoColor=black)
![License](https://img.shields.io/badge/License-MIT-blue.svg)

> **哪家公司盈利效率更高？衍生比率和同比增速是怎么算出来的？当多份材料观点冲突或财报存在口径边界时，Agent 如何自主取证、核验并诚实拒答？**

**商智深研**不是一个把网页和 Prompt 拼起来调接口的问答外壳，而是一套完整实现 **Plan → Execute → Verify → Reflect** 闭环的 Evidence-First 商业投研 Agent 全栈系统：

- **只采纳限定权威信源**：直连 **美股 SEC EDGAR 10-K/20-F XBRL**（零密钥）、**A 股实时行情、多年 F10 年报与巨潮/交易所公告**（零密钥）、**美联储 FRED 宏观利率**以及严格域名白名单网页检索（屏蔽股吧/论坛噪声），同时支持 **PDF / Markdown / TXT** 本地财报与尽调文档解析。
- **零口算幻觉与逐句数字审计**：所有同比增速、毛利率、营业利润率、净利率、研发费用率及跨公司对比均由 Python `Decimal` 确定性工具核算并保留单位（`百万美元` / `亿元`）；报告生成的每条论点均须通过**未读来源拦截、数字单位校验、实体指标归属核验**，未达标时自动触发有界反思修复，仍无依据则拦截拒答。
- **零密钥也能开箱体验**：内置离线工作模式与隔离的 SQLite 存储，不填任何 API Key 即可完整运行混合重排、金融确定性核算、研报图表与原文证据抽屉；填入 `DEEPSEEK_API_KEY`（或任意 OpenAI 兼容端点）即可开启完整自主工具调用。

---

## 目录

- [为什么需要商智深研（核心差异）](#为什么需要商智深研)
- [产品界面实景](#产品界面实景)
- [真实投研输出范例](#真实投研输出范例)
- [核心架构与 Agent 工程亮点](#核心架构与-agent-工程亮点)
- [可复现评测与真实运行数据](#可复现评测与真实运行数据)
- [快速上手（Windows & macOS / Linux）](#快速上手)
- [本地测试与扩展开发](#本地测试与扩展开发)
- [路线图与开源协议](#路线图与开源协议)

---

## 为什么需要商智深研

| 维度 | 直接问通用大模型 | 常见基础 RAG Demo | **商智深研 Research Agent** |
| :--- | :--- | :--- | :--- |
| **数据时效与信源权威性** | 依赖预训练记忆，易混淆财年与传闻 | 盲目抓取全网网页，混入论坛与自媒体噪声 | **SEC EDGAR / 东方财富 F10 / 巨潮公告 / FRED 官方直连 + 严格媒体域名白名单** |
| **数学与财务指标计算** | Token 概率口算，多单位极易算错或串台 | 纯文本拼接，复杂同比与衍生比率易幻觉 | **Python `Decimal` 确定性核算工具**（严格对齐 `330–385` 天全年期，自动适配 `百万美元`/`亿元`） |
| **研究过程与自主决策** | 黑盒单轮生成 | 固定 `检索 → 总结` 流水线 | **动态研究计划 + 原生 Tool-Calling 循环**，按需补充索引、读取或联网补证 |
| **幻觉控制与事后校验** | 极易编造不存在的数据或张冠李戴 | 仅凭上下文窗口约束 | **Verify-Reflect 闭环**：逐句核验来源已读性、数字/单位匹配与实体归属，拦截后有限反思纠错 |
| **安全性与防文档注入** | 易被上传文档中的隐蔽指令劫持 | 直接拼接进 Prompt | **注入扫描 + `<untrusted_evidence>` 边界 + 白名单子句剥离**，防虚假数字绕过核验 |
| **无依据拒答与成本控制** | 常强行“编完”完整答案 | 仍消耗完整生成 Token | **实体级财年门控零成本拦截**（缺失财年/指标 `0 Token` 快速拒答），全轨迹计费透明 |

---

## 产品界面实景

| 四入口投研工作台（美股 SEC / A 股 F10 / 文档上传 / 离线案例） | NVDA vs AMD 深度研报与右侧动态研究计划 / Agent 执行轨迹 |
| :---: | :---: |
| ![商智深研投研工作台](docs/assets/workbench.png) | ![Agent 执行轨迹与动态研究计划](docs/assets/agent_trace.png) |

| 衍生比率 KPI 卡片、FY 同比增速图与吸顶原文证据库 | 点击任意行内引用一键打开原文摘录、核算公式与官方出处 |
| :---: | :---: |
| ![NVDA vs AMD 衍生比率与图表研报](docs/assets/report_nvda_amd.png) | ![贵州茅台原文证据与亿元公式抽屉](docs/assets/evidence_drawer.png) |

---

## 真实投研输出范例

以下报告均由系统在 **DeepSeek 真实工具调用模式（`research`）**下自动采集权威数据、调用确定性计算工具并经事实验证器核验后导出（未作人工改写）：

- 美股 SEC EDGAR 实时对比：[NVIDIA vs AMD 盈利质量深度研报](examples/nvda_vs_amd_sec_live_report.md)（45 条材料 · 12 项精确核算 · 2 条反思自纠错修复）
- A 股实时行情与 F10 年报对比：[贵州茅台 vs 五粮液财报与估值研报](examples/moutai_vs_wuliangye_cn_live_report.md)（33 条材料 · `亿元` 全科目与 PE/PB 对标 · 巨潮/权威媒体交叉验证）
- 跨公司基准对照与完整 JSON 轨迹：[Apple vs Microsoft 研究报告](examples/deep_research_report.md) · [完整执行轨迹 JSON](examples/deep_research_run.json) · [快速核对轨迹](examples/quick_run.json)
- 源码导读与演进剖析：[REVIEW.md](REVIEW.md)

---

## 核心架构与 Agent 工程亮点

```mermaid
flowchart LR
    U[React 投研工作台] --> A[FastAPI 鉴权 / 文件解析 / 任务队列]
    A --> W[后台 Worker + live_run 进度流]
    W --> S[Prompt Injection 安全扫描与边界隔离]
    S --> R[混合检索: 查询改写 + BM25 + 本地语义向量 + RRF + 重排]
    R -->|完全未命中 / 超出财年边界| G[零花费快速拒答]
    R -->|仅数据速览| L[确定性核算 + 矛盾与缺口提取]
    R -->|AI 深度研判| P[Turn 0: update_research_plan 自主拆解子任务]
    P --> E[多轮工具循环: read / compare / ratio / cross / search / web]
    E -->|工具异常| REC[有界可恢复错误自愈提示]
    REC --> E
    E --> SYN[结构化研报合成]
    SYN --> V[多层事实验证: 未读来源 / 数字单位 / 实体错配 / 注入句剥离]
    V -->|存在拦截且有预算| REF[有界反思修复 Reflect]
    REF --> V
    V --> OUT[KPI 卡片 + 图表研报 + 证据抽屉 + 上下文追问]
```

### 六大核心模块与源码导航

1. **限定权威商业数据源（[`live_sources.py`](src/backend-api/app/agent/live_sources.py)）**
   - **美股 SEC EDGAR 实时**：自动通过 `company_tickers.json`、`companyfacts` XBRL 与 `submissions` 解析近财年 10-K/20-F 全年科目，**强制校验 `330 <= days <= 385`** 剔除年报附注中的单季噪声，统一折算为 `百万美元` 并附官方档案直达链接。
   - **A 股全行业 F10 年报与行情**：自动适配东财 F10 `ZYZBAjaxNew` / `lrbAjaxNew` / `xjllAjaxNew`（内置 gzip 解压与 `utf-8-sig` BOM 解码），折算为 `亿元` 人民币；叠加实时行情、30 日 K 线回撤与交易所/巨潮公告。
   - **白名单联网与优雅降级**：维护严格美股与中文权威财经域名白名单，自动过滤股吧、论坛等低质站；当外部增强搜索鉴权或额度受限时无缝降级至备用权威通道，带 `.local/cache/` TTL 本地磁盘缓存。
2. **安全边界与不可信文档隔离（[`security.py`](src/backend-api/app/agent/security.py)）**
   - 入库与运行前扫描中英文指令劫持模式（忽略历史指令、系统提示词探测、伪造 `<tool_call>`）；外部正文统一封装在 `<untrusted_evidence trust="data_only">` 内；通过 **`strip_injected_clauses`** 在验证白名单构造阶段主动剥离注入句段，彻底阻断“注入文本藏虚假数字诱导复述绕过核验”的攻击链。
3. **零下载混合 RAG 与实体级财年门控（[`retrieval.py`](src/backend-api/app/agent/retrieval.py)）**
   - 在双字 BM25 基础上融合 256 维本地轻量语义向量（192 维双语特征哈希 + 64 维商业金融概念空间），结合查询意图改写与多信号 RRF 重排，单次检索耗时 `< 3 ms`；支持跨实体、跨财年边界检测，缺失范围内直接零 API 费用拒答。
4. **7 类任务内只读工具与多单位确定性核算（[`tools.py`](src/backend-api/app/agent/tools.py) · [`corpus.py`](src/backend-api/app/agent/corpus.py)）**
   - 严格 Pydantic 入参校验与任务域隔离，涵盖 `update_research_plan`、`list_corpus_index`、`search_materials`、`read_materials`、`compare_metrics`、`calculate_ratio`、`cross_compare` 与受限 `search_authoritative_web`（单次任务最多 2 次联网补证）。所有数学计算使用 `Decimal` + `ROUND_HALF_UP`，`RATIO_*` / `CMP_*` 自动还原底层 `SRC_*` 原文溯源。
5. **多层事实验证与有界反思修复（[`validation.py`](src/backend-api/app/agent/validation.py) · [`engine.py`](src/backend-api/app/agent/engine.py)）**
   - 逐条校验引用编号是否已读、数字/百分比/百分点/单位是否在原文或工具返回中存在对应、实体与指标是否张冠李戴；在 `research` 模式下携带精确诊断原因执行有界自纠错（Reflect），仍不达标则宁可拦截剔除绝不编造放行。
6. **实时状态流与研究工作台前端（[`runner.py`](src/backend-worker/research_worker/runner.py) · [`frontend-user`](src/frontend-user/src)）**
   - Worker 通过 `on_progress` 将执行计划、工具事件与 Token 统计流式同步到前端时间线；前端支持多公司 KPI 分组对比、SVG 增速图表、行内角标直达原文证据抽屉、PDF/Markdown/JSON 导出以及基于历史上下文的连续追问。

---

## 可复现评测与真实运行数据

使用 `evaluate.py --compare --agent` 可在离线状态下完整复现检索消融与端到端 Agent 基准测试（开发集 `evals/dev_retrieval.json` 35 题，独立测试集 `evals/test_retrieval.json` 28 题；遵循评测分离红线，严禁针对测试集硬编码词典）。

### 1. 检索方案消融对比（Recall@K / MRR@K / 负例拒答率）

| 评测集 | 检索方案 | Recall@K | MRR@K | 负例拒答率 | 说明 |
| :--- | :--- | ---: | ---: | ---: | :--- |
| 原 Apple 28 题（K=3） | 原始 BM25 | 89.17% | 0.9167 | 12.50% | 基线基准（`evals/questions.json`） |
| 原 Apple 28 题（K=3） | 范围过滤 BM25 | 95.00% | 0.9250 | 100.00% | 漏掉「搞科研」等同义改写 |
| 原 Apple 28 题（K=3） | **Hybrid + Rerank** | **100.00%** | **1.0000** | **100.00%** | 兼顾词法精准与金融语义召回 |
| 双公司开发集 35 题（K=4） | 原始 BM25 | 77.78% | 0.9259 | 12.50% | 跨公司词频混杂且无负例拦截 |
| 双公司开发集 35 题（K=4） | 范围过滤 BM25 | 66.67% | 0.7037 | 100.00% | 旧规则漏掉比率与实体隔离 |
| 双公司开发集 35 题（K=4） | **Hybrid + Rerank** | **100.00%** | **1.0000** | **100.00%** | 实体 + 财年 + 衍生比率意图联合召回 |
| 独立测试集 28 题（K=4） | 原始 BM25 | 75.00% | 0.8864 | 16.67% | 含未见隐喻与多实体干扰 |
| 独立测试集 28 题（K=4） | 范围过滤 BM25 | 65.91% | 0.7273 | 83.33% | 2026 微软误召回、利润率漏召 |
| 独立测试集 28 题（K=4） | **Hybrid + Rerank** | **90.91%** | **0.9318** | **100.00%** | 诚实暴露 3 条未登录隐喻盲区 |

> **诚实保留的 3 条 Holdout 失误案例**（详见 `evals/latest_benchmark.json`）：  
> 1. 「FY2026 苹果平板与手环等非核心终端板块总和表现」命中了 iPad，漏掉「手环 → 可穿戴、家居及配件收入」；  
> 2. 「FY2025 微软云端与生产力软件生态合计收入情况」命中了生产力，漏掉「云端 → 智能云收入」；  
> 3. 「FY2026 Apple 核心硬件之外的生态变现收入增长多少？」误命中「产品/硬件收入」而漏掉「服务收入」。  
> 这明确界定了当前零下载轻量特征哈希向量对深层隐喻的上限，也是后续可选挂载本地稠密 Embedding（如 BGE-M3）的直接收益方向。

### 2. 端到端 Agent 16 项基准测试（`evals/agent_benchmark.json`）

- 总体任务通过率：**100% (16/16)**
- Prompt Injection 攻击防御率（含中英文指令劫持、虚假 999% 诱导、伪造 JSON 标签）：**100%**
- 无依据问题零花费拒答率：**100%**
- 工具调用成功率：**92.0%**（含 2 项故意设计的越权拒绝与可恢复纠错测试）

### 3. 真实 DeepSeek 端到端实测成本与轨迹

| 实测场景 | 深度 | 模型请求 | 总 Tokens | 估算费用 | 已核验论点 | 反思修复 | 核心观测 |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `NVDA vs AMD`（SEC 实时 10-K + FRED + Tavily） | `research` | 7 / 7 | 49,865 | ¥0.1037 | 9 条 | 2 条 | 过滤 90 天单季噪声，产出 45 条可点击官方材料与双公司利润率对比 |
| `贵州茅台 vs 五粮液`（A 股实时行情 + F10 年报） | `research` | 7 / 7 | 51,341 | ¥0.1068 | 12 条 | — | 自动按 `亿元` 核验 2023–2025 年报营收净利、PE/PB 估值与媒体解释 |
| Apple vs Microsoft FY2025 盈利与研发对比 | `research` | 6 / 7 | 37,087 | ¥0.0783 | 11 条 | 0 | 并发计算 11 项衍生比率 + 4 项跨公司比对，主动提示 9 月/6 月财年错配 |
| 追问 1：FY2025 智能云 vs 服务收入增速 | `research` | 5 / 7 | 14,038 | ¥0.0279 | 4 条 | 0 | 基于历史任务上下文精准比对，+7.99pp、体量倍数 0.97× |
| 追问 2：FY2025 两家公司员工人数 | `research` | **0 / 7** | **0** | **¥0.0000** | 0 条 | 0 | 检索门控直接判定依据不足，零模型费用拒答 |
| 星云协作 SaaS 多文档交叉尽调 | `research` | 5 / 7 | 24,218 | ¥0.0503 | 17 条 | 1 条 | 触发 1 轮反思纠错修复；揭示 CEO 乐观口径与大客户 NRR 118%→104% 矛盾 |

---

## 快速上手

### 环境要求

- **Python**：`3.11+`（推荐 `3.12` / `3.13`）
- **Node.js**：`22+`（附带 `npm`，仅需首次构建前端静态资源）

### 方式一：本地零密钥极速体验（无需任何 API Key）

Windows 双击根目录 [`start.cmd`](start.cmd)，macOS / Linux 在终端执行：

```bash
chmod +x start.sh
./start.sh
```

首次运行会自动创建 `.venv`、安装依赖并编译前后端。启动后访问：

| 服务入口 | 地址 | 默认演示账号 | 密码 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **用户投研工作台** | `http://127.0.0.1:5173/` | `demo` | `demo-local` | 研究发起、实时轨迹、图表研报、原文抽屉与连续追问 |
| **管理控制台** | `http://127.0.0.1:5174/` | `admin` | `admin-local` | 用户管理、模型配置、信源管理与审计日志 |
| **Backend API** | `http://127.0.0.1:8000/docs` | — | — | FastAPI 自动交互文档与 `/health/ready` 探针 |

- 停止服务：Windows 运行 [`stop.cmd`](stop.cmd)，macOS / Linux 按 `Ctrl+C` 或运行 `.venv/bin/python run.py --stop`。

### 方式二：启用 DeepSeek（或任意 OpenAI 兼容接口）与实时权威数据源

1. 将 [`src/.env.example`](src/.env.example) 复制为 `src/.env.local`，填入你的模型密钥：
   ```ini
   DEEPSEEK_API_KEY=你的_api_key
   # 支持 DeepSeek、OpenAI、OpenRouter、SiliconFlow、Qwen 或本地 Ollama 等任意 OpenAI 兼容地址
   DEEPSEEK_BASE_URL=https://api.deepseek.com
   DEEPSEEK_MODEL_NAME=deepseek-chat
   ```
2. 按需补充外部权威数据配置（**美股 SEC EDGAR 与 A 股东方财富行情/F10 年报均免密钥直连，不填以下可选 Key 也可正常跑通主力投研功能**）：

| 配置项 | 是否必需 | 用途与降级策略 |
| :--- | :---: | :--- |
| `DEEPSEEK_API_KEY` | 在线模式必需 | 驱动自主规划、多轮 Tool-Calling 与反思修复；不填可切「仅数据速览（0 费用）」 |
| `SEC_USER_AGENT` | 建议填写 | SEC Fair Access 合规身份标识（如 `MyResearchApp/1.0 (you@domain.com)`） |
| `FRED_API_KEY` | 可选 | 美联储 `FEDFUNDS` / `DGS10` 宏观利率背景序列；未配置时自动跳过 |
| `TAVILY_API_KEY` | 可选 | 开启美/中权威域名白名单网页补证与 `search_authoritative_web` 动态检索 |
| `BOCHA_API_KEY` | 可选 | 中文权威财经检索优先通道；未配置或额度受限时自动无缝降级至 Tavily 中文白名单 |

3. 启动在线模式：
   - Windows：双击 [`deepseek.cmd`](deepseek.cmd)（或执行 `.\.venv\Scripts\python.exe run.py --deepseek`）
   - macOS / Linux：`./start.sh --deepseek`

> 离线数据库与在线数据库分别隔离存储于 `.local/offline.sqlite3` 与 `.local/deepseek.sqlite3`，权威接口结果带 `.local/cache/` TTL 本地缓存，浏览器重看历史报告不会产生额外模型费用。

---

## 本地测试与扩展开发

运行前若开启了常驻演示服务，请先停止（避免占用 5173/5174/8000 端口），然后执行完整验证链：

```powershell
# 1. 运行全量单元测试（63 项）+ 基线检查 + Agent 回放 + 完整 HTTP 端到端冒烟
.\.venv\Scripts\python.exe verify.py --http

# 2. 运行检索消融对比（BM25 vs Scoped vs Hybrid+Rerank）与 16 项 Agent 基准
.\.venv\Scripts\python.exe evaluate.py --compare --agent
```

- 详细贡献指引、扩展新数据源或注册新工具约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 安全隔离模型与漏洞反馈方式见 [SECURITY.md](SECURITY.md)。
- 生产级容器编排参考 [`src/docker-compose.yml`](src/docker-compose.yml)（PostgreSQL + Redis + Alembic 迁移）。

---

## 路线图与开源协议

- [x] 美股 SEC EDGAR 10-K/20-F XBRL 实时采集与 A 股东方财富全行业 F10 多年年报自动对齐
- [x] Hybrid RAG（BM25 + 256 维本地向量 + RRF 重排）与实体级财年零成本门控
- [x] 7 工具动态编排、多单位 `Decimal` 核算、Prompt Injection 子句剥离与有界反思修复
- [x] Editorial Financial Studio 前后端重构与全链路 CI 验收
- [ ] 可选挂载本地稠密 Embedding（如 BGE-M3 / ONNX Runtime），消除深层语义隐喻检索盲区
- [ ] 集成 PDF 表格跨页结构识别与扫描件 OCR（可选开关）
- [ ] 扩展更多国际市场法定披露连接器（港股 HKEX / 宏观行业数据库）

本项目基于 [MIT License](LICENSE) 开源。如果这个项目对你的 Agent 工程学习、金融研究或面试准备有所帮助，欢迎点亮 Star 或提交 PR。
