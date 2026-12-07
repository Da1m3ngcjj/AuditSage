# 05 — LangGraph state machine and persistence

Status: ready-for-human
Type: implementation
Blocked by: 01

## Context

把流程图落成显式状态机：节点、边、人工中断、检查点、事件流。LLM 之外的控制流必须是确定性代码。

## Scope

- 定义 `TaskState` 与节点/边（见 `docs/agent-workflow.md`）。
- SQLite checkpointer，`thread_id = task_id`。
- `audit_tasks`、`agent_runs`、`audit_events` 持久化。
- 人工中断：计划确认、重试超限、提示单确认。
- SSE 事件总线：`task.status`、`step.*`、`tool.called`、`retry.triggered`、`human.required`、`sheet.ready`、`error`。
- 节点包装：输入/输出快照、耗时、错误、恢复。
- JSON Schema 校验与「只修格式」重试 1 次。

## Acceptance criteria

- 用假节点跑通 simple/complex 两条骨架路径。
- 中断后刷新页面可恢复并继续。
- 每次状态迁移写 `audit_events`。
- 节点失败可记录并重入。
- 无外联。

## Out of scope

- 具体 RAG、银行函证、审核规则。

## References

- [Agent 工作流](../../../docs/agent-workflow.md)
- [领域模型](../../../docs/domain-model.md)
