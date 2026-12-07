# AuditSage 项目介绍

> 状态：V1 + 第一包（issues 01–05）已实现（2026-12-07）。
> 相关文档：[架构](./architecture.md) · [Agent 工作流](./agent-workflow.md) · [领域模型](./domain-model.md) · [UI 规格](./ui-spec.md) · [验收剧本](./acceptance.md) · [运行手册](./runbook.md) · [术语表](../GLOSSARY.md)

## 1. 项目定位与能力边界

AuditSage 是一个本机运行、私有模型的审计工作底稿辅助原型，用于学习与验证「Agent 工作流 + RAG + MCP 工具 + 确定性复核」的闭环，不是生产系统。所有客户、金额、准则引用均为本地合成数据或公开准则摘录。

| 能力 | 状态 |
|---|---|
| 准则问答（简单任务）：9 部准则 + 方法语料的检索，带条款级引用的提示单草稿 | 已实现 |
| 银行函证（复杂任务）：计划确认 → 发函 mock → 回函勾稽 → 差异重试/升级人工 | 已实现 |
| 固定资产盘点与折旧摊销（复杂任务）：台账重算、政策比对、非可重试发现直接转人工 | 已实现（第一包新增） |
| 一条消息含多个任务：自动拆成多个专员程序顺序执行 | 已实现 |
| 应收应付函证、银行对账专员 | 占位（issues 06–07） |
| 底稿复核引擎、底稿 API/UI | 规划中（issues 08–11） |
| 无依据守卫：准则库查不到时明确拒答，不编造条款 | 已实现 |

## 2. 技术栈

- 后端：Python 3.11、FastAPI + uvicorn、Pydantic 2、SQLite（aiosqlite，业务库 + LangGraph checkpointer）
- 编排：LangGraph 1.x（状态图 + interrupt 人工确认 + SQLite checkpoint 断点续跑）
- 工具层：MCP Python SDK，三个 stdio 子进程 server（银行 mock、通用函证 mock、ERP Excel 读取），不监听端口
- 模型：本机 Ollama，`qwen3:14b` 主选 / `qwen3:8b` 降级；模型缺失时自动回退到确定性规则分类；测试使用 fake LLM
- 检索：SQLite 上的 BM25 + 中文字符 n-gram + 本地 hash 向量混合检索（阈值 0.16），不依赖 BGE/LanceDB（`app/rag/retriever.py`）
- 前端：React 18 + Vite 6 单页应用（`frontend/src/App.jsx`）
- 导出：openpyxl 生成 7 章节 Excel 提示单 + JSON 快照；文件夹选择走本机 tkinter 原生对话框
- 文档解析：pypdf / openpyxl / python-docx / csv，支持文本型 PDF、XLSX、CSV、DOCX
- 离线约束：运行时只访问 `127.0.0.1` 上的 FastAPI 与 Ollama，MCP 走 stdio，无外网出站、无遥测

## 3. 总体流程

### 3.1 简单任务

示例输入「银行函证应覆盖哪些账户？审计工作底稿需要记录什么？」：

```text
receive_report → classify_intent(simple) → retrieve_standards → review_simple → summarize
```

产出带准则引用的提示单草稿，确认后可导出 Excel。准则库无依据时（如「水风险」）返回「准则库中未找到依据」，引用为空。

### 3.2 复杂任务

示例输入「对华信精密 2025 年度实施银行函证程序。」：

```text
classify_intent(complex) → decompose_task → await_plan_confirmation（人工确认/编辑/取消计划）
  → dispatch → 对每个程序: retrieve_standards → run_procedure（专员调用 MCP 工具）
              → review_procedure（确定性复核）→ advance_procedure
  → aggregate → cross_foot → review_task → summarize
```

关键规则（`app/agents/nodes.py`）：

- 计划为空会报「计划没有可执行的程序」，任务停在 `awaiting_plan_confirmation`，可通过 JSON 编辑计划。
- 重试：仅当全部阻断性发现可重试且重试次数 < 2 才自动重试，否则进入 `awaiting_human`；人工可「重跑」或「填写说明后接受差异」。
- 银行函证：建行 50,000.00 差异第 1 次复核失败 → 自动重试 1 次解释为「银行已扣贷款利息、企业未入账」→ 通过；持久差异场景重试 2 次后转人工。
- 固定资产：折旧重算差 12,000 等发现属于不可重试，0 次自动重试直接转人工（数据错误无法靠重跑修复）。
- 意图路由（`app/llm.py`）：复杂任务必须同时命中业务标记（如 实施银行函证/固定资产/折旧/摊销）+ 动作标记（实施/执行/开展/完成），规则与 LLM 结果互相校验；简单问题的已知话题置信度 0.93，否则 0.55。

## 4. 代码目录与脚本职责

### 4.1 app/ 后端核心

