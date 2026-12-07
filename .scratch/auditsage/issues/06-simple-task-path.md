# 06 — Simple task path

Status: ready-for-human
Type: implementation
Blocked by: 03, 05

## Context

实现「准则问答 → 提示单草稿」的简单任务链路，不触发专员子Agent。

## Scope

- 意图识别为 `simple` 时，走 `RetrieveStandards` → `DraftSheet`。
- 检索 Top-5 条款，生成带引用的提示单草稿。
- 提示单 7 章节骨架；无依据内容进入「待补事项」。
- 无命中时明确返回「未找到依据」，不编造。
- 审计事件：`retrieval.finished`、`sheet.drafted`。
- 审核节点可先用占位实现，待 09 接入。

## Acceptance criteria

- G01/G02/G03 通过。
- 草稿引用含 `[CSA-1312-2010 第七条]`、`[CSA-1131-2022 第十条]`。
- 不产生 `bank_confirmation` AgentRun。
- 无命中时不生成条款引用。
- 提示单 JSON 符合 Schema。

## Out of scope

- 复杂任务、审核重试、Excel 导出。

## References

- [Agent 工作流](../../../docs/agent-workflow.md)
- [验收剧本](../../../docs/acceptance.md)
