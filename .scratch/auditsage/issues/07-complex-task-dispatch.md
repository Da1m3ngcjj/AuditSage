# 07 — Complex task decomposition and dispatch

Status: ready-for-human
Type: implementation
Blocked by: 05

## Context

复杂任务先拆解成专员计划，必须人工确认后才能分发。V1 只支持银行函证。

## Scope

- 意图识别为 `complex` 时生成 `TaskPlan`。
- 计划包含：专员、目标、范围、输入、期望输出。
- 人工确认/编辑/取消；未确认不得执行。
- 未知专员或超范围程序 → 转人工，不假装执行。
- 分发到 `bank_confirmation`（执行由 08 实现）。
- 审计事件：`plan.proposed`、`plan.confirmed`、`task.dispatched`。

## Acceptance criteria

- 剧本 B 的计划卡可确认、编辑、取消。
- 未确认时任务停留在 `awaiting_plan_confirmation`。
- 取消后回到意图确认，不产生专员运行。
- 未知程序不会进入执行。
- 计划版本持久化。

## Out of scope

- 银行函证具体执行、审核、提示单导出。

## References

- [Agent 工作流](../../../docs/agent-workflow.md)
- [领域模型](../../../docs/domain-model.md)
