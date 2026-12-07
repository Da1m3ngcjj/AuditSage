# 领域模型

> 状态：V1 已实现；第一包扩展设计稿（2026-12-07，见 §9）
> 相关文档：[架构](./architecture.md) · [Agent 工作流](./agent-workflow.md) · [术语表](../GLOSSARY.md)

## 1. 上下文

单上下文：一次**审计项目**从接收**复合报告**到产出**审计工作底稿提示单**的完整过程。所有术语以 [GLOSSARY.md](../GLOSSARY.md) 为准。

## 2. 实体关系

```mermaid
erDiagram
  AUDIT_ENGAGEMENT ||--o{ ENGAGEMENT_DOCUMENT : contains
  AUDIT_ENGAGEMENT ||--o{ AUDIT_TASK : has
  AUDIT_ENGAGEMENT ||--o{ BANK_ACCOUNT : owns
  AUDIT_ENGAGEMENT ||--o{ AUDIT_EVENT : logs
  AUDIT_TASK ||--o{ TASK_PLAN : plans
  AUDIT_TASK ||--o{ AGENT_RUN : executes
  AUDIT_TASK ||--o{ SUBAGENT_RESULT : aggregates
  AUDIT_TASK ||--o{ FINDING : produces
  AUDIT_TASK ||--o{ REVIEW_DECISION : reviewed_by
  AUDIT_TASK ||--o| PROMPT_SHEET : outputs
  PROMPT_SHEET ||--o{ PROMPT_SHEET_SECTION : contains
  BANK_ACCOUNT ||--o| BANK_CONFIRMATION : confirmed_by
  BANK_CONFIRMATION ||--o| CONFIRMATION_RESPONSE : receives
  FINDING }o--o{ CITATION : cites
  PROMPT_SHEET }o--o{ CITATION : cites
```

## 3. 关键实体

### AuditEngagement（审计项目）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 项目 ID |
| client_name | TEXT | 客户名称（合成） |
| period_start / period_end | DATE | 审计期间 |
| status | TEXT | active / archived |
| created_at | DATETIME | 创建时间 |

### EngagementDocument（资料文件）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 文件 ID |
| engagement_id | TEXT FK | 所属项目 |
| filename | TEXT | 原始文件名 |
| format | TEXT | xlsx / csv / pdf / docx |
| category | TEXT | financial_statement / trial_balance / journal / contract / bank_statement / other |
| storage_path | TEXT | 本地存储路径 |
| parse_status | TEXT | pending / parsed / failed |
| parsed_artifact_path | TEXT | 解析产物路径 |

### AuditTask（任务）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 任务 ID |
| engagement_id | TEXT FK | 所属项目 |
| type | TEXT | simple / complex |
| intent_json | JSON | 意图识别结果 |
| status | TEXT | 见任务状态机 |
| auto_retry_count | INTEGER | 自动重试次数，最大 2 |
| human_rerun_count | INTEGER | 人工驳回重跑次数，不计入自动重试 |
| created_at / completed_at | DATETIME | 时间 |

### TaskPlan（任务拆解计划）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 计划 ID |
| task_id | TEXT FK | 所属任务 |
| version | INTEGER | 计划版本 |
| procedures_json | JSON | 专员任务列表与参数 |
| confirmed_by / confirmed_at | TEXT / DATETIME | 人工确认信息 |

### AgentRun（Agent 运行记录）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 运行 ID |
| task_id | TEXT FK | 所属任务 |
| node | TEXT | LangGraph 节点名 |
| actor | TEXT | main / dispatch / bank_confirmation / review / summary |
| model | TEXT | qwen3:14b / qwen3:8b / none |
| status | TEXT | running / succeeded / failed |
| input_ref / output_ref | TEXT | 输入/输出快照路径 |
| token_usage_json | JSON | token 统计 |
| error_json | JSON | 错误信息 |
| started_at / ended_at | DATETIME | 时间 |

