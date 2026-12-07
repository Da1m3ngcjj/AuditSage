# AuditSage 架构

> 状态：V1 已实现（2026-12-05）。设计目标与实现差异见 §11。
> 相关文档：[领域模型](./domain-model.md) · [Agent 工作流](./agent-workflow.md) · [合成数据与准则库](./synthetic-data-and-standards.md) · [验收剧本](./acceptance.md) · [UI 规格](./ui-spec.md) · [运行手册](./runbook.md) · [术语表](../GLOSSARY.md)

## 1. 目标与边界

AuditSage 是一个单审计师、本机运行、私有模型的审计工作底稿辅助系统。审计师上传一套「复合报告」资料，系统完成意图识别、准则检索、专项审计程序、复核勾稽，最终产出一份可确认、可编辑、可导出的「审计工作底稿提示单」。

V1 只实现两条链路：

| 链路 | 触发 | 范围 |
| --- | --- | --- |
| 简单任务 | 准则查询类问题 | 主Agent 直接检索**长期记忆**，生成提示单草稿，经**审核Agent**复核 |
| 复杂任务 | 银行函证 | 任务分发引擎 → 银行函证专员（MCP mock）→ 结果汇总 → 交叉勾稽 → 审核 → 提示单 |

明确不做：生产级权限/多租户、真实银行或工商 API、扫描件 OCR、存货盘点与关联方排查的实现、正式审计归档。

## 2. 系统上下文

```mermaid
flowchart LR
  U[审计师] --> UI[本地 Web UI]
  UI --> API[FastAPI]
  API --> G[LangGraph 编排器]
  G --> M[主Agent]
  G --> R[审核Agent]
  G --> D[任务分发引擎]
  D --> B[银行函证专员]
  M --> L[长期记忆 / RAG]
  R --> L
  L --> V[(SQLite 准则语料)]
  L --> O[Ollama Qwen3-14B]
  B --> MB[MCP Server: 银行函证 Mock]
  B --> ME[MCP Server: 本地 ERP/Excel]
  MB --> F[(fixtures)]
  ME --> FS[(合成数据文件)]
  G --> S[(SQLite)]
  API --> S
  API --> O
  R --> K[确定性审核规则]
```

## 3. 运行时与部署

单机、三段进程：

1. `uvicorn` 启动 FastAPI，生产模式下同时托管 React 构建产物；开发模式下 Vite 代理到 FastAPI。
2. Ollama 作为本机模型服务，FastAPI 通过 OpenAI-compatible 接口调用。
3. MCP Server 以 stdio 子进程方式由 MCP Client 拉起，不监听公网端口。

| 组件 | 技术 | 进程 | 职责 |
| --- | --- | --- | --- |
| Web UI | React + Vite | 浏览器 | 单页流程、运行日志、审核结果、提示单编辑与导出 |
| API | Python 3.11 + FastAPI | 本机 | 上传、解析、任务编排、SSE、导出 |
| 编排器 | LangGraph | 本机 | 状态机、人工中断、重试、检查点 |
| 模型 | Ollama + Qwen3-14B | 本机服务 | 意图识别、复核、汇总、起草 |
| 长期记忆 | SQLite + BM25/字符 n-gram/hash 向量 | 本机 | 准则检索、引用 |
| MCP Client | MCP Python SDK | 本机 | 工具发现与调用 |
| MCP Server | Python + stdio | 子进程 | 银行函证 mock、本地 ERP/Excel 读取 |
| 业务库 | SQLite | 本机 | 项目、任务、运行、发现、提示单、审计轨迹 |
| 文件库 | 本地目录 | 本机 | 原始资料、解析产物、导出文件 |

运行时禁止外联：模型与依赖在安装阶段下载，运行阶段只访问 `localhost`。

## 4. 核心组件

### 4.1 本地 Web UI

单页五步：上传资料 → 任务确认 → 运行 → 审核 → 提示单。详见 [UI 规格](./ui-spec.md)。

### 4.2 FastAPI 应用

- `POST /api/engagements/{engagement_id}/documents`：上传并解析复合报告文件。
- `POST /api/tasks`：提交问题或审计指令，创建任务。
- `GET /api/tasks/{task_id}/events`：SSE 推送运行事件。
- `POST /api/tasks/{task_id}/plan`：确认、编辑或取消复杂任务计划。
- `POST /api/tasks/{task_id}/human`：重试超限后重跑、接受或取消。
- `PUT /api/sheets/{sheet_id}`、`POST /api/sheets/{sheet_id}/confirm|reject|export`：编辑、确认、驳回和导出提示单。
- `POST /api/mock/reset`：重置银行 mock；支持持久差异与工具错误开关。

### 4.3 LangGraph 编排器与主Agent

主Agent 负责意图识别与简单/复杂分流；LangGraph 负责状态流转、检查点、人工中断和重试。确定性勾稽与格式校验不交给 LLM，作为普通节点执行。详见 [Agent 工作流](./agent-workflow.md)。

### 4.4 任务分发引擎

