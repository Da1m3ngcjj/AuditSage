# AuditSage

AuditSage 是一个本机运行、私有模型的审计工作底稿辅助原型。审计师上传一套合成项目资料后，系统可以：

- 识别准则问答（简单任务），检索准则条款并生成带引用的提示单草稿。
- 拆解银行函证、固定资产盘点与折旧摊销（复杂任务），经人工确认计划后调用 MCP mock 工具执行；一条消息包含多件事时会拆成多个专员程序顺序执行。
- 汇总结果、交叉勾稽、确定性复核；可重试失败最多自动重试 2 次，超限转人工；不可重试发现直接转人工。
- 生成 7 章节「审计工作底稿提示单」，支持编辑、确认、驳回重跑和 Excel 导出。
- 记录任务、计划、工具调用、重试、人工操作和导出事件的只追加审计轨迹。

这是一个学习与验证闭环的项目，不是生产系统。所有项目、账户、金额、准则引用和回函均为本地合成数据或公开准则摘录。技术栈、流程、代码与文档导航详见 [项目介绍](./docs/project-intro.md)。

## 技术栈

- Python 3.11、FastAPI、LangGraph 1.2、SQLite、MCP Python SDK
- React 18、Vite 6
- Ollama 私有模型：`qwen3:14b` 主选，`qwen3:8b` 降级

当前 V1 的准则检索使用 SQLite 上的 BM25 + 中文字符 n-gram + 本地 hash 向量，不加载 BGE 或 LanceDB；复核使用确定性规则引擎，不调用 LLM。设计文档中的 BGE/LanceDB 与 LLM 复核为后续升级项。

## 快速开始

### 1. 准备模型

安装 [Ollama](https://ollama.com/) 后，在本机拉取模型：

```bash
ollama pull qwen3:14b
ollama pull qwen3:8b
ollama serve
```

确认模型可见：

```bash
curl http://127.0.0.1:11434/api/tags
```

模型缺失时，分类会回退到确定性规则，健康检查会显示 `active_model=null`。

### 2. 安装后端

在项目根目录：

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Git Bash: source .venv/Scripts/activate
pip install -r requirements.txt
```

### 3. 构建前端

```bash
cd frontend
npm install
npm run build
cd ..
```

开发模式可改用 `npm run dev`（Vite 监听 `127.0.0.1:5173`，`/api` 代理到 8000）。

### 4. 启动

```bash
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000>。首次启动会自动生成合成资料、准则语料、SQLite 数据库和 mock 状态。需要与日常演示数据隔离时，可指定独立数据目录并换端口：

```bash
AUDITSAGE_DATA_DIR=data-audit-pkg1 .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

健康检查：

```bash
curl http://127.0.0.1:8000/api/health
```

应该看到 `local_only: true`、`checkpointer: sqlite` 和模型就绪状态。

## 验收路径

完整步骤、预期结果与故障排查见 [运行手册](./docs/runbook.md)。

### 简单任务

输入：

```text
银行函证应覆盖哪些账户？审计工作底稿需要记录什么？
```

预期：`task_type=simple`、置信度 ≥ 0.8、引用包含 CSA-1312 第七条与 CSA-1131 第十条、无专员节点、生成提示单后可确认导出（点击「导出 Excel」会弹出系统文件夹选择框，取消即中止导出）。

提问「最新可持续披露准则对水风险的要求」时，应显示「准则库中未找到依据」，引用为空，不得编造条款。

### 复杂任务

输入：

```text
对华信精密 2025 年度实施银行函证程序。
```

确认计划后，银行函证专员会覆盖 3 个账户。第一次复核会因建行 50,000.00 未解释差异失败，自动重试 1 次后解释为银行已扣贷款利息、企业未入账，第二次复核通过。

### 固定资产任务

输入：

```text
执行固定资产盘点与折旧摊销审计程序并形成底稿。
```

系统会拆出 `fixed_assets` 程序。使用默认合成资料时，复核会报告折旧重算差异与政策不匹配（不可重试），任务直接进入人工处理。若要在 UI 中修资料后跑通通过路径，按 [运行手册 §12](./docs/runbook.md) 修改三处数据（FA-002 本期账面折旧 → 760,000.00、通用设备使用月数 → 120、科目 1602 期末余额 → 13,608,750.00），再重新发起任务。一条消息同时包含银行函证与固定资产两件事时，会生成两个程序顺序执行。

### 重试超限与人工处理

先启用持久差异场景，再发起复杂任务：

```bash
curl -X POST "http://127.0.0.1:8000/api/mock/reset?force_persistent_difference=true"
```

任务会经历 2 次自动重试后进入 `awaiting_human`。可在 UI 选择人工重跑，或填写说明后接受未解决差异。提示单状态为 `needs_human`，未确认不能导出。

恢复默认 mock：

```bash
curl -X POST http://127.0.0.1:8000/api/mock/reset
```

重置 AR/AP 通用函证 mock 到指定场景（`clean`、`differences`、`no_response`、`tool_error`、`persistent_difference`）：

```bash
curl -X POST "http://127.0.0.1:8000/api/mock/reset?confirmations_scenario=differences"
```

## 测试

测试使用 fake LLM 和临时数据目录，不依赖 Ollama：

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest
```

共 40 个用例，覆盖准则检索、简单任务、复杂任务重试、持久差异人工升级/重跑、无依据守卫、Excel 导出到指定目录、计划校验与程序循环、通用函证 mock 五场景、固定资产重算与政策比对、数据集规格校验和旧库迁移。

## 重置

停止服务后删除本地演示数据：

```bash
.venv/Scripts/python.exe scripts/reset_demo.py --yes
```

脚本只删除 `AUDITSAGE_DATA_DIR`（默认项目下的 `data/`），下次启动会重新生成合成数据。不要对包含真实资料的目录使用。

只重置银行 mock 而不删除任务和提示单，使用 UI 的「重置 mock」或上面的 `/api/mock/reset`。

## 目录

```text
app/                 FastAPI、LangGraph 节点、RAG、MCP Server、提示单导出
frontend/            React 单页 UI
tests/               自动化验收测试
docs/                设计文档、验收剧本、ADR、运行手册
scripts/             演示数据重置脚本
data/                运行时生成：SQLite、合成资料、快照、导出
.scratch/            本地 issue 与 spec
```

## 数据与离线

- 运行时只访问 `127.0.0.1` 上的 FastAPI 与 Ollama；MCP Server 以 stdio 子进程启动，不监听端口。
- 不调用外部 LLM API，不发送遥测，不执行外部网络请求。
- 安装阶段需要下载 Python/npm 依赖和 Ollama 模型；安装完成后可在断网环境运行。
- 上传文件内容只作为数据，不改变系统提示词、工具权限或审核规则。
- 所有示例数据为虚构；不要将真实客户资料放入本仓库的 `data/`。

## 已知简化

- 已实现银行函证、固定资产盘点与折旧摊销两个复杂任务专员；应收应付、银行对账为占位实现（issues 06–07），存货盘点、关联方仅预留扩展点。
- 不做 OCR，只支持文本型 PDF、XLSX、CSV、DOCX。
- 单页 UI 只展示当前项目；数据库模型支持多项目。
- 复核是确定性规则；LLM 复核、BGE 重排和 LanceDB 尚未接入。
- V1 不包含登录、权限、多租户、生产部署或正式归档。
