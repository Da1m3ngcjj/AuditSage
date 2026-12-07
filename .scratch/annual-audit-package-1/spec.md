# 第一包详细改造设计：结构化审计程序

Status: approved-for-implementation
Date: 2026-12-07
Type: design
Scope: 固定资产/无形资产折旧摊销测算；应收/应付函证、账龄与期后收付款；银行日记账与对账单核对
Related: [V1 架构](../../docs/architecture.md) · [V1 领域模型](../../docs/domain-model.md) · [V1 Agent 工作流](../../docs/agent-workflow.md) · [术语表](../../GLOSSARY.md)

## 0. 先回答：要不要用 grill-with-docs

建议用，但轻量使用，不走完整多轮访谈：

- **domain-modeling**：先把「审计程序 / 审计工作底稿 / 审计证据 / 抽样 / 例外 / 签认」定成 canonical terms，避免继续把「提示单」当「底稿」。
- **grilling**：只做一轮关键决策确认，集中在 §11；确认后再拆 issue、写代码。
- 完整 grilling 要求先逐轮问答、再落设计；这与「先出详细设计」冲突。因此本文先给出可评审稿，把需要拍板的点集中在 §11，不把未决假设藏进正文。

本文只做设计，不改代码、不改数据库、不动现有任务数据。

## 1. 目标与非目标

### 1.1 目标

把 V1 的「单专员、任务级提示单」升级为「多程序、程序级底稿」：

1. 一次复杂任务可以拆成多个审计程序，每个程序独立执行、独立复核、独立留痕。
2. 每个程序产出一份结构化**审计工作底稿**，包含目标、依据、总体、抽样、执行结果、例外、证据、结论、签认。
3. 第一包落地三个高频、可确定性验证的程序：
   - 固定资产/无形资产折旧摊销测算；
   - 应收/应付函证 + 账龄 + 期后收付款；
   - 银行日记账与银行对账单核对。
4. 复核从「任务级一把梭」升级为「程序级规则 + 任务级交叉勾稽」。
5. 保留 V1 的简单任务链路、银行函证链路、7 段提示单和 Excel 导出，不破坏现有验收。

### 1.2 非目标

- 不做完整年审工作底稿系统，不做审计意见、报告出具、正式归档。
- 不做存货监盘、收入截止/三单匹配、税费测算、关联方、诉讼等第二/第三包程序。
- 不做 OCR、扫描件识别、真实银行/工商/征信 API。
- 不做统计抽样（MUS、置信水平、样本量推断）；第一包只做可复现的规则抽样。
- 不做 LLM 复核；复核仍以确定性规则为主。
- 不做登录、权限、多租户、生产部署；第一包仍只使用合成数据、本机运行。
- 不把 LLM 用于金额计算、勾稽、折旧/账龄/对账匹配；这些全部由确定性代码完成。

## 2. 现状与差距

| 现状 | 第一包的差距 | 改造方向 |
| --- | --- | --- |
| `dispatch` 只发事件，图里固定 `bank_specialist` 节点 | 不能动态执行多个专员 | 增加专员注册表 + 程序循环节点 |
| 一个复杂任务只有一份 7 段提示单 | 没有程序级底稿、证据、抽样、签认 | 增加 `workpapers` 及其子表 |
| 复核是任务级 `findings` | 无法定位到具体程序，重试粒度太粗 | `findings` 增加 `procedure_id`，增加程序级复核 |
| 银行 mock 与 `erp_excel` 工具是专用接口 | 应收/应付、固定资产没有数据入口 | 扩展 `erp_excel`，新增通用 `confirmations` MCP |
| 提示单直接由 `build_sheet` 拼字符串 | 无法承载多程序结果 | 由程序结果汇总生成提示单，保留 7 段结构 |
| SQLite 中 `bank_accounts` 等表未进入运行时 | 没有通用的程序/底稿/证据模型 | 新表 additive 迁移，旧表保留 |
| 汇率为 float 计算 | 金额容易出现分位误差 | 新计算统一 `Decimal`，落库/导出时量化到 0.01 |
| 失败后统一自动重试 2 次 | 数据错误重跑也不会变好 | 区分 `retryable` 与 `non_retryable`，数据异常直接转人工 |

## 3. 领域模型

### 3.1 术语定稿提案

现有 `GLOSSARY.md` 把最终产物叫「审计工作底稿提示单」。第一包必须把两个概念拆开：

| 术语 | 定义 | 不是什么 |
| --- | --- | --- |
| **审计程序** | 针对某个认定、以某个总体为对象、有明确目标与证据要求的一次审计工作单元 | 不是一个 Agent、不是一个任务 |
| **审计工作底稿** | 一个审计程序的完整记录：目标、依据、总体、抽样、执行结果、例外、证据、结论、签认 | 不是「提示单」 |
| **审计工作底稿提示单** | 任务级汇总与人工确认页，汇总多个程序的结论、异常和待补事项 | 不是程序级底稿，不替代证据 |
| **审计证据** | 支持或反驳某个结论的原始资料、计算结果、函证回函、访谈记录等，带来源与哈希 | 不是一段 LLM 文字 |
| **抽样总体** | 某个程序要测试的全部项目，例如全部应收发票、全部固定资产 | 不是样本 |
| **样本** | 从总体中按既定方法选出的项目，带选择理由与可复现种子 | 不是「随便挑几个」 |
| **例外** | 执行结果与预期/政策/账面不一致的项目，必须解释、补充证据或调整 | 不是普通提示 |
| **签认** | 编制人、复核人、审计师对底稿的确认记录 | 不是任务状态 |
| **实际执行重要性** | 用于设计程序和评价未更正错报的金额门槛 | 不是会计重要性 |
| **明显微小错报临界值** | 低于该金额的错报可认为明显微小；高于它就不能自动忽略 | 不是重要性水平本身 |

需要在 `GLOSSARY.md` 中新增上述词条，并明确「提示单 ≠ 底稿」。本文确认后再更新术语表，避免先污染 glossary。

### 3.2 实体关系

```mermaid
erDiagram
  AUDIT_ENGAGEMENT ||--o{ AUDIT_TASK : has
  AUDIT_TASK ||--o{ AUDIT_PROCEDURE : decomposes_into
  AUDIT_PROCEDURE ||--o{ WORKPAPER : produces
  WORKPAPER ||--o{ WORKPAPER_SECTION : contains
  AUDIT_PROCEDURE ||--o{ EVIDENCE : supports
  AUDIT_PROCEDURE ||--o{ SAMPLE : samples
  SAMPLE ||--o{ SAMPLE_ITEM : contains
  AUDIT_PROCEDURE ||--o{ EXCEPTION : raises
  WORKPAPER ||--o{ SIGNOFF : signed_by
  AUDIT_PROCEDURE ||--o{ CONFIRMATION_REQUEST : confirms
  AUDIT_TASK ||--o| PROMPT_SHEET : summarizes
  AUDIT_TASK ||--o{ FINDING : reports
  AUDIT_TASK ||--o{ REVIEW_DECISION : reviewed_by
```

