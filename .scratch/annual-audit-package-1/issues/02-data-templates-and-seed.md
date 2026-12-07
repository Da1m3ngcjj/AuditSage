# 02 数据模板、解析校验与种子数据扩展

Status: ready-for-human
Type: task
Depends: 01
Design: [spec.md](../spec.md)

## 目标

让三个第一包程序都有稳定、可校验、可复现的输入数据。

## 范围

- 新增数据模板（下载包或 `data/templates/`）：
  - `固定资产及无形资产台账.xlsx`
  - `折旧摊销政策.xlsx`
  - `应收账龄表.xlsx`
  - `应付账龄表.xlsx`
  - `往来函证清单.xlsx`
  - `期后回款.csv`
  - `期后付款.csv`
- 扩展 `app/services/documents.py` 的分类识别：
  - `fixed_asset_register`
  - `fixed_asset_policy`
  - `ar_aging`
  - `ap_aging`
  - `confirmation_list`
  - `subsequent_receipts`
  - `subsequent_payments`
- 新增规范化/校验层（建议 `app/services/datasets.py`）：
  - 中文表头到内部字段映射；
  - 必需列、类型、日期、唯一键校验；
  - 金额 `Decimal` 解析；
  - 未知列 warning；
  - 返回 `rows`、`totals`、`errors`、`warnings`。
- 扩展 `app/services/seed_data.py`：
  - 固定资产 6 项 + 无形资产 1 项，覆盖新增、处置、政策不符、折旧差异、提足在用；
  - AR 5 个客户、AP 4 个供应商，覆盖差异、未回函、账龄错、负余额、期后结算；
  - 银行未达账项样例；
  - 所有文件保持确定性、可重复生成。
- 扩展 `infer_category` 与 MCP 读取所需文件定位关键字。

## 退出条件

- 空库 `seed_all` 后，三个程序所需文件全部存在且可解析。
- 缺少必需列、重复唯一键、非法日期会返回明确错误，不进入计算。
- 模板字段与 `spec.md` §5.6 一致。
- 新种子数据不会覆盖已有用户文件或已有项目数据。

## 备注

第一包仍只支持合成数据；模板和种子数据不得包含真实客户信息。

## Result (2026-12-07)

- 新增 `app/services/datasets.py`：7 类数据集规格、中文表头映射、必需列/类型/日期/唯一键/枚举校验、`Decimal` 金额解析、未知列与空数值 warning，返回 `rows/totals/errors/warnings`。
- 新增 `app/services/templates.py`：在 `data/templates/` 生成 7 个模板；XLSX 含「填写说明」页；仅缺失时创建，不覆盖用户修改。
- 扩展 `documents.infer_category()` 与 `parse_file()`，新分类可识别，解析产物中的日期/Decimal 可 JSON 序列化。
- 扩展种子数据：
  - 固定资产 6 项 + 无形资产 1 项，覆盖新增、处置、政策不符、折旧差异、提足在用；
  - AR 5 个客户、AP 4 个供应商，覆盖回函差异、未回函、账龄错、负余额、期后结算；
  - 银行日记账/对账单增加未达账项，跑批余额保持一致；
  - 新增 `fixtures/confirmations.json` 回函矩阵。
- 现有演示项目采用增量升级：只补缺失数据集并追加 manifest/DB 记录，不覆盖已有文件；`seed_engagement` 改为按文件名补齐文档记录。
- `erp_excel` MCP 新增 7 个读取工具：`read_fixed_asset_register`、`read_fixed_asset_policy`、`read_ar_aging`、`read_ap_aging`、`read_confirmation_list`、`read_subsequent_receipts`、`read_subsequent_payments`。
- 更新 `spec.md` §5.6（可选 `账龄区间`）与 `docs/synthetic-data-and-standards.md`（新文件与场景）。
- 新增 `tests/test_datasets.py`；全量测试 `15 passed`。现有 `data/` 已非破坏性补齐 19 份文档和 7 个模板。
