# 08 底稿服务、程序级复核与任务级交叉勾稽

Status: ready-for-agent
Type: task
Depends: 01, 03
Design: [spec.md](../spec.md)

## 目标

把专员结果落成可版本化、可复核、可签认的底稿，并实现程序级规则与任务级交叉规则。

## 范围

- 新增 `app/services/workpapers.py`：
  - 创建/更新底稿与 9 段章节；
  - 版本递增，旧版本 `superseded`；
  - 保存证据、样本、例外、签认；
  - 底稿状态机 `draft → pending_review → returned/passed → signed_off/superseded`；
  - 数字字段只读，叙述/结论/处理建议可编辑；
  - 编辑后回到 `pending_review`。
- 新增 `app/agents/review_rules.py`（或等价模块）：
  - `ReviewFinding` / `ReviewRule`；
  - 程序级规则注册；
  - 任务级交叉规则：`CROSS_TB_TOTAL`、`CROSS_CONFIRM_AGING`、`CROSS_BANK_CONFIRM_REC`、`CROSS_EVIDENCE_MISSING`、`CROSS_WORKPAPER_INCOMPLETE`、`CROSS_SHEET_FORMAT`。
- 扩展 `findings` 落库：`procedure_id`、`workpaper_id`、`amount`、`retryable`。
- 实现重试语义：
  - 只重试 `retryable` 阻断；
  - 每程序最多 2 次；
  - 任务级失败优先定位程序，无法定位时转人工。
- 任务级提示单由程序结果汇总生成，保留 V1 7 段结构。

## 退出条件

- 一个程序失败只生成/更新该程序底稿，其他底稿保留。
- 底稿版本递增、旧版本 superseded。
- 编辑叙述后重新复核；数字不可改。
- 签认后可导出；未签认不能导出正式底稿。
- 交叉勾稽能定位到具体程序。
- 现有 6 个测试通过。

## 备注

LLM 复核仍不在第一包；所有规则必须确定性、可单测。