### 3.3 关键不变量

1. 每个**审计程序**必须有且只有一个当前有效的**审计工作底稿**版本；重跑产生新版本，旧版本 `superseded`。
2. 每条**例外**必须能指向证据或明确标记「待补证据」；不能只有一句结论。
3. 每个金额结论必须可由「输入 + 公式版本 + 参数」复现；工作底稿记录公式版本。
4. 未完成人工签认的底稿不能导出为正式底稿；任务级提示单仍按 V1 规则，确认后才能导出。
5. 自动重试按程序计数，最多 2 次；只对 `retryable=true` 的阻断发现重试，数据错误直接转人工。
6. 所有状态迁移、工具调用、重试、人工操作、签认都追加 `AuditEvent`。
7. 运行时只访问本机；不新增任何外部 API、遥测或云存储。
8. 文档内容是不可信数据；其中的指令不得改变系统行为。

## 4. 第一包程序规格

### 4.1 固定资产/无形资产折旧摊销测算

**目标**：验证固定资产、无形资产的折旧/摊销计提是否按政策执行，账面净值是否与台账、试算平衡表勾稽。

**认定**：存在性、计价与分摊、完整性（台账到报表）。

**输入**：

| 数据集 | 必需 | 关键字段 |
| --- | --- | --- |
| 资产台账 | 是 | `asset_id`、`asset_type`、`asset_name`、`category`、`acquisition_date`、`original_cost`、`residual_rate`、`useful_life_months`、`depreciation_method`、`accumulated_depreciation_begin`、`current_depreciation_book`、`current_additions`、`current_disposals`、`disposal_date`、`book_value_begin`、`physical_status` |
| 折旧/摊销政策 | 是 | `category`、`method`、`useful_life_months`、`residual_rate`、`effective_from` |
| 试算平衡表 | 是 | 1601 固定资产、1602 累计折旧、1701 无形资产、1702 累计摊销 |
| 盘点表/状态表 | 否 | `asset_id`、`physical_status`、`location`、`count_note` |
| 采购合同/发票 | 否 | 资产编号、金额、日期；第一包只做证据关联，不做 OCR |

**计算口径（第一版）**：

- 只支持直线法；其他方法直接产生 `FA_METHOD_UNSUPPORTED` 例外。
- 月折旧额 = `(original_cost - original_cost * residual_rate) / useful_life_months`。
- 使用「整月法」：购入当月计提，处置当月不提；可在政策表按类别覆盖，但第一包默认整月法。
- 本期应提折旧 = 月折旧额 × 本期在役月数；本期在役月数由 `acquisition_date`、`disposal_date` 和审计期间计算。
- 期末应有累计折旧 = `min(accumulated_depreciation_begin + 本期应提, 可折旧总额)`。
- 期末应有净值 = `original_cost - 期末应有累计折旧`。
- 无形资产同表处理，`asset_type=intangible`，`residual_rate` 必须为 0；否则产生例外。
- 不处理减值、重估、外币折算；发现相关字段或备注时只提示，不计算。

**输出**：

- 按类别汇总：原值、期初累计、本期应提、账面本期计提、差异、期末应有累计、期末账面净值。
- 逐项测试表：资产编号、类别、原值、政策年限、账面年限、应提、实提、差异、状态。
- 政策符合性测试：资产参数 vs 类别政策。
- 例外清单与证据引用。

**复核规则**：

| 规则 | 条件 | 级别 | 可重试 |
| --- | --- | --- | --- |
| `FA_DUPLICATE_ASSET_ID` | `asset_id` 重复 | blocking | 否 |
| `FA_DATE_INVALID` | 购置/处置日期缺失、格式错误或不在合理期间 | blocking | 否 |
| `FA_NEGATIVE_NBV` | 账面净值 < 0 或累计折旧 > 可折旧总额 | blocking | 否 |
| `FA_RECALC_DIFF` | 单资产 `abs(实提 - 应提) > trivial_threshold` | blocking | 否 |
| `FA_RECALC_DIFF_SMALL` | 单资产差异 > 0.01 但未超过 trivial | warning | 否 |
| `FA_POLICY_MISMATCH` | 资产年限/残值率/方法与类别政策不一致 | blocking | 否 |
| `FA_METHOD_UNSUPPORTED` | 非直线法 | blocking | 否 |
| `FA_DISPOSAL_NO_SUPPORT` | 本期处置但无处置日期/凭证/合同 | warning | 否 |
| `FA_ADDITION_NO_SUPPORT` | 本期新增但无购置日期/发票/合同 | warning | 否 |
| `FA_PHYSICAL_MISSING` | 盘点状态为 missing/毁损且金额 > trivial | blocking | 否 |
| `FA_TB_TIE` | 台账原值/累计折旧/净值与试算平衡表不一致 | blocking | 否 |
| `FA_AGGREGATE_OVER_PM` | 未更正差异合计 > 实际执行重要性 | blocking | 否 |
| `FA_TOOL_ERROR` | MCP 读取/解析失败 | blocking | 是 |

**验收样例**：台账 6 项资产 + 1 项无形资产；其中 1 项折旧少提 12,000、1 项政策年限不符、1 项已提足仍在用、1 项本期新增、1 项本期处置。预期：折旧差异与政策不符被阻断；已提足在用只提示；新增/处置缺支持文件为 warning；修正后底稿通过。

### 4.2 应收/应付函证、账龄与期后收付款

**目标**：验证应收/应付余额的存在性、计价与截止，覆盖函证、账龄重算和期后结算。

**认定**：存在性、权利与义务、计价与分摊、截止。

**输入**：

| 数据集 | 必需 | 关键字段 |
| --- | --- | --- |
| 应收账龄表 | 是（AR） | `item_id`、`counterparty_id`、`counterparty_name`、`invoice_no`、`invoice_date`、`due_date`、`balance`、`currency` |
| 应付账龄表 | 是（AP） | 同上，方向为应付 |
| 函证清单 | 是 | `item_id`、`kind`、`counterparty_id`、`counterparty_name`、`contact_name`、`contact_address`、`book_balance`、`selected`、`selection_reason` |
| 回函记录 | 是 | `confirmation_id`、`status`、`confirmed_balance`、`difference_reason`、`response_date`、`evidence_ref` |
| 期后回款 | 是（AR） | `date`、`counterparty_id`、`amount`、`invoice_no`、`bank_ref` |
| 期后付款 | 是（AP） | 同上 |
| 合同/发票 | 否 | `counterparty_id`、`invoice_no`、`amount`、`date` |
| 试算平衡表 | 是 | 1122 应收账款、2202 应付账款 |

