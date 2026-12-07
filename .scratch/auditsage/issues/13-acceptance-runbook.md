# 13 — Acceptance harness and runbook

Status: ready-for-human
Type: implementation
Blocked by: 09, 10, 11, 12

## Context

把验收剧本固化为可重复运行的测试与运行手册，确保验收不依赖一次性手工操作。

## Scope

- 黄金用例 G01-G10 的自动化断言（能自动化的部分）。
- 剧本 A/B/C 的执行脚本：创建项目、加载资料、确认计划、重置 mock、导出。
- 模型准备：`qwen3:14b`、`qwen3:8b`、BGE-M3、BGE-reranker-v2-m3 的安装/降级说明。
- 运行手册：启动、重置、离线检查、常见错误、数据生成。
- 运行手册：两条剧本的执行顺序与预期结果。

## Acceptance criteria

- 从干净状态按 runbook 可复现剧本 A/B/C。
- G01-G10 通过；失败时输出可定位的 finding/日志。
- 模型不可用/降级路径有说明。
- mock reset 后结果可复现。
- 离线运行检查通过。

## Out of scope

- 生产压测、安全渗透、正式审计归档测试。

## References

- [验收剧本](../../../docs/acceptance.md)
- [合成数据与准则库](../../../docs/synthetic-data-and-standards.md)

## Comments

- 2026-12-05: V1 implementation complete. Automated acceptance in `tests/test_acceptance.py` covers retrieval, simple task, complex retry, persistent difference/human rerun, no-evidence guardrail, and Excel export. Manual steps and expected results are in `docs/runbook.md`; reset script is `scripts/reset_demo.py`.
