# 04 — stdio MCP servers for bank mock and ERP/Excel

Status: ready-for-human
Type: implementation
Blocked by: 01, 02

## Context

复杂任务通过 MCP 调本地工具。V1 需要银行函证 mock 与本地 ERP/Excel 读取两个独立 stdio Server。

## Scope

- `bank_mock`：`list_accounts`、`send_confirmation`、`get_response`、`reset`。
- `erp_excel`：`read_trial_balance`、`read_journal`、`read_bank_statement`、`read_contracts`。
- 统一错误信封：`code/message/retryable`。
- 工具输入/输出 JSON Schema。
- fixture 读取与 mock 状态持久化。
- MCP Client 封装：超时、重试、工具发现、错误映射。

## Acceptance criteria

- 两个 Server 均可被 MCP Client 拉起并列出工具。
- 调用 `bank_mock` 能返回 3 个账户与默认回函。
- `force_persistent_difference` 与 `force_tool_error` 生效。
- `reset` 后状态可复现。
- 工具错误不会导致进程崩溃，返回结构化错误。

## Out of scope

- 真实银行/工商 API、鉴权、网络传输。

## References

- [架构](../../../docs/architecture.md)
- [ADR-0004](../../../docs/adr/0004-mcp-stdio-servers.md)