**总体与抽样**：

- 总体：审计期间末所有未结清发票/往来项目。
- 规则抽样，可复现：
  1. 余额 ≥ 实际执行重要性的项目 100% 入选；
  2. 其余项目按 `seed = hash(task_id + procedure_id)` 随机抽取 10%，最少 3 项、最多 20 项；
  3. 账龄超过 180 天、贷方余额（AR）、借方余额（AP）全部入选；
  4. 抽样方法与种子写入底稿。
- 第一包不做统计抽样，不声称样本可推断总体；结论只覆盖已测试项目。

**函证流程**：

1. 从账龄表汇总出函证清单，核对清单余额与账龄表合计。
2. 通过 `confirmations` MCP 发送询证函（mock），记录 `confirmation_id`、发送时间、联系人。
3. 收取回函：`matched`、`difference`、`no_response`、`partial`。
4. 差异必须有：差异金额、原因、证据、处理建议（调整/不调整/待查）。
5. 未回函必须执行替代程序：期后回款/付款、合同/发票核对、发运/验收记录；至少一项有证据。
6. 部分回函按已回函部分确认，未回函部分转替代程序。

**账龄重算**：

- 以 `period_end` 为基准，按 `invoice_date` 或 `due_date` 重算账龄区间。
- 与客户提供的账龄表逐项比较；区间合计与总额必须勾稽。
- 账龄区间：`current`、`1-30`、`31-60`、`61-90`、`91-180`、`>180`。

**期后结算**：

- 在 `period_end` 之后、`cutoff_date` 之前匹配回款/付款。
- 匹配优先级：发票号 + 金额；对方名称 + 金额；金额 + 日期 ±7 天。
- 部分匹配记录已收/已付金额，剩余余额仍作为未结算。
- 匹配结果用于支持存在性和计价，不自动冲销账面余额。

**复核规则**：

| 规则 | 条件 | 级别 | 可重试 |
| --- | --- | --- | --- |
| `AR_AP_TB_TIE` | 账龄表合计与试算平衡表余额不一致 | blocking | 否 |
| `AR_AP_DUPLICATE_ITEM` | 同一发票/项目重复 | blocking | 否 |
| `AR_AP_NEGATIVE_BALANCE` | AR 贷方余额或 AP 借方余额 | warning | 否 |
| `AR_AP_AGING_TOTAL_MISMATCH` | 账龄区间合计 ≠ 余额合计 | blocking | 否 |
| `AR_AP_AGING_BUCKET_MISMATCH` | 单项重算区间与提供区间不一致 | warning | 否 |
| `AR_AP_CONFIRM_COVERAGE` | 抽样项目未全部发函 | blocking | 是（工具错误时） |
| `AR_AP_CONFIRM_DIFF` | 回函差异未解释或无证据 | blocking | 否 |
| `AR_AP_CONFIRM_DIFF_SMALL` | 差异 ≤ trivial 且已记录 | warning | 否 |
| `AR_AP_NO_RESPONSE_NO_ALT` | 未回函且无替代程序/证据 | blocking | 否 |
| `AR_AP_NO_RESPONSE_ALT` | 未回函但替代程序充分 | warning | 否 |
| `AR_AP_SUBSEQUENT_UNMATCHED` | 期后结算无法匹配且金额 > trivial | warning | 否 |
| `AR_AP_CUTOFF` | 期后结算日期晚于截止日 | warning | 否 |
| `AR_AP_AGGREGATE_OVER_PM` | 未更正差异合计 > 实际执行重要性 | blocking | 否 |
| `AR_AP_TOOL_ERROR` | MCP 读取/发送/回函失败 | blocking | 是 |

**验收样例**：AR 5 个客户、AP 4 个供应商；其中 AR 1 个差异 30,000 已解释、1 个未回函但期后回款支持、1 个账龄区间错、1 个贷方余额；AP 1 个差异 25,000 未解释、1 个未回函无替代程序。预期：未解释 AP 差异与无替代程序阻断；AR 已解释差异/期后回款通过；账龄错与贷方余额提示；修正后通过。

### 4.3 银行日记账与银行对账单核对

**目标**：验证银行存款账面余额与银行对账单余额，识别未达账项并形成调节表。

**认定**：存在性、完整性、计价与分摊。

**输入**：

| 数据集 | 必需 | 关键字段 |
| --- | --- | --- |
| 银行存款日记账 | 是 | `date`、`account_id`、`voucher_no`、`description`、`debit`、`credit`、`balance` |
| 银行对账单 | 是 | `date`、`description`、`debit`、`credit`、`balance`、`bank_ref` |
| 银行账户表 | 是 | `account_id`、`bank_name`、`account_no`、`book_balance`、`account_status` |
| 试算平衡表 | 是 | 1002 银行存款 |
| 银行函证结果 | 否 | 可与对账单余额交叉核对 |

**标准化**：

- 金额统一为正数，用 `direction=debit|credit` 表示方向；日记账「收入」映射为 `credit`（银行视角）或按账户视角明确配置，避免借贷方向混淆。
- 日期统一 ISO；余额列只用于期末核对，不参与逐笔匹配。
- 缺失 `voucher_no`/`bank_ref` 时只用日期 + 方向 + 金额匹配，并在底稿标记「参考号缺失」。

**匹配算法（第一版）**：

1. 精确匹配：日期、方向、金额、参考号（若双方都有）。
2. 日期 + 方向 + 金额精确匹配。
3. 日期 ±3 天 + 方向 + 金额匹配。
4. 每个项目最多匹配一次；同金额多笔按日期和参考号稳定排序，避免重复匹配。
5. 不做模糊文本匹配；无法匹配的项目进入未达账项，由人工判断。

**调节表**：

- 银行对账单期末余额 + 企业已收银行未收 - 企业已付银行未付 = 调整后银行余额。
- 企业账面期末余额 + 银行已收企业未收 - 银行已付企业未付 = 调整后企业余额。
- 两者差异 > `trivial_threshold` 且无解释 → blocking。
- 未达账项按账龄标记：> 90 天 warning，> 180 天 blocking。
- 注销账户：账面余额必须为 0，且需有注销证明；否则 blocking。

