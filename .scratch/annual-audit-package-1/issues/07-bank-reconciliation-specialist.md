# 07 银行日记账与对账单核对专员

Status: ready-for-agent
Type: task
Depends: 02, 03
Design: [spec.md](../spec.md)

## 目标

实现银行对账程序专员，生成逐笔匹配结果和银行存款余额调节表。

## 范围

- 新增 `app/specialists/bank_reconciliation.py`。
- 通过 `erp_excel` 读取银行日记账、三家银行对账单、银行账户表、试算平衡表。
- 标准化：
  - 金额转正数，方向用 `debit/credit`；
  - 日期 ISO；
  - 缺失参考号标记 warning；
  - 期初/期末余额单独提取。
- 匹配：
  1. 日期 + 方向 + 金额 + 参考号；
  2. 日期 + 方向 + 金额；
  3. 日期 ±3 天 + 方向 + 金额；
  4. 每项只匹配一次，稳定排序；
  5. 不做模糊文本匹配。
- 调节表：
  - 对账单期末 + 企业已收银行未收 - 企业已付银行未付；
  - 账面期末 + 银行已收企业未收 - 银行已付企业未付；
  - 比较调整后余额。
- 规则：`BR_MISSING_STATEMENT`、`BR_OPENING_MISMATCH`、`BR_ENDING_MISMATCH`、`BR_UNRECONCILED_ITEM`、`BR_OUTSTANDING_AGED`、`BR_OUTSTANDING_STALE`、`BR_DUPLICATE_MATCH`、`BR_CLOSED_ACCOUNT_BALANCE`、`BR_TB_TIE`、`BR_TOOL_ERROR`。
- 生成程序底稿 9 段，含匹配明细、未达账项、调节表、例外。

## 退出条件

- 全部匹配场景通过，调节表平衡。
- 建行 50,000 利息未入账进入例外。
- 未达账项 > 90 天 warning，> 180 天 blocking。
- 注销账户余额不为 0 阻断。
- 日记账与试算平衡表不一致阻断。
- 重复匹配被识别。

## 备注

第一包不处理多币种账户；外币账户需要后续单独设计折算与汇率证据。