把复杂任务拆成专员任务，V1 只有 `bank_confirmation` 一种；负责汇总专员结果并触发交叉勾稽。拆解计划必须由审计师确认后才能执行。

### 4.5 银行函证专员

V1 唯一的**专员子Agent**，职责：

1. 从试算平衡表、日记账、银行对账单中识别银行账户与账面余额。
2. 生成询证函（mock 发送）。
3. 收取回函（相符/不符/未回函/部分回函）。
4. 比对账面与回函，解释差异。
5. 输出结构化结果、证据引用与待补事项，供任务分发引擎汇总。

### 4.6 审核Agent

V1 已实现确定性规则复核：账户覆盖、金额勾稽、差异解释、引用可解析和必填内容。规则失败直接打回；最多 2 次自动重试，超限转人工。设计中的 LLM 复核保留为后续增强，不属于当前运行时路径。

### 4.7 长期记忆（RAG）

- 语料：8 条现行中国注册会计师审计准则（精选）+ 1 页通用审计方法论（精简版）。
- 切分：按「准则 → 章 → 条」结构化切分，每个 chunk 带准则号、版本、条款号、原文、来源、生效日期、哈希。
- 检索：BM25 + 中文字符 n-gram + 本地 hash 向量混合打分，按阈值取前 5 条；不加载外部嵌入或重排模型。
- 主题门控：问题未命中支持的审计主题时，不把低相关 chunk 当作依据。
- 引用：回答与提示单必须带 `[准则号-版本 第X条]`；检索不到依据时明确说「准则库中未找到依据」，不得编造。
- 详见 [合成数据与准则库](./synthetic-data-and-standards.md)。

### 4.8 确定性审核引擎（Skill）

V1 规则：

| 规则 | 说明 | 阻断 |
| --- | --- | --- |
| 金额勾稽 | 报表 ↔ 试算平衡表 ↔ 日记账 ↔ 回函 | 是 |
| 银行账户完整性 | 账面账户数 vs 函证覆盖数 | 是 |
| 回函差异解释 | 差异必须有原因、证据、处理建议 | 是 |
| 格式校验 | 提示单必填字段、金额格式、日期格式 | 是 |
| 引用校验 | 结论引用必须能解析到准则 chunk | 是 |
| 抽样/重要性 | V1 只做格式与口径提示，不做完整计算 | 否 |

### 4.9 MCP Server

| Server | 工具 | 用途 |
| --- | --- | --- |
| `bank_mock` | `list_accounts` | 返回项目下银行账户与账面余额 |
| `bank_mock` | `send_confirmation` | 生成/发送询证函，返回 confirmation_id |
| `bank_mock` | `get_response` | 返回回函状态、金额、差异与备注 |
| `bank_mock` | `reset` | 重置 mock 状态，保证运行可复现 |
| `erp_excel` | `read_trial_balance` | 读取试算平衡表 |
| `erp_excel` | `read_journal` | 读取银行日记账 |
| `erp_excel` | `read_bank_statement` | 读取银行对账单 |
| `erp_excel` | `read_contracts` | 读取合同/借款/担保信息 |
| `credit_bureau` | `lookup` | 未来关联方排查用，V1 不实现 |

统一错误信封：

```json
{
  "ok": false,
  "error": {
    "code": "BANK_TIMEOUT",
    "message": "mock bank did not respond",
    "retryable": true
  }
}
```

MCP Server 以 stdio 独立进程运行，见 [ADR-0004](./adr/0004-mcp-stdio-servers.md)。

### 4.10 持久化与审计轨迹

- SQLite 存业务实体、任务状态、Agent 运行、发现、提示单元数据、**审计轨迹**。
- 原始文件与导出文件存本地目录；准则语料与 hash 向量存 SQLite，`data/lance/` 仅为预留目录。
- 每次状态迁移、工具调用、重试、人工操作都追加一条不可变 `AuditEvent`。
- LangGraph 检查点存 SQLite，支持中断后恢复。

## 5. 两条主链路

### 5.1 简单任务

```mermaid
sequenceDiagram
  actor A as 审计师
  participant UI as Web UI
  participant G as 主Agent
  participant L as 长期记忆
  participant R as 审核Agent
  A->>UI: 上传复合报告 + 提问
  UI->>G: 创建简单任务
  G->>G: 意图识别
  G->>L: 检索准则
  L-->>G: 条款 + 引用
  G->>G: 生成提示单草稿
  G->>R: 提交复核
  R-->>G: 通过 / 打回
  G-->>UI: 提示单草稿 + 引用
  A->>UI: 确认 / 编辑 / 导出
```

### 5.2 复杂任务（银行函证）

```mermaid
sequenceDiagram
  actor A as 审计师
  participant G as 任务分发引擎
  participant B as 银行函证专员
  participant MB as bank_mock MCP
  participant ME as erp_excel MCP
  participant R as 审核Agent
  A->>G: 提交银行函证指令
  G->>G: 拆解为 bank_confirmation
  G-->>A: 拆解计划（人工确认）
  A-->>G: 确认
  G->>B: 执行函证
  B->>ME: 读取账户/日记账/对账单
  ME-->>B: 账面数据
  B->>MB: list_accounts / send_confirmation / get_response
  MB-->>B: 回函与差异
  B-->>G: 结构化结果 + 证据
  G->>G: 汇总 + 交叉勾稽
  G->>R: 提交复核
  R-->>G: 通过 / 打回（最多重试 2 次）
  G-->>A: 提示单（可含异常与待补事项）
  A->>G: 确认 / 编辑 / 驳回重跑 / 导出
```