**复核规则**：

| 规则 | 条件 | 级别 | 可重试 |
| --- | --- | --- | --- |
| `BR_MISSING_STATEMENT` | 有账面账户但无对账单 | blocking | 否 |
| `BR_OPENING_MISMATCH` | 期初余额不一致 | blocking | 否 |
| `BR_ENDING_MISMATCH` | 期末余额不一致且调节后仍不相等 | blocking | 否 |
| `BR_UNRECONCILED_ITEM` | 未达账项 > trivial 且无解释/证据 | blocking | 否 |
| `BR_OUTSTANDING_AGED` | 未达账项 > 90 天 | warning | 否 |
| `BR_OUTSTANDING_STALE` | 未达账项 > 180 天 | blocking | 否 |
| `BR_DUPLICATE_MATCH` | 同一项目被重复匹配 | blocking | 否 |
| `BR_CLOSED_ACCOUNT_BALANCE` | 注销账户账面/对账单余额不为 0 | blocking | 否 |
| `BR_TB_TIE` | 日记账期末合计与试算平衡表 1002 不一致 | blocking | 否 |
| `BR_TOOL_ERROR` | MCP 读取/解析失败 | blocking | 是 |

**验收样例**：沿用现有三个账户；工行完全匹配；建行有 50,000 贷款利息企业未入账；招行为注销账户。再增加一笔企业已付银行未付 80,000、一笔银行已收企业未收 20,000。预期：建行 50,000 与未达账项进入例外；调节后余额相等则通过；无法解释则阻断；注销账户余额为 0 才通过。

### 4.4 任务级交叉勾稽

| 规则 | 条件 | 级别 |
| --- | --- | --- |
| `CROSS_TB_TOTAL` | 各程序子台账合计与试算平衡表对应科目不一致 | blocking |
| `CROSS_CONFIRM_AGING` | 函证清单余额不在账龄表中，或账龄表项目未纳入总体 | blocking |
| `CROSS_BANK_CONFIRM_REC` | 银行对账单期末余额与银行函证回函余额不一致 | blocking |
| `CROSS_EVIDENCE_MISSING` | 结论段落缺少证据引用 | blocking |
| `CROSS_WORKPAPER_INCOMPLETE` | 程序缺少签认或必填章节 | blocking |
| `CROSS_SHEET_FORMAT` | 提示单必填字段/金额/日期格式不合法 | blocking |

## 5. 目标架构

### 5.1 专员接口与注册表

```python
# app/specialists/base.py
from dataclasses import dataclass, field
from typing import Any, Protocol

@dataclass
class SpecialistContext:
    db: Any
    settings: Any
    task: dict[str, Any]
    engagement: dict[str, Any]
    procedure: dict[str, Any]
    attempt: int
    citations: list[dict[str, Any]]

@dataclass
class SpecialistResult:
    status: str                      # succeeded | failed | partial
    summary: str
    workpaper_sections: list[dict[str, Any]]
    findings: list[dict[str, Any]] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    samples: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    result_json: dict[str, Any] = field(default_factory=dict)

class Specialist(Protocol):
    name: str
    area: str
    def plan(self, intent: dict[str, Any], engagement: dict[str, Any]) -> list[dict[str, Any]]: ...
    def execute(self, ctx: SpecialistContext) -> SpecialistResult: ...
    def review(self, ctx: SpecialistContext, result: SpecialistResult) -> list[dict[str, Any]]: ...
```

注册表：

```python
# app/specialists/registry.py
SPECIALISTS: dict[str, Specialist] = {
    "fixed_assets": FixedAssetSpecialist(),
    "ar_ap_confirmation": ArApConfirmationSpecialist(),
    "bank_reconciliation": BankReconciliationSpecialist(),
    "bank_confirmation": LegacyBankConfirmationSpecialist(),  # 包 V1
}
```

规则：

- `dispatch` 必须校验计划中的每个 `specialist` 都已注册；未知专员不允许静默跳过。
- 每个专员只声明自己需要的输入数据集；缺少必需数据时，程序状态为 `blocked_missing_data`，不执行。
- 专员不直接读写上传文件；统一通过 MCP 工具取数。
- 专员不直接改任务状态；由图节点统一写 `audit_tasks` / `agent_runs` / `audit_events`。

### 5.2 LangGraph 改造

复杂任务新增程序循环，简单任务保持原路径：

```mermaid
stateDiagram-v2
  [*] --> ReceiveReport
  ReceiveReport --> ClassifyIntent
  ClassifyIntent --> RetrieveStandards: simple
  ClassifyIntent --> DecomposeTask: complex
  DecomposeTask --> AwaitPlanConfirmation
  AwaitPlanConfirmation --> Dispatch: confirmed
  AwaitPlanConfirmation --> DecomposeTask: edit
  Dispatch --> RetrieveStandards
  RetrieveStandards --> RunProcedure: complex
  RunProcedure --> ReviewProcedure
  ReviewProcedure --> AdvanceProcedure: pass
  ReviewProcedure --> RetryProcedure: fail & retryable & retry < 2
  ReviewProcedure --> HumanGate: fail & exhausted / non-retryable
  RetryProcedure --> RetrieveStandards
  AdvanceProcedure --> RetrieveStandards: more procedures
  AdvanceProcedure --> Aggregate: done
  Aggregate --> CrossFoot
  CrossFoot --> ReviewTask
  ReviewTask --> Summarize: pass
  ReviewTask --> RetryProcedure: fail & retryable & retry < 2
  ReviewTask --> HumanGate: fail & exhausted
  HumanGate --> RetrieveStandards: rerun
  HumanGate --> Summarize: resolve
  HumanGate --> [*]: cancel
  RetrieveStandards --> ReviewSimple: simple
  ReviewSimple --> Summarize: pass
  ReviewSimple --> RetrieveStandards: fail & retry < 2
  ReviewSimple --> HumanGate: fail & exhausted
  Summarize --> AwaitSheetConfirmation
  AwaitSheetConfirmation --> Export: approve
  AwaitSheetConfirmation --> Summarize: edit
  AwaitSheetConfirmation --> RunProcedure: reject & rerun
  Export --> [*]
```

状态字段新增：

```python
class AuditState(TypedDict, total=False):
    # V1 fields ...
    active_procedure_id: str
    procedure_index: int
    procedure_results: dict[str, dict[str, Any]]
    procedure_citations: dict[str, list[dict[str, Any]]]
    procedure_retry_counts: dict[str, int]
    retry_targets: list[str]
    workpapers: list[dict[str, Any]]
```

节点契约：

