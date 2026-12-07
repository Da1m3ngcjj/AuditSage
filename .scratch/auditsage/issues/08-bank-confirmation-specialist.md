# 08 — Bank confirmation specialist

Status: ready-for-human
Type: implementation
Blocked by: 02, 04, 07

## Context

V1 唯一的专员子Agent：调 MCP 读取账户与流水，生成函证，mock 回函，比对差异，输出结构化结果。

## Scope

- 从试算平衡表/日记账/对账单抽取 3 个银行账户与账面余额。
- 覆盖零余额与本年注销账户；包含借款与担保。
- 生成询证函并 mock 发送；收取回函。
- 比对账面/回函，计算差异；差异必须有原因、证据、处理建议。
- 未回函执行替代程序（对账单 + 注销证明）。
- 输出 `SubagentResult` JSON；写证据引用。
- 支持 matched / difference / no_response / partial fixtures。
- 支持 `force_persistent_difference`。

## Acceptance criteria

- G04/G05/G06/G07 通过。
- 3 个账户全部纳入，不遗漏注销账户。
- 建行差额 -50,000.00 被识别；重试时可解释为未入账利息。
- 招行未回函进入替代程序与待补事项。
- 结果 JSON 符合 Schema；不编造账户或金额。

## Out of scope

- 真实银行 API、审核规则、提示单渲染。

## References

- [合成数据与准则库](../../../docs/synthetic-data-and-standards.md)
- [Agent 工作流](../../../docs/agent-workflow.md)
