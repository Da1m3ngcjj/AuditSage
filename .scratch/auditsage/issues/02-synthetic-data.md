# 02 — Synthetic data and fixtures

Status: ready-for-human
Type: implementation
Blocked by: none

## Context

没有真实审计资料。生成一套可复现的制造业合成数据，覆盖相符、差异、未回函、注销账户等场景。

## Scope

- 生成 `docs/synthetic-data-and-standards.md` 中的 12 个文件：XLSX、CSV、文本 PDF、DOCX。
- 固定 seed `20251205`；所有名称/账号虚构。
- 生成 `manifest.json`（文件名、格式、类别、哈希）。
- 生成银行函证 mock fixtures：matched / difference / no_response / partial。
- 调试开关：`force_persistent_difference`、`force_tool_error`。
- 提供 `bank_mock.reset` 所需的初始状态。

## Acceptance criteria

- 一条命令生成全部文件；重复运行结果一致。
- 银行存款合计 10,950,000.00；短期借款合计 8,000,000.00。
- 建行对账单含 50,000.00 利息扣款，日记账不含。
- 12 个文件均可被对应解析器读取（或明确标注待实现）。
- 不含任何真实客户信息。

## Out of scope

- 解析器实现、MCP Server、业务逻辑。

## References

- [合成数据与准则库](../../../docs/synthetic-data-and-standards.md)
- [验收剧本](../../../docs/acceptance.md)