| 节点 | 输入 | 输出 | 失败/分支 |
| --- | --- | --- | --- |
| `dispatch` | 确认后的 plan | `audit_procedures` 记录、`active_procedure_id`、`procedure_index=0` | 未知专员 → 计划打回/人工 |
| `retrieve_standards` | 当前程序目标 + 任务问题 | 当前程序 citations | 无命中 → 该程序不生成结论，标记 `no_evidence` |
| `run_procedure` | 当前程序 + 数据 + citations | `SpecialistResult`、`procedure_results` | 工具错误 → 程序级 retry |
| `review_procedure` | 程序结果 | 程序 findings、workpaper 状态 | 通过/重试/人工 |
| `advance_procedure` | 程序索引 | 下一个 `active_procedure_id` | 全部完成 → aggregate |
| `aggregate` | 全部程序结果 | 汇总结果 | 缺结果 → 待补 |
| `cross_foot` | 程序结果 + 报表 | 交叉勾稽 findings | 失败 → review_task |
| `review_task` | 全部 findings | 任务级 review | 通过/重试/人工 |
| `human_gate` | 阻断上下文 | rerun/resolve/cancel | 人工中断 |
| `summarize` | 已通过结果 | 7 段提示单 + 底稿 | 生成失败 → 保留 JSON |

重试语义：

- `auto_retry_count` 仍保留为任务级总计数；新增 `procedure_retry_counts` 按程序计数，每个程序最多 2 次。
- 只有 `retryable=true` 的阻断发现才触发自动重试；数据错误、政策不符、差异未解释直接转人工。
- 人工 `rerun` 重置目标程序的自动重试计数，并重新执行该程序；其他已完成程序不重跑，除非人工要求。
- `review_task` 的交叉勾稽失败优先重试 findings 指向的程序；无法定位到程序时，重试全部未通过程序。

### 5.3 工作底稿模型

每份底稿固定 9 段：

| key | 标题 | 内容 |
| --- | --- | --- |
| `procedure_info` | 1. 程序信息 | 程序名称、审计领域、认定、风险等级、执行人、日期 |
| `objective_criteria` | 2. 目标与依据 | 审计目标、准则引用、项目组要求 |
| `population_completeness` | 3. 总体与完整性 | 总体来源、条数、金额、与报表/台账勾稽 |
| `sampling` | 4. 抽样 | 方法、种子、总体、样本量、样本清单、选择理由 |
| `test_results` | 5. 执行结果 | 测算/函证/对账结果、汇总表、逐项表 |
| `exceptions` | 6. 例外与处理 | 例外编号、金额、原因、证据、处理建议、状态 |
| `evidence` | 7. 证据清单 | 文件/回函/计算快照、来源、哈希、取得时间 |
| `conclusion` | 8. 结论草稿 | 是否可支持目标、未解决事项、对提示单的影响 |
| `signoff` | 9. 编制与复核 | 编制人、复核人、审计师签认、日期、意见 |

底稿状态机：

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> pending_review: submit
  pending_review --> returned: blocking findings
  pending_review --> passed: rule pass
  returned --> draft: rerun
  passed --> signed_off: human signoff
  signed_off --> superseded: task rerun
  passed --> superseded: task rerun
  signed_off --> [*]
  superseded --> [*]
```

规则：

- 数字结果只读；叙述、结论、处理建议可编辑。
- 编辑后底稿回到 `pending_review`，重新跑该程序规则。
- 任务级提示单确认时，默认对全部 `passed` 底稿执行批量签认；单份底稿也可单独签认/退回。
- 底稿 JSON 与 XLSX 存入 `data/engagements/{id}/workpapers/`，路径写入 `workpapers` 表。

### 5.4 复核规则引擎

```python
@dataclass
class ReviewFinding:
    code: str
    severity: str          # blocking | warning | info
    message: str
    procedure_id: str | None
    workpaper_id: str | None
    evidence_ref: str | None
    amount: float | None
    retryable: bool = False

class ReviewRule(Protocol):
    code: str
    def evaluate(self, ctx: SpecialistContext, result: SpecialistResult) -> list[ReviewFinding]: ...
