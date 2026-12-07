# Deterministic review gates before LLM review

> Implementation note (2026-12-05): V1 只实现确定性规则审核；LLM 复核尚未接入。重试与人工升级语义不变。差异见 [架构 §11](../architecture.md#11-v1-实现差异)。

The review stage gates on deterministic checks first — cross-footing, format, required fields, and amount recomputation — and uses the LLM only for completeness, consistency, and citation review. A failed deterministic check returns the result upstream with structured findings; automatic retries are capped at two, after which the case goes to a human. Humans also confirm complex-task decomposition and the final prompt sheet. This keeps audit evidence reproducible and prevents the LLM from being the sole gate, at the cost of a stricter and less flexible review.
