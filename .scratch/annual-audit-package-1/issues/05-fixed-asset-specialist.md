# 05 固定资产/无形资产折旧摊销专员

Status: ready-for-human
Type: task
Depends: 02, 03
Design: [spec.md](../spec.md)

## 目标

实现第一个真实程序专员：固定资产与无形资产折旧/摊销测算。

## 范围

- 新增 `app/specialists/fixed_assets.py`。
- 通过 `erp_excel` MCP 读取资产台账、折旧政策、试算平衡表。
- 用 `Decimal` 实现：
  - 直线法月折旧；
  - 整月法在役月数；
  - 本期应提、期末应有累计、期末应有净值；
  - 无形资产摊销（残值率为 0）；
  - 新增、处置、提足、政策不符的例外。
- 生成程序底稿 9 段：
  - 程序信息、目标依据、总体完整性、抽样、执行结果、例外、证据、结论、签认。
- 规则：`FA_DUPLICATE_ASSET_ID`、`FA_DATE_INVALID`、`FA_NEGATIVE_NBV`、`FA_RECALC_DIFF`、`FA_RECALC_DIFF_SMALL`、`FA_POLICY_MISMATCH`、`FA_METHOD_UNSUPPORTED`、`FA_DISPOSAL_NO_SUPPORT`、`FA_ADDITION_NO_SUPPORT`、`FA_PHYSICAL_MISSING`、`FA_TB_TIE`、`FA_AGGREGATE_OVER_PM`、`FA_TOOL_ERROR`。
- 抽样：全部例外 + 随机 10%，最少 5 项、最多 20 项；种子可复现。
- 新增单元/集成测试，覆盖 P1-A1、P1-A2、P1-A3。

## 退出条件

- 正确台账通过，底稿含逐项测试表和类别汇总。
- 少提 12,000 被阻断，修正后通过。
- 政策年限不符被阻断。
- 新增/处置缺支持文件为 warning。
- 试算平衡表勾稽失败阻断。
- 底稿数字与 Excel 导出一致，金额两位小数。

## 备注

第一包不处理减值、重估、外币折算；发现相关字段只提示，不计算。

## 结果

- 新增 `app/specialists/fixed_assets.py`：`FixedAssetSpecialist`（异步 `execute`，图内直接 await MCP），注册表替换 `PendingSpecialist`。
- 新增 `collect_fixed_asset_data_async`（`app/mcp_client.py`）：单会话读取台账、折旧政策、试算平衡表、合同；记录 `tool_calls`（`server/tool/status/duration_ms`）；失败返回统一错误信封，合同读取失败不阻断测算。
- 重要性：`seed_data.MATERIALITY` 写入 `audit_engagements`（整体 430,000.00、实际执行 322,500.00、明显微小 10,000.00，依据营业收入 0.5%）；`bootstrap.seed_engagement` 对已有演示库只回填空值，不覆盖用户修改。
- 测算口径 `FA-DEP-1`：直线法；整月法（购入当月计提、处置当月不提）；月折旧/摊销 = 可折旧总额 × 在役月数 ÷ 使用月数；期末应有累计不超过可折旧总额；无形资产残值率必须为 0；全部金额 `Decimal` 两位小数。
- 规则：`FA_DUPLICATE_ASSET_ID`、`FA_DATE_INVALID`（含数据映射与期间校验）、`FA_NEGATIVE_NBV`、`FA_RECALC_DIFF`（> trivial 阻断）、`FA_RECALC_DIFF_SMALL`（>0.01 且 ≤ trivial 警告）、`FA_POLICY_MISMATCH`（方法/年限/残值率 vs 类别政策）、`FA_METHOD_UNSUPPORTED`、`FA_DISPOSAL_NO_SUPPORT`、`FA_ADDITION_NO_SUPPORT`、`FA_PHYSICAL_MISSING`、`FA_TB_TIE`（1601/1602/1701/1702，按账面值勾稽、处置资产全额转出）、`FA_AGGREGATE_OVER_PM`、`FA_TOOL_ERROR`（retryable）。
- 补充 `FA_FULLY_DEPRECIATED`（warning）：满足“已提足仍在用只提示”的验收要求。
- 支持文件识别：在合同/担保文本中匹配资产编号或名称；种子数据中 FA-005 处置、FA-006 新增均无支持文件，产生 warning。
- 抽样：全部例外 + 随机 10%，最少 5 项、最多 20 项；种子 `{task_id}:{procedure_id}:fixed_assets`，可复现；抽样计划与样本写入 `result_json.sample_plan` / `result.samples`。
- 底稿 9 段：程序信息、目标依据（含准则引用，暂无时显式说明）、总体完整性、抽样、执行结果（逐项测试 + 政策符合性 + 类别汇总）、例外、证据、结论、签认。
- 主 Agent 路由：`app/llm.py` 的 `classify_rules` / `plan_rules` / 分类提示词与 `nodes._validate_intent` 已支持 `fixed_assets`（中英文名称、Chinese 程序名均可映射）；LLM 返回 complex 但程序为空时用规则程序补齐，`plan_rules` 在程序缺失时按消息关键词兜底。新增 2 个路由测试（不依赖 monkeypatch）。
- 验收中发现并修复：计划中的 `proc_1` 在同一数据库的第二个复杂任务里与 `audit_procedures` 全局主键冲突（`UNIQUE constraint failed`）。`dispatch` 现对已被其他任务占用的程序 id 追加任务后缀（如 `proc_1_e6a06704a2fc`），并补充回归测试 `test_second_task_with_same_plan_ids_dispatches`。
- 测试：新增 `tests/test_fixed_assets.py`（11 个），覆盖 P1-A1（修正后台账通过、逐项表与类别汇总）、P1-A2（12,000 少提阻断、修正后台账与试算平衡表同步后通过）、P1-A3（政策年限 120 vs 144 阻断、修正后通过）、试算平衡表勾稽失败阻断、重复资产编号、数据缺失可重试工具错误、已有库重要性回填、规则路由、图内执行 → 人工重跑通过。全量 **39 passed**。
- 说明：底稿金额均按两位小数格式化并保存在 `result_json`；与 Excel 导出的逐格一致性待 09 实现后验证。第一包不处理减值、重估、外币折算，未识别字段沿用数据集 `UNKNOWN_COLUMN` 警告。
