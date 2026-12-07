# 06 应收/应付函证、账龄与期后结算专员

Status: ready-for-agent
Type: task
Depends: 02, 03, 04
Design: [spec.md](../spec.md)

## 目标

实现应收/应付程序专员，覆盖函证、账龄重算和期后收付款。

## 范围

- 新增 `app/specialists/ar_ap_confirmation.py`。
- 通过 `erp_excel` 读取账龄表、函证清单、期后回款/付款、试算平衡表。
- 通过 `confirmations` MCP 发送函证、收取回函、处理差异/未回函/部分回函。
- 规则抽样：
  - 余额 ≥ 实际执行重要性全部入选；
  - 其余随机 10%，最少 3 项、最多 20 项；
  - 账龄 > 180 天、AR 贷方余额、AP 借方余额全部入选；
  - 记录方法与种子。
- 账龄重算：按开票日/到期日和审计截止日重算区间，与提供账龄比较。
- 期后结算：发票号 + 金额、对方 + 金额、金额 + 日期 ±7 天匹配；部分匹配保留剩余余额。
- 规则：`AR_AP_TB_TIE`、`AR_AP_DUPLICATE_ITEM`、`AR_AP_NEGATIVE_BALANCE`、`AR_AP_AGING_TOTAL_MISMATCH`、`AR_AP_AGING_BUCKET_MISMATCH`、`AR_AP_CONFIRM_COVERAGE`、`AR_AP_CONFIRM_DIFF`、`AR_AP_CONFIRM_DIFF_SMALL`、`AR_AP_NO_RESPONSE_NO_ALT`、`AR_AP_NO_RESPONSE_ALT`、`AR_AP_SUBSEQUENT_UNMATCHED`、`AR_AP_CUTOFF`、`AR_AP_AGGREGATE_OVER_PM`、`AR_AP_TOOL_ERROR`。
- 生成程序底稿 9 段，含样本、回函、差异、替代程序、期后匹配结果。

## 退出条件

- 全部相符场景通过。
- AP 差异 25,000 未解释阻断；补充原因/证据后通过。
- AR 未回函但期后回款支持，warning 通过。
- 账龄区间错、贷方余额 warning，不阻断。
- 函证覆盖率不足阻断。
- 部分回函按已回函部分确认，未回函部分转替代程序。

## 备注

第一包不做统计抽样，不声称样本可推断总体；结论只覆盖已测试项目。
