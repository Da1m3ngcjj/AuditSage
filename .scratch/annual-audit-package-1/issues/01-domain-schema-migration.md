# 01 领域术语、表结构与增量迁移

Status: ready-for-human
Type: task
Depends: —
Design: [spec.md](../spec.md)

## 目标

为程序级底稿模型建立数据基座，并保证现有 V1 数据库可无损升级。

## 范围

- 更新 `GLOSSARY.md`：新增审计程序、审计工作底稿、审计证据、抽样总体、样本、例外、签认、实际执行重要性、明显微小错报临界值；明确提示单不是底稿。
- 在 `app/db.py` 的 `SCHEMA` 中新增：
  - `audit_procedures`
  - `workpapers`
  - `workpaper_sections`
  - `procedure_results`
  - `evidence`
  - `sample_plans`
  - `sample_items`
  - `exceptions`
  - `signoffs`
  - `confirmation_requests`
- 给现有表增加增量字段：
  - `audit_engagements`：重要性字段；
  - `audit_tasks.engine_version`；
  - `citations.procedure_id`；
  - `findings.procedure_id/workpaper_id/amount/retryable`；
  - `subagent_results.procedure_id`；
  - `review_decisions.scope/procedure_id`。
- 增加可重复执行的 SQLite 增量迁移：用 `PRAGMA table_info` 检查列，缺失时 `ALTER TABLE ADD COLUMN`；旧任务回填 `engine_version='legacy'`。
- 更新 `docs/domain-model.md` 的实体关系与关键实体说明；新增 ADR 链接。

## 退出条件

- 新库初始化包含全部新表和新列。
- 对已有 V1 数据库启动后，新列存在、旧数据不变、旧任务可正常读取。
- `GLOSSARY.md` 不再把「提示单」定义为「底稿」。
- 现有 6 个测试通过。

## 备注

不删除、不重命名 `bank_accounts`、`bank_confirmations`、`confirmation_responses`；V1 银行链路继续使用。

## Result (2026-12-07)

- 已更新 `GLOSSARY.md`，新增程序、底稿、证据、抽样、例外、签认与重要性术语，并明确提示单不是底稿。
- 已新增 ADR-0006（程序级底稿）与 ADR-0007（专员注册表）。
- 已新增 10 张程序/底稿相关表，并给现有 6 张表增加增量字段。
- `Database` 初始化时执行可重复的 `_migrate()`；旧任务回填 `engine_version='legacy'`。
- 已新增 `tests/test_schema_migration.py`；全量测试 `8 passed`。
- 已更新 `docs/domain-model.md` §9 和 `docs/architecture.md` §11 的链接。
