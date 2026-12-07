# 01 — Local web scaffold

Status: ready-for-human
Type: implementation
Blocked by: none

## Context

建立可运行的本机 Web 基座，后续所有 Agent、MCP、RAG 能力都挂在这里。运行时不得访问外网。

## Scope

- Python 3.11 + FastAPI 应用工厂、配置、日志。
- React + Vite 前端骨架，开发代理到 FastAPI。
- SQLite 初始化与迁移目录。
- Ollama 健康检查：模型是否可用、当前加载模型。
- `GET /health` 返回 app/db/ollama/model 状态。
- 生产模式由 FastAPI 托管前端构建产物。
- `.env.example`、启动脚本、重置脚本。

## Acceptance criteria

- `uvicorn` 启动后 `/health` 返回 200，并报告 `qwen3:14b` 是否可用。
- 前端开发模式可加载页面；生产构建可由 FastAPI 托管。
- SQLite 文件与基础表创建成功。
- 断网运行时除 `localhost` 外无请求。
- 日志包含请求 ID、耗时、错误。

## Out of scope

- 业务实体、Agent 节点、MCP Server。

## References

- [架构](../../../docs/architecture.md)
- [ADR-0002](../../../docs/adr/0002-local-web-stack.md)
