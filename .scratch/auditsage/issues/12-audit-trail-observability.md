# 12 — Audit trail and observability

Status: ready-for-human
Type: implementation
Blocked by: 01, 05

## Context

审计底稿必须可追溯。本项目需要证明每次 Agent 运行、工具调用、重试、人工操作都留痕。

## Scope

- 只追加 `audit_events`：任务状态、计划确认、工具调用、审核失败、重试、人工操作、导出。
- `agent_runs`：节点、模型、耗时、token、错误、输入/输出快照路径。
- SSE 事件总线与 UI 时间线；页面刷新恢复。
- 请求 ID / run ID 贯穿日志。
- 无遥测、无外联。

## Acceptance criteria

- G10 通过：状态迁移、工具调用、重试、人工操作全部可查。
- 审计事件不可修改；只能追加。
- 页面刷新后事件可恢复。
- 无外部网络请求。
- 可按 `engagement_id` / `task_id` 查询。

## Out of scope

- 生产级日志聚合、指标平台、告警。

## References

- [领域模型](../../../docs/domain-model.md)
- [架构](../../../docs/architecture.md)