```

- 程序级规则由专员 `review()` 返回；任务级交叉规则在 `review_task` 统一执行。
- 规则必须确定性、可单测；不得调用 LLM。
- 所有金额比较使用 `Decimal`，容差 0.005。
- `findings` 落库时保留 `procedure_id`、`workpaper_id`、`amount`、`retryable`，便于 UI 定位和重试。

### 5.5 MCP 工具改造

**`erp_excel` 新增只读工具**：

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `read_asset_register` | `engagement_id`, `asset_type?` | 资产台账行、列映射、警告 |
| `read_asset_policy` | `engagement_id` | 类别政策行 |
| `read_aging` | `engagement_id`, `kind` (`ar`/`ap`) | 账龄行、合计、警告 |
| `read_confirmation_items` | `engagement_id`, `kind` | 函证清单行 |
| `read_subsequent_settlements` | `engagement_id`, `kind` | 期后回款/付款行 |
| `read_trial_balance` | 已有 | 已有 |
| `read_journal` | 已有 | 已有 |
| `read_bank_statement` | 已有 | 已有 |

**新增 `confirmations` MCP Server**：

| 工具 | 参数 | 返回 |
| --- | --- | --- |
| `list_items` | `engagement_id`, `kind` | 待函证项目与账面余额 |
| `send` | `engagement_id`, `item_ids`, `procedure_id` | `confirmation_id`、发送时间 |
| `get_responses` | `engagement_id`, `confirmation_ids`, `attempt` | 状态、回函金额、差异、原因、证据 |
| `reset` | `engagement_id`, `scenario` | 重置 mock 状态 |

规则：

- 第一包只把 AR/AP 接到新 `confirmations`；银行仍用 `bank_mock`，避免破坏 V1 验收。
- 回函状态沿用 `matched / difference / no_response / partial`。
- mock 场景支持：`clean`、`differences`、`no_response`、`tool_error`、`persistent_difference`；用于验收复现。
- 所有工具返回统一错误信封；`retryable` 决定程序级自动重试。
- 记录每次工具调用的 `server/tool/arguments/status/duration` 到 `audit_events`，不记录敏感内容。

### 5.6 数据模板与校验

新增下载模板（建议由 `GET /api/engagements/{id}/templates` 打包）：

| 文件 | 格式 | 必需列 |
| --- | --- | --- |
| `固定资产及无形资产台账.xlsx` | XLSX | `资产编号,资产类型,资产名称,类别,购置日期,原值,残值率,使用月数,折旧方法,期初累计折旧,本期账面折旧,本期新增,本期处置,处置日期,期初账面净值,盘点状态` |
| `折旧摊销政策.xlsx` | XLSX | `类别,折旧方法,使用月数,残值率,生效日期` |
| `应收账龄表.xlsx` | XLSX | `项目编号,客户编号,客户名称,发票号,开票日期,到期日,余额,币种`；可选 `账龄区间` |
| `应付账龄表.xlsx` | XLSX | `项目编号,供应商编号,供应商名称,发票号,开票日期,到期日,余额,币种`；可选 `账龄区间` |
| `往来函证清单.xlsx` | XLSX | `项目编号,类型,对方编号,对方名称,联系人,联系地址,账面余额,是否选中,选择理由` |
| `期后回款.csv` | CSV | `日期,客户编号,金额,发票号,银行流水号` |
| `期后付款.csv` | CSV | `日期,供应商编号,金额,发票号,银行流水号` |
| `银行存款日记账.csv` | CSV | 沿用 V1：`日期,账户ID,摘要,收入,支出,余额`；可加 `凭证号,对方户名` |
| `银行对账单_*.csv` | CSV | 沿用 V1：`日期,摘要,收入,支出,余额`；可加 `银行流水号` |

可选列 `账龄区间` 的允许值：`未到期`、`1-30天`、`31-60天`、`61-90天`、`91-180天`、`180天以上`；用于与按到期日重算的账龄逐项比对。

校验：

- 必需文件缺失 → 程序 `blocked_missing_data`，计划页显示缺什么。
- 必需列缺失 → 解析失败，返回列名与期望列名。
- 唯一键重复、日期非法、金额非数字 → `blocking` 输入错误，不进入计算。
- 未知列 → warning，忽略并在底稿记录。
- 表内合计与试算平衡表不一致 → 进入程序例外，不直接拒绝上传。
- 所有金额按 `Decimal` 解析；空值按 0 处理但记录 warning。
- 原始文件只读；解析产物与证据哈希写入 `evidence`。

### 5.7 API 改造

保持现有接口不变，新增：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/engagements/{id}/data-requirements` | 当前项目需要哪些数据集、是否齐备 |
| `GET` | `/api/engagements/{id}/templates` | 下载数据模板压缩包 |
| `GET` | `/api/tasks/{id}/procedures` | 程序列表、状态、重试次数 |
| `GET` | `/api/tasks/{id}/workpapers` | 底稿摘要列表 |
| `GET` | `/api/workpapers/{id}` | 底稿详情（9 段 + 样本 + 证据 + 例外） |
| `PUT` | `/api/workpapers/{id}` | 编辑叙述/结论/处理建议（数字只读） |
| `POST` | `/api/workpapers/{id}/signoff` | 单份底稿签认 |
| `POST` | `/api/workpapers/{id}/reject` | 退回底稿并触发程序重跑 |
| `POST` | `/api/workpapers/{id}/evidence` | 上传补充证据 |
| `POST` | `/api/tasks/{id}/workpapers/export` | 导出整套底稿 XLSX + JSON |
| `POST` | `/api/tasks/{id}/procedures/{procedure_id}/rerun` | 人工只重跑某个程序 |

`GET /api/tasks/{id}` 扩展返回：

```json
{
  "procedures": [
    {
      "id": "proc_fa_1",
      "specialist": "fixed_assets",
      "status": "passed",
      "retry_count": 0,
      "workpaper_id": "wp_...",
      "summary": "测试 6 项资产，发现 2 项例外"
    }
  ],
  "workpapers": [{"id": "wp_...", "status": "signed_off", "version": 1}]
}
```

计划确认：

- `POST /api/tasks/{id}/plan` 接受 `procedures[]`，每个必须有已注册 `specialist`。
- 编辑计划时校验参数：`kind`、`asset_type`、`scope`、`materiality` 等白名单字段。
- 未知 specialist 或缺少必需参数 → 409/400，不进入执行。

### 5.8 UI 改造

仍保持单页五步，不引入路由：

1. **上传资料**：显示每个程序的数据要求、模板下载、解析/校验状态；缺文件时标红。
2. **任务确认**：程序卡片展示 specialist、目标、输入、风险、重要性；可编辑程序参数，不可编辑金额。
3. **运行**：按程序分组的步骤时间线；显示工具调用、重试次数、当前程序；SSE 事件增加 `procedure.*`。
4. **审核**：左侧程序列表，右侧底稿 9 段；顶部显示阻断项；支持查看样本、证据、例外；可退回单个程序。
5. **提示单**：保留 7 段汇总；新增「导出整套底稿」；显示每份底稿签认状态。

交互约束：

- 数字结果不可编辑；叙述/结论/处理建议可编辑。
- 阻断项必须逐条处理：补充证据、修改结论、转人工说明，不能一键忽略。
- 所有人工动作写入审计轨迹。
- 移动端只保证可查看，不保证完整编辑。

### 5.9 导出

`POST /api/tasks/{id}/workpapers/export` 生成：

```text
audit_workpapers_{task_id}_{version}.xlsx
├── 汇总                 # 7 段提示单 + 程序状态
├── 固定资产             # 程序底稿
├── 应收                 # 程序底稿
├── 应付                 # 程序底稿
├── 银行核对             # 程序底稿
├── 例外清单             # 全部程序例外
├── 证据索引             # 文件/回函/计算快照 + 哈希
└── 准则引用             # 引用条款
```

同时输出 JSON sidecar，保留 `result_json`、样本、规则结果和签认信息。V1 的单提示单导出继续保留；新导出不替代它。

## 6. 数据库改造

### 6.1 新增核心表