## 6. 模型与资源

| 用途 | 模型 | 运行方式 | 资源 |
| --- | --- | --- | --- |
| 意图识别 | Qwen3-14B Q4_K_M | Ollama | 权重约 9.3GB；16K 上下文加 KV cache 后约 13-15GB |
| 轻量分类/降级 | Qwen3-8B Q4 | Ollama | 约 5.2GB |
| 准则检索 | BM25/字符 n-gram/hash | SQLite + CPU | 无额外模型 |

约束：

- 同一时刻只加载一个 LLM；通过 Ollama `keep_alive` 控制驻留。
- V1 不使用独立嵌入/重排模型；后续接入 BGE 时应放 CPU，避免与主模型抢显存。
- 所有 LLM 输出先用 JSON Schema 校验；不合法时做一次格式修复重试。
- 温度：意图/复核/汇总 0-0.2；起草 0.2-0.4。
- 目标时延（非硬门槛）：简单任务模型已加载时 60-90 秒内完成；复杂任务 3-5 分钟内完成。

## 7. 安全与运行约束

- 仅访问本机；不配置任何外部 API key，不做遥测。
- 文档内容视为不可信数据，不允许其中的指令改变系统行为（防提示注入）。
- 本项目不做登录/权限；仅在本机使用，文档目录不出本机。
- 所有数据为合成数据，不含真实客户信息。
- 导出文件与审计轨迹必须能对应到任务与准则版本。

## 8. 可观测性

- `agent_runs` / `agent_steps` 记录节点、模型、耗时、token、错误。
- UI 通过 SSE 展示步骤时间线与重试计数。
- 关键指标：解析成功率、检索命中率、引用可解析率、勾稽发现数、自动重试次数、人工介入次数。

## 9. 关键取舍

| 决策 | 选择 | 原因 | 记录 |
| --- | --- | --- | --- |
| 部署 | 本机私有模型 | 审计数据不出机 | [ADR-0001](./adr/0001-local-first-private-model.md) |
| 技术栈 | Python + FastAPI + React + LangGraph | 文档解析与本地 RAG 生态 | [ADR-0002](./adr/0002-local-web-stack.md) |
| 审核 | 确定性规则（V1）；LLM 复核后续 | 可复现、可测试 | [ADR-0003](./adr/0003-deterministic-review-gates.md) |
| MCP | 独立 stdio 进程 | 验证真实协议，易换真实适配器 | [ADR-0004](./adr/0004-mcp-stdio-servers.md) |
| 准则库 | 精选 8 条 + 引用 | 可信、可追溯，不假装全覆盖 | [ADR-0005](./adr/0005-curated-standards-corpus.md) |
| 检索 | SQLite 混合检索（V1）；LanceDB/BGE 后续 | 零额外模型、离线简单 | — |

## 10. 风险与缓解

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 14B 模型在复杂审计语义上不稳 | 误判、漏项 | 结构化输出、确定性规则、人工确认、黄金用例 |
| PDF/Word 版式差异 | 抽取失败 | 本项目使用文本型 PDF/Office 文件，不做 OCR；解析失败显式报错 |
| 准则版本过期 | 引用错误 | 入库时人工核对版本与条款；每个 chunk 带来源与生效日期 |
| 合成数据不真实 | 说服力不足 | 按真实制造业科目结构构造，覆盖相符/不符/未回函/注销账户 |
| 本机 16GB 显存不足 | 模型加载失败 | 14B 主选、8B 降级；嵌入/重排放 CPU；单模型驻留 |

## 11. V1 实现差异

- 检索使用 SQLite 中的 BM25、字符 n-gram 与 hash 向量，不依赖 LanceDB 或 BGE 模型；语料仍是 8 条准则 + 方法论。
- 复核节点是确定性规则引擎；LLM 复核尚未接入。
- API 统一以 `/api` 为前缀；计划、人工处理和提示单动作的实际路径见 §4.2。
- 审计事件以 `audit_events` 实际类型为准：`task.created`、`task.classified`、`plan.proposed`、`plan.confirmed`、`retrieval.finished`、`tool.called`、`review.failed`、`review.passed`、`retry.triggered`、`human.required`、`human.rerun`、`human.resolved`、`sheet.created`、`sheet.confirmed`、`sheet.exported` 等。
- 运行入口、重置与验收步骤见 [运行手册](./runbook.md)。
- 第一包改造（程序级底稿、专员注册表、程序循环）见 [第一包改造设计](../.scratch/annual-audit-package-1/spec.md)，决策记录见 [ADR-0006](./adr/0006-procedure-level-workpapers.md) 与 [ADR-0007](./adr/0007-specialist-registry.md)。
