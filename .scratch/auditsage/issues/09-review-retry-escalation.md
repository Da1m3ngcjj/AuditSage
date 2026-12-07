# 09 — Review, cross-footing, retry and escalation

Status: ready-for-human
Type: implementation
Blocked by: 05, 06, 08

## Context

审核闸门是本项目的核心：确定性规则先判，LLM 复核补充；失败打回上游，最多 2 次自动重试，超限转人工。

## Scope

- 确定性规则：金额勾稽、账户完整性、差异解释、必填字段、引用可解析。
- LLM 复核：完整性、一致性、引用；输出 `ReviewDecision`。
- `Finding` 分级：blocking / warning / info；规则阻断不可被 LLM 推翻。
- 自动重试：simple → `RetrieveStandards`；complex → `BankSpecialist`；携带 findings。
- 计数上限 2；超限 `HumanEscalation`，提示单 `needs_human`。
- 人工驳回重跑独立计数，不占自动重试额度。
- 审计事件：`review.failed`、`retry.triggered`、`review.passed`、`human.required`。

## Acceptance criteria

- G05/G06/G07/G08 通过。
- 建行 50,000 差异第一次阻断；重试解释后通过；`auto_retry_count=1`。
- 持久差异两次后停止自动重试，进入人工。
- 引用不可解析时阻断。
- 不存在超过 2 次的自动重试或死循环。

## Out of scope

- 提示单 Excel 导出、UI 展示细节。

## References

- [ADR-0003](../../../docs/adr/0003-deterministic-review-gates.md)
- [Agent 工作流](../../../docs/agent-workflow.md)