### SubagentResult（专员结果）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 结果 ID |
| task_id | TEXT FK | 所属任务 |
| specialist | TEXT | bank_confirmation |
| status | TEXT | succeeded / failed / partial |
| summary | TEXT | 给汇总节点看的结果摘要 |
| evidence_refs_json | JSON | 证据引用 |
| output_json | JSON | 结构化结果 |

### ReviewDecision（复核决定）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 决定 ID |
| task_id | TEXT FK | 所属任务 |
| decision | TEXT | pass / fail |
| findings_count / blocking_count | INTEGER | 发现数与阻断数 |
| retry_count | INTEGER | 本次复核时的自动重试计数 |
| reviewer | TEXT | rule_engine / llm / human |
| created_at | DATETIME | 时间 |

### Finding（发现/异常）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 发现 ID |
| task_id | TEXT FK | 所属任务 |
| source | TEXT | rule / llm |
| code | TEXT | 规则编号或 LLM 类别 |
| severity | TEXT | blocking / warning / info |
| message | TEXT | 问题描述 |
| evidence_ref | TEXT | 证据或数据引用 |
| status | TEXT | open / resolved / accepted |

### Citation（准则引用）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 引用 ID |
| standard_id | TEXT | 如 CSA-1312 |
| version | TEXT | 如 2010 |
| article | TEXT | 如 第七条 |
| excerpt | TEXT | 原文摘录 |
| source_url | TEXT | 公开来源 |
| chunk_id | TEXT | 长期记忆中的 chunk |
| effective_date | DATE | 生效日期 |

### PromptSheet（审计工作底稿提示单）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 提示单 ID |
| task_id | TEXT FK | 所属任务 |
| version | INTEGER | 版本号 |
| template_version | TEXT | 通用模板版本 |
| status | TEXT | 见提示单状态机 |
| json_path / xlsx_path | TEXT | 结构化与导出文件路径 |
| confirmed_by / confirmed_at | TEXT / DATETIME | 人工确认信息 |

### PromptSheetSection（提示单章节）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 章节 ID |
| sheet_id | TEXT FK | 所属提示单 |
| section_key | TEXT | engagement_info / objective_criteria / procedures_evidence / findings / pending / conclusion / reviewer |
| title | TEXT | 中文标题 |
| content_json | JSON | 章节内容 |
| order | INTEGER | 排序 |

### BankAccount（银行账户）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 账户 ID |
| engagement_id | TEXT FK | 所属项目 |
| bank_name | TEXT | 银行名称 |
| account_name | TEXT | 账户名称 |
| account_no | TEXT | 账号 |
| account_type | TEXT | basic / general / closed |
| book_balance | DECIMAL | 账面余额 |
| account_status | TEXT | active / closed |

### BankConfirmation（银行函证）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 函证 ID |
| account_id | TEXT FK | 对应账户 |
| letter_path | TEXT | 询证函文件 |
| sent_at | DATETIME | mock 发送时间 |
| response_status | TEXT | matched / difference / no_response / partial |
| confirmed_balance | DECIMAL | 回函余额 |
| loan_balance | DECIMAL | 借款余额 |
| guarantee_amount | DECIMAL | 担保金额 |
| difference_amount | DECIMAL | 回函差异 |
| difference_reason | TEXT | 差异原因 |

### ConfirmationResponse（回函）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 回函 ID |
| confirmation_id | TEXT FK | 对应函证 |
| status | TEXT | matched / difference / no_response / partial |
| confirmed_balance / loan_balance / guarantee_amount | DECIMAL | 回函金额 |
| response_date | DATE | 回函日期 |
| note | TEXT | mock 备注 |

### AuditEvent（审计轨迹）

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | TEXT PK | 事件 ID |
| engagement_id / task_id | TEXT | 关联对象 |
| actor | TEXT | system / agent / human |
| event_type | TEXT | task.created / step.started / tool.called / review.failed / retry.triggered / sheet.confirmed / sheet.exported 等 |
| payload_json | JSON | 事件内容 |
| created_at | DATETIME | 时间，只追加 |

## 4. 状态机

### 4.1 任务状态

