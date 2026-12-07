# 03 — Standards corpus and hybrid retrieval

Status: ready-for-human
Type: implementation
Blocked by: 01

## Context

简单任务、审核引用都依赖长期记忆。先把 8 条准则 + 通用方法论做成可检索、可引用的结构化语料。

## Scope

- 录入 `docs/synthetic-data-and-standards.md` 的 8 条准则与 1 页方法论。
- 按「准则 → 章 → 条」结构化切分；写 chunk 契约字段。
- 人工核对版本、条款号、生效日期、来源。
- BGE-M3 嵌入，LanceDB 存储；BM25 + 向量混合召回。
- BGE-reranker-v2-m3 重排，返回 Top-5 + 引用。
- 无命中策略：返回「未找到依据」，不调用 LLM 编造。
- 提供检索 API 与黄金用例测试。

## Acceptance criteria

- G01/G02/G03 通过。
- 每条结果带 `standard_id/version/article/excerpt/source_url/chunk_id`。
- 引用不可解析时阻断，不进入提示单。
- 离线运行；嵌入/重排不调用外部 API。
- 检索结果稳定，黄金用例固定命中。

## Out of scope

- 全部准则覆盖、自动抓取更新、条文全文展示。

## References

- [合成数据与准则库](../../../docs/synthetic-data-and-standards.md)
- [ADR-0005](../../../docs/adr/0005-curated-standards-corpus.md)
