# 04 通用确认 MCP Server 与客户端

Status: ready-for-human
Type: task
Depends: 02
Design: [spec.md](../spec.md)

## 目标

为应收/应付函证提供通用、可复现的 MCP 确认服务，同时不破坏 V1 银行 mock。

## 范围

- 新增 `app/mcp_servers/confirmations.py`：
  - `list_items(engagement_id, kind)`
  - `send(engagement_id, item_ids, procedure_id)`
  - `get_responses(engagement_id, confirmation_ids, attempt)`
  - `reset(engagement_id, scenario)`
- 支持 `kind=ar|ap`；状态为 `matched / difference / no_response / partial`。
- 支持场景：`clean`、`differences`、`no_response`、`tool_error`、`persistent_difference`。
- 状态持久化到项目目录下的 mock JSON，保证重跑可复现。
- 扩展 `app/mcp_client.py`：
  - 通用 `call_mcp_tool(server, tool, args)`；
  - `collect_ar_ap_confirmations_async(...)`；
  - 统一错误信封与 `retryable` 处理。
- 扩展 `app/main.py` 的 `POST /api/mock/reset`，支持 `confirmations` 场景重置。
- 记录 `tool.called` / `tool.error` 审计事件。

## 退出条件

- AR/AP 各一组项目可以完成 list → send → get → reset。
- 差异、未回函、部分回函、工具错误四种状态都能复现。
- 重置后同一场景重复执行结果一致。
- V1 `bank_mock` 测试不受影响。

## 备注

第一包不把银行函证迁移到新 server；银行继续使用 `bank_mock`，避免破坏 V1 验收。

## 结果

- 新增 `app/mcp_servers/confirmations.py`：`list_items`、`send`、`get_responses`、`reset` 四个工具；`kind` 接受 `ar/ap/应收/应付`；回函状态 `matched / difference / no_response / partial`；状态持久化到 `mock/confirmations_state.json`，回函矩阵读取 `fixtures/confirmations.json`。
- 场景：`clean`（全部相符）、`differences`（默认，矩阵 + AP-001 部分回函 80%）、`no_response`（全部未回函）、`tool_error`（重置后首次调用返回可重试错误，随后恢复）、`persistent_difference`（所有差异无原因/证据）。
- `send` 按 `CONF-{procedure_id}-{item_id}` 生成确定性函证号，询证函写入项目 `mock/confirmations/`；重复执行结果一致。
- 扩展 `app/mcp_client.py`：`call_mcp_tool_async`/`call_mcp_tool`（不内部重试，返回统一错误信封与 `retryable`）、`reset_confirmations_async`、`collect_ar_ap_confirmations_async`（list → send → get，记录每次调用的 `server/tool/status/duration_ms`，失败时返回错误信封与已完成的调用记录）。
- `POST /api/mock/reset` 新增 `confirmations_scenario` 参数；未传时行为与 V1 完全一致。
- `run_procedure` 现在按工具调用记录分发 `tool.called` / `tool.error` 审计事件。
- 种子与 demo fixture：AR-002 回函增加 `evidence_refs`；docs 与 README 补充场景说明。
- 测试：新增 `tests/test_confirmations_mcp.py`（8 个），覆盖 list/send/get/reset、差异/部分/未回函状态、场景可复现、工具错误、持久差异、未知场景/项目、工具调用记录。全量 **27 passed**，V1 银行 mock 与验收链路不受影响。