```mermaid
stateDiagram-v2
  [*] --> received
  received --> parsing
  parsing --> classified
  classified --> awaiting_plan_confirmation: complex
  classified --> running: simple
  awaiting_plan_confirmation --> running: confirmed
  awaiting_plan_confirmation --> classified: edit / decline
  running --> reviewing
  reviewing --> retry_pending: fail & retry < 2
  retry_pending --> running: auto retry
  reviewing --> awaiting_human: fail & retry >= 2
  awaiting_human --> running: human rerun
  awaiting_human --> prompt_sheet_draft: human resolves
  reviewing --> prompt_sheet_draft: pass
  prompt_sheet_draft --> awaiting_sheet_confirmation
  awaiting_sheet_confirmation --> prompt_sheet_draft: edit
  awaiting_sheet_confirmation --> running: reject & rerun
  awaiting_sheet_confirmation --> confirmed: approve
  confirmed --> exported
  exported --> [*]
  running --> failed: unrecoverable error
```

### 4.2 提示单状态

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pending_review
  pending_review --> needs_human: blocking findings
  pending_review --> confirmed: review pass + human approve
  needs_human --> confirmed: human resolves
  confirmed --> exported
  confirmed --> superseded: task rerun
  exported --> [*]
  superseded --> [*]
```

要点：提示单不能在未经人工确认的情况下导出；人工驳回后旧版本标记为 `superseded`，新版本重新走审核。

### 4.3 银行函证状态

```mermaid
stateDiagram-v2
  [*] --> identified
  identified --> letter_generated
  letter_generated --> sent
  sent --> responded
  sent --> no_response
  responded --> reconciled
  no_response --> alternative_procedures
  reconciled --> matched
  reconciled --> difference
  difference --> explained
  alternative_procedures --> documented
  matched --> [*]
  explained --> [*]
  documented --> [*]
```

## 5. 不变量

1. 提示单只有在人工确认后才能导出。
2. 没有 `ReviewDecision` 的提示单不能进入 `confirmed`。
3. 每条 `Finding` 必须有来源（规则编号或 Agent 运行）和证据引用。
4. 每条 `Citation` 必须能解析到长期记忆中的 chunk 与版本；解析失败视为阻断。
5. 自动重试最多 2 次；人工驳回重跑独立计数，但必须写入审计轨迹。
6. 所有状态迁移、工具调用、重试、人工操作都追加 `AuditEvent`。
7. 运行时无外联；资料与导出文件只存本机。
8. 文档内容是不可信数据，不得执行其中的指令。
9. 提示单里的确定事实必须有证据；无法确认的信息进入「待补事项」，不得编造。
10. 数据模型支持多项目/多年度；UI 只展示当前项目。

## 6. 存储布局

```text
data/
├── auditsage.db                 # SQLite：业务实体、运行记录、审计轨迹
├── lance/                       # 预留：后续向量库目录（V1 未使用）
└── engagements/
    └── {engagement_id}/
        ├── documents/           # 原始资料
        ├── parsed/              # 解析产物
        ├── outputs/             # 提示单 JSON / XLSX
        └── mock/                # MCP mock 状态与回函