| 路径 | 职责 |
|---|---|
| `app/main.py` | FastAPI 全部路由：任务、计划/人工决策、提示单 CRUD/确认/驳回/导出、资料上传/批量移除/重新解析、mock 重置、原生文件夹选择、SSE 事件流、SPA 静态托管 |
| `app/config.py` | Settings：数据目录、Ollama 地址、模型名、fake/ollama 模式、目录结构（`ensure_dirs`） |
| `app/db.py` | SQLite 封装、建表/迁移、只追加审计事件 |
| `app/llm.py` | Ollama 客户端、fake LLM、意图路由规则、专员模板、计划校验规则 |
| `app/agents/graph.py` | LangGraph 状态图装配、条件路由、SQLite checkpointer |
| `app/agents/nodes.py` | 全部节点实现：分类、拆解、计划确认 interrupt、调度、复核、人工门、汇总 |
| `app/agents/state.py` | 任务状态 TypedDict 定义 |
| `app/services/bootstrap.py` | 启动时播种准则、项目、资料（缺了才补，从不覆盖用户修改） |
| `app/services/seed_data.py` | 生成 19 份合成资料（PDF/XLSX/CSV/DOCX）与台账数据，固定随机种子 |
| `app/services/documents.py` | 上传、解析、按文件名推断科目类别 |
| `app/services/datasets.py` | 数据集规格（列定义/校验/规范化），供 MCP Excel 读取 |
| `app/services/templates.py` | 生成带表头样式的 Excel/CSV 模板 |
| `app/services/prompt_sheets.py` | 7 章节提示单生成；Excel 导出（三工作表：提示单/准则引用/发现与待补），校验目标目录必须是存在的绝对路径 |
| `app/services/task_runner.py` | 后台任务启动与恢复（异步执行图、按 task 加锁） |
| `app/specialists/` | 专员注册表：`fixed_assets`、`bank_confirmation` 已实现；`ar_ap_confirmation`、`bank_reconciliation` 为占位 |
| `app/mcp_servers/` | `bank_mock`（银行回函 mock，含差异/工具错误/持久差异开关）、`confirmations`（通用函证五场景）、`erp_excel`（从 documents 目录读数据集） |
| `app/mcp_client.py` | MCP stdio 客户端与 mock 重置封装 |
| `app/rag/corpus.py` / `app/rag/retriever.py` | 准则语料（CSA-1312/1131/1301/1221/1211/1314/1323/1141 + 方法）与混合检索器 |

### 4.2 frontend/

单页 UI 五步流程：资料上传 → 最近任务 → 计划确认 → 执行/人工决策 → 提示单编辑确认导出。

- 「全部移除」只删数据库记录，不删磁盘文件；重启后按 manifest 重新播种。
- 「导出 Excel」点击后必弹系统文件夹选择框，取消即中止导出；上次选择的目录会作为下次弹窗的起始位置。

### 4.3 scripts/

目前仅 `scripts/reset_demo.py`：删除 `AUDITSAGE_DATA_DIR`（默认 `data/`）重建演示环境，需 `--yes`，拒绝根目录，Windows 上文件被占用时提示先停服务。细粒度重置（只重置银行 mock/函证场景）通过 `/api/mock/reset` 接口完成，不需要脚本。

### 4.4 tests/

40 个用例，全部用 fake LLM + 临时数据目录，不依赖 Ollama：

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `tests/test_acceptance.py` | 7 | 简单任务、复杂任务重试、持久差异人工升级、无依据守卫、导出到指定/非法目录 |
| `tests/test_procedure_loop.py` | 5 | 计划校验、程序循环、多专员 |
| `tests/test_fixed_assets.py` | 11 | 固定资产重算、政策比对、不可重试发现 |
| `tests/test_confirmations_mcp.py` | 8 | 通用函证 mock 五场景 |
| `tests/test_datasets.py` | 7 | 数据集规格校验 |
| `tests/test_schema_migration.py` | 2 | 旧库迁移 |

## 5. 文档地图

| 文档 | 用途 |
|---|---|
| `README.md` | 快速开始、验收路径、测试、重置 |
| `docs/project-intro.md` | 本文：项目介绍与目录/文档导航 |
| `docs/architecture.md` | 系统分层、组件职责、数据流、设计目标与实现差异（§11） |
| `docs/agent-workflow.md` | LangGraph 状态机设计稿：节点、路由、人工门语义 |
| `docs/domain-model.md` | 审计域数据模型：项目/任务/程序/发现/底稿（§9 为第一包扩展） |
| `docs/ui-spec.md` | 单页 UI 五步操作流程规格，含「全部移除」与导出文件夹选择 |
| `docs/acceptance.md` | 验收剧本与黄金用例（输入 → 预期状态/结果） |
| `docs/synthetic-data-and-standards.md` | 虚拟被审计单位华信精密、19 份资料清单、准则库条款覆盖 |
| `docs/runbook.md` | 运行手册 + §12「问题模板与场景速查」：可直接复制的问题模板、mock 重置命令、固定资产修正数据 |
| `GLOSSARY.md` | 领域术语表（无实现细节） |
| `docs/adr/` | 7 个架构决策：本机私有模型、FastAPI+LangGraph 本地栈、确定性复核门、MCP stdio 独立进程、条款级策展语料、程序级底稿/数字只读、专员注册表与程序循环 |
| `docs/agents/` | 给工程 Skill 用的约定：issue 在 `.scratch/`，域文档消费方式 |
| `.scratch/annual-audit-package-1/` | 第一包 11 个 issue：01–05 已完成，06–11 待做 |

## 6. 数据目录与运行

- 默认数据目录 `data/`；可用 `AUDITSAGE_DATA_DIR` 指向隔离目录（例如验证实例使用 `data-audit-pkg1/` 跑在 8001 端口）。
- 首次启动自动生成合成资料、准则语料、SQLite 数据库和 mock 状态；seeding 只补缺失文件，从不覆盖用户修改。
- 重置演示数据：停服后 `python scripts/reset_demo.py --yes`。
- 只重置 mock：UI 的「重置 mock」或 `POST /api/mock/reset`（可带 `force_persistent_difference`、`force_tool_error`、`confirmations_scenario` 参数）。

## 7. 已知限制与路线图

- 尚未实现：应收应付、银行对账专员（issues 06–07）；底稿复核引擎（08）、底稿 API/导出（09）、UI 底稿（10）、第一包验收与手册更新（11）。
- 复核仍是确定性规则，LLM 复核 / BGE 重排 / LanceDB 是后续升级项。
- 不做 OCR；单页 UI 只展示当前项目；不含登录、权限、多租户、生产部署或正式归档。
