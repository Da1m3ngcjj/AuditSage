# 10 — Prompt sheet model and Excel export

Status: ready-for-human
Type: implementation
Blocked by: 06, 09

## Context

把 Agent 结果变成审计师可确认、可编辑、可导出的「审计工作底稿提示单」。

## Scope

- `PromptSheet` / `PromptSheetSection` JSON Schema。
- 固定 7 章节：项目信息、审计目标与依据、程序与证据、发现/异常、待补事项、结论草稿、复核确认。
- 通用 Excel 模板（`generic-v1`）：字段、金额格式、引用列、待补项。
- 编辑/保存/确认/驳回重跑 API；版本号与 `superseded` 状态。
- 导出前校验：人工确认、引用可解析、必填字段。
- 导出 xlsx + JSON；写审计事件。

## Acceptance criteria

- G09 通过：JSON Schema 合法，XLSX 可打开，7 章节齐全。
- 未确认不能导出。
- 引用以 `[CSA-1312-2010 第七条]` 格式保留。
- 人工编辑后状态与版本正确；驳回生成新版本。
- 金额格式统一为两位小数、千分位。

## Out of scope

- Word/PDF 导出、正式归档格式、客户自定义模板。

## References

- [领域模型](../../../docs/domain-model.md)
- [UI 规格](../../../docs/ui-spec.md)
