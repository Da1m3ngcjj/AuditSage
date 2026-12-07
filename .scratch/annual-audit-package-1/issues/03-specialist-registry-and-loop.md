# 03 专员接口、注册表与程序循环图

Status: ready-for-human
Type: task
Depends: 01
Design: [spec.md](../spec.md)

## 目标

把固定的 `bank_specialist` 节点升级为可注册、可循环、可按程序重试的专员执行框架。

## 范围

- 新增 `app/specialists/base.py`：
  - `SpecialistContext`
  - `SpecialistResult`
  - `Specialist` Protocol（`name`、`area`、`plan`、`execute`、`review`）
- 新增 `app/specialists/registry.py`：注册 `fixed_assets`、`ar_ap_confirmation`、`bank_reconciliation`、`bank_confirmation`。
- 将 V1 银行专员包装为 `LegacyBankConfirmationSpecialist`，保持现有输出契约。
- 扩展 `AuditState`：
  - `active_procedure_id`
  - `procedure_index`
  - `procedure_results`
  - `procedure_citations`
  - `procedure_retry_counts`
  - `retry_targets`
  - `workpapers`
- 改造 `app/agents/graph.py`：
  - `dispatch` 校验计划中每个 specialist 已注册，未知专员拒绝执行；
  - 新增 `run_procedure`、`review_procedure`、`advance_procedure`、`review_task`；
  - 每个程序执行前按该程序目标检索准则；
  - 每个程序最多自动重试 2 次，只重试 `retryable` 阻断；
  - 全部程序结束后进入 `aggregate → cross_foot → review_task`；
  - 简单任务路径保持 `retrieve_standards → review_simple → summarize`。
- `findings` 落库时写入 `procedure_id`、`workpaper_id`、`amount`、`retryable`。

## 退出条件

- 用两个 fake specialist 验证：顺序执行、单程序失败只重试该程序、全部完成后汇总。
- 未知 specialist 的计划不能确认执行。
- V1 简单任务、银行函证、重试、人工升级、提示单链路全部回归通过。
- 现有 6 个测试通过。

## 备注

这一票只搭框架，不实现三个真实专员；真实专员在 05/06/07。

## 结果

- 新增 `app/specialists/`：`base.py`（`SpecialistContext`/`SpecialistResult`/`Specialist` Protocol、JSON 安全转换）、`registry.py`（四个专员：三个 `PendingSpecialist` 占位 + `LegacyBankConfirmationSpecialist`）、`bank_confirmation.py`（V1 银行逻辑平移，finding code 与消息保持不变，`CROSS_FOOT_BANK_DIFFERENCE` 保持可重试）、`placeholders.py`（未实现专员返回 `SPECIALIST_NOT_IMPLEMENTED` 阻断）、`__init__.py`。
- `AuditState` 扩展上述字段，另加 `procedure_review`、`procedure_decision`、`procedures_done`、`dispatch_error`。
- `app/agents/graph.py`：新增 `run_procedure → review_procedure → advance_procedure` 循环与 `aggregate → cross_foot → review_task`；简单路径改为 `retrieve_standards → review_simple → summarize`；`dispatch` 在计划确认与执行两处校验专员注册，未知专员触发 `plan.rejected` 并重新进入计划确认。
- 重试语义：仅 `retryable` 阻断触发重试；每程序计数 `< 2` 才重试；任务级 `auto_retry_count` 每次重试只加 1；人工 `rerun` 重置目标程序计数并从头执行目标程序。
- 落库：`findings` 写入 `procedure_id`、`workpaper_id`、`amount`、`retryable`；`subagent_results` 写入 `procedure_id`；`review_decisions` 区分 `scope=procedure` 与 `scope=task`；`citations` 按 `procedure_id` 分区并在汇总时合并。
- 清理：整单重跑时 `dispatch` 清除旧程序、finding、复核记录与图内残留状态（`bank_result`/`findings`/`review`/`citations`）；专员失败且只有 warning findings 时补 `SPECIALIST_FAILED` 阻断。
- 测试：新增 `tests/test_procedure_loop.py`（顺序执行+汇总、仅重试失败程序、未知专员拒绝、不可重试立即升级）；`tests/test_acceptance.py` 增加 finding/subagent 的程序维度断言。全套 **19 passed**（原 6 个 V1 测试全部回归通过）。
