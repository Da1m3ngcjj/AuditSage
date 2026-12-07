# Local web stack with LangGraph orchestration

> Implementation note (2026-12-05): V1 实际运行未使用 LanceDB/FlagEmbedding，准则检索在 SQLite 内完成；LanceDB + BGE 保留为后续升级。差异见 [架构 §11](../architecture.md#11-v1-实现差异)。

AuditSage V1 uses a local web stack: Python 3.11 + FastAPI backend, React/Vite frontend, LangGraph for stateful orchestration, SQLite for business data and audit logs, LanceDB for vector retrieval, and the MCP Python SDK for tool servers. We chose Python because Excel/PDF parsing and local embedding/reranking are central to the product, and a local web app because it is the fastest path to a working prototype while remaining packageable as a desktop shell; LangGraph handles retries and human interrupts, while deterministic checks stay in plain code.