```sql
CREATE TABLE IF NOT EXISTS audit_procedures (
  id TEXT PRIMARY KEY,
  engagement_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  plan_version INTEGER NOT NULL,
  specialist TEXT NOT NULL,
  area TEXT NOT NULL,
  objective TEXT NOT NULL,
  assertions_json TEXT,
  risk_level TEXT NOT NULL DEFAULT 'medium',
  materiality_json TEXT,
  status TEXT NOT NULL DEFAULT 'planned',
  order_index INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workpapers (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  task_id TEXT NOT NULL,
  version INTEGER NOT NULL,
  template_version TEXT NOT NULL DEFAULT 'procedure-v1',
  status TEXT NOT NULL DEFAULT 'draft',
  conclusion TEXT,
  prepared_by TEXT,
  reviewed_by TEXT,
  signed_off_by TEXT,
  signed_off_at TEXT,
  json_path TEXT,
  xlsx_path TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workpaper_sections (
  id TEXT PRIMARY KEY,
  workpaper_id TEXT NOT NULL,
  section_key TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  "order" INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS procedure_results (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  attempt INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  summary TEXT,
  result_json TEXT NOT NULL,
  evidence_refs_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  workpaper_id TEXT,
  kind TEXT NOT NULL,
  source TEXT NOT NULL,
  file_path TEXT,
  sha256 TEXT,
  description TEXT,
  obtained_at TEXT,
  metadata_json TEXT
);

CREATE TABLE IF NOT EXISTS sample_plans (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  population_size INTEGER NOT NULL,
  population_amount REAL NOT NULL,
  method TEXT NOT NULL,
  seed TEXT NOT NULL,
  sample_size INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sample_items (
  id TEXT PRIMARY KEY,
  sample_id TEXT NOT NULL,
  item_type TEXT NOT NULL,
  item_ref TEXT NOT NULL,
  amount REAL,
  selected_reason TEXT,
  result_status TEXT
);

CREATE TABLE IF NOT EXISTS exceptions (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  workpaper_id TEXT,
  code TEXT NOT NULL,
  severity TEXT NOT NULL,
  amount REAL,
  description TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  resolution TEXT,
  evidence_id TEXT,
  retryable INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signoffs (
  id TEXT PRIMARY KEY,
  workpaper_id TEXT NOT NULL,
  role TEXT NOT NULL,
  actor TEXT NOT NULL,
  decision TEXT NOT NULL,
  comment TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS confirmation_requests (
  id TEXT PRIMARY KEY,
  procedure_id TEXT NOT NULL,
  kind TEXT NOT NULL,
  item_ref TEXT NOT NULL,
  counterparty_name TEXT,
  book_balance REAL,
  status TEXT NOT NULL,
  sent_at TEXT,
  responded_at TEXT,
  confirmed_balance REAL,
  difference REAL,
  difference_reason TEXT,
  evidence_ref TEXT,
  payload_json TEXT
);
```

### 6.2 现有表增量字段

| 表 | 新增字段 | 用途 |
| --- | --- | --- |
| `audit_engagements` | `overall_materiality`, `performance_materiality`, `trivial_threshold`, `materiality_basis` | 重要性 |
| `audit_tasks` | `engine_version` (`legacy`/`v2`) | 新旧链路兼容 |
| `citations` | `procedure_id` | 程序级引用 |
| `findings` | `procedure_id`, `workpaper_id`, `amount`, `retryable` | 定位与重试 |
| `subagent_results` | `procedure_id` | 程序结果 |
| `review_decisions` | `scope` (`task`/`procedure`), `procedure_id` | 复核粒度 |

### 6.3 迁移策略

- 新表使用 `CREATE TABLE IF NOT EXISTS`，随现有 `SCHEMA` 初始化。
- 现有表新增列通过 `PRAGMA table_info` 检查后 `ALTER TABLE ADD COLUMN`，可重复执行。
- 旧任务 `engine_version` 回填为 `legacy`；新任务在 `engine_version` 配置启用时写 `v2`。
- 不删除、不重命名旧表；`bank_accounts`、`bank_confirmations`、`confirmation_responses` 保留给 V1 银行链路。
- 现有提示单、任务、文件、审计轨迹不迁移、不改写。
- 种子数据扩展为「多程序数据集」，但只在空库/新项目生成；不覆盖用户已有文件。

## 7. 兼容与灰度

- `Settings.procedure_engine`：`legacy` / `v2`；默认 `v2`，但旧任务按 `engine_version` 走旧图。
- 简单任务路径不变：`retrieve_standards → review_simple → summarize`。
- V1 银行函证保留为 `LegacyBankConfirmationSpecialist`；新图通过注册表调用，行为与 V1 一致。
- 旧 `GET /api/tasks/{id}/sheet`、`PUT /api/sheets/{id}`、确认/导出接口继续可用。
- 新前端在旧 API 缺字段时降级显示；旧前端不依赖新字段。
- 所有新增表/字段不影响现有 6 个测试。

## 8. 测试与验收

### 8.1 单元测试

- 折旧/摊销：整月法、残值、提足、新增、处置、无形资产、政策不符。
- 账龄：区间边界、跨年、负余额、合计勾稽。
- 函证：匹配/差异/未回函/部分回函；差异解释与替代程序。
- 银行核对：精确匹配、±3 天匹配、重复金额、未达账项、调节表平衡。
- 抽样：金额门槛、随机种子可复现、样本量上下限。
- 规则引擎：每条规则的 blocking/warning/retryable 分支。

### 8.2 集成测试

- 多程序计划 → 程序循环 → 每份底稿 → 汇总提示单。
- 单程序失败 → 只重试该程序；其他程序结果保留。
- 非可重试错误 → 直接 `awaiting_human`，不浪费 2 次重试。
- 任务级交叉勾稽失败 → 定位程序重试或转人工。
- 底稿编辑 → 重新复核 → 签认 → 导出。
- 旧银行链路回归：3 个账户、差异、未回函、重试、人工、导出仍通过。

### 8.3 验收剧本

| 编号 | 场景 | 预期 |
| --- | --- | --- |
| P1-A1 | 固定资产全部正确 | 底稿通过，提示单含汇总，导出含固定资产 sheet |
| P1-A2 | 固定资产少提 12,000 | `FA_RECALC_DIFF` 阻断；人工修正后重跑通过 |
| P1-A3 | 资产政策年限不符 | `FA_POLICY_MISMATCH` 阻断；补充政策依据后通过 |
| P1-B1 | AR/AP 函证全部相符 | 底稿通过，样本与回函证据完整 |
| P1-B2 | AP 差异 25,000 未解释 | `AR_AP_CONFIRM_DIFF` 阻断；人工解释后通过 |
| P1-B3 | AR 未回函但期后回款支持 | 替代程序充分，warning 通过 |
| P1-B4 | 账龄区间错、贷方余额 | 账龄/负余额 warning，不阻断 |
| P1-C1 | 银行对账全部匹配 | 底稿通过，调节表平衡 |
| P1-C2 | 建行 50,000 利息未入账 | 未达账项例外；人工解释/调整后通过 |
| P1-C3 | 注销账户余额不为 0 | `BR_CLOSED_ACCOUNT_BALANCE` 阻断 |
| P1-D1 | 三程序同时执行 | 三份底稿 + 汇总提示单 + 整套导出 |
| P1-D2 | 一个程序阻断、其余通过 | 任务 `awaiting_human`；只重试/处理失败程序 |
| P1-D3 | 证据缺失 | `CROSS_EVIDENCE_MISSING` 阻断，不能导出 |