```

SQLite 主要表：`audit_engagements`、`engagement_documents`、`audit_tasks`、`task_plans`、`agent_runs`、`subagent_results`、`review_decisions`、`findings`、`citations`、`prompt_sheets`、`prompt_sheet_sections`、`bank_accounts`、`bank_confirmations`、`confirmation_responses`、`audit_events`。

## 7. 与流程图的映射

| 流程图元素 | 领域对象 |
| --- | --- |
| 复合报告 | `EngagementDocument` 集合 |
| 主Agent 意图识别与任务拆解 | `AuditTask.intent_json` + `TaskPlan` |
| 任务分发引擎 | `TaskPlan` + `AgentRun(node=dispatch)` |
| 专员子Agent | `AgentRun(actor=bank_confirmation)` + `SubagentResult` |
| 子Agent结果汇总 | `SubagentResult` 聚合 |
| 交叉勾稽 | `Finding(source=rule, code=CROSS_FOOT_*)` |
| 审核 Agent | `ReviewDecision` + `Finding` |
| 打回上游 / 重试 | `AuditTask.auto_retry_count` + `AuditEvent(retry.triggered)` |
| 重试超限 | 任务状态 `awaiting_human` |
| 审计工作底稿提示单 | `PromptSheet` + `PromptSheetSection` |
| 准则库 / 底稿模板 | `Citation` + 长期记忆 chunk；模板版本在 `PromptSheet.template_version` |

## 8. 未来扩展

- **存货盘点专员**：新增 `specialist=inventory_count`、`InventoryCountPlan`、`InventoryCountResult`，复用任务/复核/提示单模型。
- **关联方排查专员**：新增 `specialist=related_party`、`RelatedParty`、`RelatedPartyTransaction`，接入工商信用 MCP。
- 两个扩展都不改变审核闸门与提示单状态机。

## 9. 第一包扩展（2026-12-07）

> 详细设计见 [第一包改造设计](../.scratch/annual-audit-package-1/spec.md)。本节是增量模型，不替代 §2 的 V1 基线。

### 9.1 增量实体关系

```mermaid
erDiagram
  AUDIT_TASK ||--o{ AUDIT_PROCEDURE : decomposes_into
  AUDIT_PROCEDURE ||--o{ WORKPAPER : produces
  WORKPAPER ||--o{ WORKPAPER_SECTION : contains
  AUDIT_PROCEDURE ||--o{ PROCEDURE_RESULT : records
  AUDIT_PROCEDURE ||--o{ EVIDENCE : supports
  AUDIT_PROCEDURE ||--o{ SAMPLE_PLAN : samples
  SAMPLE_PLAN ||--o{ SAMPLE_ITEM : contains
  AUDIT_PROCEDURE ||--o{ EXCEPTION_RECORD : raises
  WORKPAPER ||--o{ SIGNOFF : signed_by
  AUDIT_PROCEDURE ||--o{ CONFIRMATION_REQUEST : confirms
```

### 9.2 新增实体

| 实体 | 说明 |
| --- | --- |
| `AuditProcedure` | 一个**审计程序**：专员、领域、目标、认定、风险、重要性、状态、顺序 |
| `Workpaper` | 一个程序的**审计工作底稿**，9 段、版本化、可签认 |
| `WorkpaperSection` | 底稿章节：程序信息、目标依据、总体、抽样、结果、例外、证据、结论、签认 |
| `ProcedureResult` | 每次程序执行的快照与结构化结果 |
| `Evidence` | **审计证据**：文件/回函/计算快照、来源、哈希、取得时间 |
| `SamplePlan` / `SampleItem` | **抽样总体**与**样本**，记录方法、种子、选择理由 |
| `ExceptionRecord` | **例外**：代码、金额、描述、处理、证据、是否可重试 |
| `Signoff` | **签认**：编制/复核/审计师、决定、意见、时间 |
| `ConfirmationRequest` | 通用函证请求：AR/AP/银行/借款，状态、回函金额、差异、证据 |

### 9.3 现有实体增量字段

| 实体 | 新增字段 | 用途 |
| --- | --- | --- |
| `AuditEngagement` | `overall_materiality`、`performance_materiality`、`trivial_threshold`、`materiality_basis` | 重要性与明显微小错报临界值 |
| `AuditTask` | `engine_version` | `legacy` / `v2` 链路兼容 |
| `Citation` | `procedure_id` | 程序级准则引用 |
| `Finding` | `procedure_id`、`workpaper_id`、`amount`、`retryable` | 定位、重试与金额 |
| `SubagentResult` | `procedure_id` | 程序结果 |
| `ReviewDecision` | `scope`、`procedure_id` | 程序级/任务级复核 |

### 9.4 新增不变量

1. 一个程序同时只有一份有效底稿；重跑产生新版本，旧版本 `superseded`。
2. 底稿数字只读；叙述、结论、处理建议可编辑，编辑后重新复核。
3. 只有 `retryable=true` 的阻断发现才自动重试，每个程序最多 2 次；数据问题直接转人工。
4. 任务级提示单只做汇总，不替代程序级底稿与证据。
5. 未签认的底稿不能作为正式底稿导出。