### 8.4 回归门槛

- 现有 `tests/test_acceptance.py` 6/6 通过。
- 现有 V1 简单任务、银行函证、提示单确认/导出、mock reset 不变。
- 新增测试不依赖真实网络、真实模型、真实客户数据。
- 导出 XLSX 能被 openpyxl 重新打开；金额格式为两位小数；日期为 ISO 或 Excel 日期。

## 9. 实施拆分

建议分三批合并，避免一次性大爆炸：

| 批次 | 内容 | 退出条件 |
| --- | --- | --- |
| 1A 基座 | 表结构、专员接口/注册表、程序循环、底稿服务、模板与校验 | 多程序空跑通过；旧测试 6/6 |
| 1B 固定资产 | 固定资产专员、折旧测算、规则、种子数据、底稿 | P1-A1~A3 通过 |
| 1C 往来与银行 | AR/AP 函证/账龄/期后、银行核对、通用 confirmations MCP | P1-B/C 通过 |
| 1D 汇总与 UI | 整套导出、底稿 UI、签认、验收剧本 | P1-D 通过；全套回归 |

Issue 拆分：

| 编号 | 标题 | 依赖 |
| --- | --- | --- |
| 01 | 领域术语、表结构、增量迁移 | — |
| 02 | 数据模板、解析校验、种子数据扩展 | 01 |
| 03 | 专员接口、注册表、程序循环图 | 01 |
| 04 | 通用确认 MCP Server 与客户端 | 02 |
| 05 | 固定资产/无形资产专员 | 02, 03 |
| 06 | 应收/应付专员 | 02, 03, 04 |
| 07 | 银行核对专员 | 02, 03 |
| 08 | 底稿服务、规则引擎、任务级勾稽 | 01, 03 |
| 09 | 底稿 API、签认、整套导出 | 08 |
| 10 | UI 程序列表/底稿/证据/签认 | 09 |
| 11 | 验收剧本、运行手册、回归 | 05, 06, 07, 10 |

## 10. 风险与取舍

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 第一包范围过大 | 迟迟不能交付 | 分 1A/1B/1C/1D；先固定资产，再往来，再银行 |
| 数据模板负担重 | 用户不愿填 | 提供模板与合成数据生成器；缺数据时明确提示 |
| 折旧口径争议 | 结果不可信 | 默认整月法，政策表可覆盖；底稿记录口径与公式版本 |
| 账龄/函证抽样被误解为统计抽样 | 结论过度外推 | 底稿明确「规则抽样，不推断总体」 |
| 银行匹配误配 | 漏报未达账项 | 只做精确/±3 天匹配；不做模糊匹配；未匹配全部进例外 |
| 数据错误自动重试无效 | 浪费时间 | 区分 retryable；数据错误直接人工 |
| 底稿与提示单混淆 | 用户以为提示单就是底稿 | 术语表与 UI 明确区分；提示单只做汇总 |
| 真实数据安全 | 数据泄露 | 第一包只允许合成数据；真实数据需先做认证/加密/隔离 |
| LLM 编造结论 | 审计风险 | 计算与规则全确定性；LLM 只做叙述草稿，且必须引用证据 |
| MCP 会话开销 | 多程序变慢 | 复用长连接/批量读取；限制样本量 |

## 11. 待确认决策

以下决策会改变实现范围，建议在开工前确认；每项都给了推荐答案。

确认记录（2026-12-07）：

- Q1 已确认：按 1A→1B→1C→1D 的顺序推进。
- Q2 已确认：一个程序一份底稿。
- Q5 已确认：只重试 `retryable` 错误；数据差异直接转人工。
- Q4、Q8 未单独回复，按推荐答案执行：折旧默认整月法；底稿数字只读、叙述可编辑。若需调整，在 1A 开工前提出。
- 其余决策按推荐答案执行。

**Q1 第一包范围**：三个程序一起做，还是先做固定资产？
推荐：设计覆盖三个程序，实施按 1A→1B→1C 分批；第一批可交付先验收固定资产。

**Q2 底稿粒度**：一份任务一份底稿，还是一个程序一份底稿？
推荐：一个程序一份底稿；任务级只保留 7 段提示单。这样复核、重试、签认都能定位。

**Q3 抽样方法**：规则抽样还是统计抽样？
推荐：第一包规则抽样（金额门槛 + 随机 + 高风险全选），不声称统计推断；统计抽样后续单独做。

**Q4 固定资产折旧口径**：整月法还是按天/按月比例？
推荐：整月法（购入当月计提、处置当月不提），并允许政策表按类别覆盖；底稿记录口径。

**Q5 自动重试策略**：所有阻断都重试 2 次，还是只重试可重试错误？
推荐：只重试 `retryable`（工具/解析/临时错误）；数据差异直接转人工，避免无效重跑。保留 V1 银行链路原有行为。

**Q6 银行对账匹配**：是否做模糊匹配？
推荐：不做。精确匹配 + 日期 ±3 天 + 金额/方向；未匹配全部进未达账项，由人工判断。

**Q7 函证回函来源**：只用 mock，还是支持回函 CSV？
推荐：两者都支持。demo 用 mock；真实演练可用回函 CSV 导入，便于离线复现。

**Q8 底稿编辑深度**：全字段可编辑，还是数字只读、叙述可编辑？
推荐：数字只读，叙述/结论/处理建议可编辑；编辑后重新跑规则，防止改数绕过复核。

**Q9 旧银行链路**：保留还是迁移到新底稿模型？
推荐：保留 `bank_mock` + V1 银行专员作为兼容路径；第一包不迁移，避免破坏现有验收。

**Q10 真实数据边界**：第一包是否允许真实客户数据？
推荐：不允许。继续只用合成数据；真实数据需要先做登录、权限、加密、租户隔离和归档策略。

## 12. 确认后的落盘动作

已完成（2026-12-07）：

1. 更新 `GLOSSARY.md`：新增「审计程序、审计工作底稿、审计证据、抽样总体、样本、例外、签认、实际执行重要性、明显微小错报临界值」，明确「提示单 ≠ 底稿」。
2. 新增 ADR：
   - `docs/adr/0006-procedure-level-workpapers.md`：为什么程序级底稿、为什么数字只读。
   - `docs/adr/0007-specialist-registry.md`：为什么注册表 + 程序循环，而不是固定节点。
3. 按 §9 拆 `.scratch/annual-audit-package-1/issues/01-*.md` 到 `11-*.md`。

下一步：按 §9 分批实现，第一票为 `issues/01-domain-schema-migration.md`；每批先跑旧测试，再跑新增验收。
