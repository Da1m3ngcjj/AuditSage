# AuditSage 运行手册

> 适用版本：V1 实现（2026-12-05）
> 相关文档：[README](../README.md) · [验收剧本](./acceptance.md) · [Agent 工作流](./agent-workflow.md)

## 1. 前置条件

| 项 | 要求 |
| --- | --- |
| 操作系统 | Windows 10/11、macOS 或 Linux；本手册以 Windows Git Bash 为例 |
| Python | 3.11+ |
| Node.js | 20+（仅构建/开发前端需要） |
| 内存 | 建议 16GB+ |
| 模型 | Ollama + `qwen3:14b`，可选 `qwen3:8b` |
| 网络 | 安装阶段需要下载依赖与模型；运行阶段不访问外网 |

当前 V1 不需要 BGE-M3、BGE-reranker-v2-m3 或 LanceDB。准则检索使用 SQLite 语料上的 BM25、中文字符 n-gram 和本地 hash 向量；复核使用确定性规则引擎。BGE/LanceDB 如需启用，属于后续实现项，不应在没有对应代码时写入运行时依赖。

## 2. 首次安装

```bash
python -m venv .venv
source .venv/Scripts/activate        # PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

cd frontend
npm install
npm run build
cd ..
```

拉取并启动模型：

```bash
ollama pull qwen3:14b
ollama pull qwen3:8b
ollama serve
```

启动 API：

```bash
.venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器打开 <http://127.0.0.1:8000>。

启动时会自动完成：

1. 创建 `data/` 目录。
2. 将内置准则语料写入 SQLite 和 `data/standards/chunks.json`。
3. 生成「华信精密制造有限公司（虚构）」2025 年度合成资料与 MCP fixtures。
4. 打开 SQLite checkpointer，恢复未完成任务。

## 3. 数据生成与重置

### 3.1 生成

合成数据生成器在 `app/services/seed_data.py`，固定 seed `20251205`。删除 `data/engagements/` 后重启即可重新生成资料；数据库记录与文件需同时重置时使用完整重置。

### 3.2 完整重置

先停止 uvicorn，再执行：

```bash
.venv/Scripts/python.exe scripts/reset_demo.py --yes
```

脚本只删除 `AUDITSAGE_DATA_DIR`（默认项目下 `data/`）。下次启动会重新生成准则、合成资料、mock 状态、SQLite 和导出目录。不要在包含真实资料的目录上执行。

### 3.3 仅重置银行 mock

UI 顶部的「重置 mock」或：

```bash
curl -X POST http://127.0.0.1:8000/api/mock/reset
```

持久差异场景：

```bash
curl -X POST "http://127.0.0.1:8000/api/mock/reset?force_persistent_difference=true"
```

恢复默认 mock 后，建行差异会在第一次自动重试时被解释。

## 4. 剧本 A：简单任务

### 步骤

1. 打开 UI，确认项目为「华信精密制造有限公司 2025 年度审计」。
2. 在输入框提交：

   ```text
   银行函证应覆盖哪些账户？审计工作底稿需要记录什么？
   ```

3. 等待任务完成，查看「审核」与「提示单」。
4. 编辑「待补事项」，点击确认，再导出 Excel。点击「导出 Excel」会弹出资源管理器文件夹选择器，选定后导出；「导出位置」可预填弹窗起始目录。

### 预期

- `task_type=simple`，置信度 ≥ 0.8。
- 运行时间线没有 `bank_confirmation` 专员。
- 引用包含 `[CSA-1312-2010 第七条]` 和 `[CSA-1131-2022 第十条]`。
- 提示单包含 7 个章节：项目信息、审计目标与依据、程序与证据、发现/异常、待补事项、结论草稿、复核确认。
- `auto_retry_count=0`，审核为 pass。
- 导出 XLSX 位于 `data/engagements/eng_huaxin_2025/outputs/`，包含「审计工作底稿提示单」「准则引用」「发现与待补」三个工作表。
- 审计事件包含 `task.created`、`retrieval.finished`、`review.passed`、`sheet.confirmed`、`sheet.exported`。

### 反例

提交：

```text
最新可持续披露准则对水风险的要求
```

预期：提示单显示「准则库中未找到依据」，引用为空，审核记录 `NO_STANDARDS_EVIDENCE` warning，不得生成条款引用或已完成的审计结论。

## 5. 剧本 B：复杂任务重试后通过

### 步骤

1. 确保 mock 为默认状态：`POST /api/mock/reset`。
2. 提交：

   ```text
   对华信精密 2025 年度实施银行函证程序。
   ```

3. 等待计划出现，确认计划。
4. 观察第一次复核失败、自动重试、第二次复核通过。
5. 确认提示单并导出。

### 预期

- 计划只包含一个 `bank_confirmation` 专员，覆盖全部银行账户、借款和担保。
- 3 个账户全部函证：工行相符；建行回函 2,250,000.00、账面 2,300,000.00；招行已注销且未回函。
- 第一次复核 `fail`，阻断项 `CROSS_FOOT_BANK_DIFFERENCE`，`auto_retry_count=1`。
- 第二次复核 `pass`。发现/异常包含 50,000.00 差异、原因「银行扣收贷款利息、企业未入账」、证据和调整建议。
- 招行进入待补事项，记录「核对招行对账单」「取得账户注销证明」。
- 审计事件包含 `plan.confirmed`、`tool.called`、`review.failed`、`retry.triggered`、`review.passed`、`sheet.exported`。
- 引用包含 CSA-1312 第七条与第十四条。

## 6. 剧本 C：重试超限转人工

### 步骤

1. 启用持久差异：

   ```bash
   curl -X POST "http://127.0.0.1:8000/api/mock/reset?force_persistent_difference=true"
   ```

2. 提交复杂任务并确认计划。
3. 等待任务进入 `awaiting_human`。
4. 在 UI 选择：
   - 「人工重跑」：`human_rerun_count+1`，重新执行银行专员。
   - 填写人工说明后「接受并生成提示单」：生成 `needs_human` 提示单。
5. 确认提示单后导出。

### 预期

- `auto_retry_count=2`，不再自动重试。
- 任务状态 `awaiting_human`；提示单状态 `needs_human`，待补事项明确写明差异尚未解释。
- 结论不得写成已解决。
- 人工重跑后仍有 2 次自动重试上限；`human_rerun_count=1`。
- 导出前必须人工确认；审计事件包含 `human.required`、`human.rerun`/`human.resolved`、`sheet.confirmed`、`sheet.exported`。
- 无死循环；每次自动重试携带结构化 findings。

## 7. 自动化验收

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m pytest
```

测试使用 `AUDITSAGE_LLM=fake` 的临时环境，不依赖 Ollama，也不修改本地 `data/`。覆盖：

- 准则检索黄金用例与无依据守卫。
- 简单任务引用、提示单、Excel 三个工作表。
- 复杂任务第一次阻断、自动重试、差异原因/证据/调整建议。
- 持久差异 2 次重试、人工升级、人工重跑、`needs_human` 导出。
- 审计事件：`plan.confirmed`、`tool.called`、`review.failed`、`retry.triggered`、`review.passed`、`human.required`。

## 8. 模型准备与降级

### 8.1 主模型

`qwen3:14b` 用于意图识别。模型或 Ollama 不可用时：

1. 健康检查显示 `model_ready=false` 或 `active_model=null`。
2. 分类节点记录 `intent.fallback`，改用确定性规则。
3. 任务仍可执行，但复杂语义识别能力下降。

### 8.2 降级模型

`qwen3:8b` 作为 Ollama 客户端的第二尝试。主模型请求失败时会自动尝试降级模型，`agent_runs.model` 会带 `/fallback` 标记。

### 8.3 可选检索升级（当前未启用）

设计稿中的 BGE-M3 + BGE-reranker-v2-m3 需要额外安装 FlagEmbedding 并实现对应 retriever/reranker；当前代码不会加载它们。若后续接入，应同时更新 `app/config.py` 的 `embedding_mode`/`rerank_mode`、`requirements.txt` 和本手册的离线检查。

## 9. 离线检查

安装和模型拉取完成后：

1. 断开外网（保留本机回环）。
2. 重启 Ollama 与 API。
3. 执行剧本 A 和剧本 B。
4. 确认浏览器、Ollama、uvicorn 只访问 `127.0.0.1`。
5. 检查 API 健康检查中的 `local_only=true`。

预期：任务正常运行，不出现外部 API 报错，不发送遥测。若失败，优先检查 Ollama 是否在 `127.0.0.1:11434` 监听、依赖是否已安装，而不是放开外网。

## 10. 常见问题

| 现象 | 检查 |
| --- | --- |
| `/api/health` 连接失败 | uvicorn 是否启动；端口 8000 是否被占用 |
| `model_ready=false` | `ollama serve`；`ollama pull qwen3:14b`；`/api/tags` 是否可见 |
| 任务一直 `parsing` | 查看任务时间线与 `data/engagements/.../runs/` 快照；解析失败会在任务 error 中显示 |
| 复杂任务没有出现计划 | 输入是否包含「实施/执行 + 银行函证」等执行意图；查看 `task.classified` 事件 |
| 第一次复核未阻断 | 确认 mock 未被重置为已解释状态；`POST /api/mock/reset` 后重跑 |
| 持久差异仍自动通过 | 是否使用 `force_persistent_difference=true` 重置；检查 `data/mock/bank_state.json` |
| 导出 400 | 提示单是否已人工确认；`needs_human` 提示单也需要先确认 |
| 刷新后任务丢失 | 任务保存在 SQLite；检查服务是否被重启到另一数据目录 |
| 测试失败并提示端口/模型 | 自动化测试不应访问 8000 或 Ollama；确认使用 `pytest` 而不是手工 API 脚本 |
| 重置脚本删除失败 | 先停止 uvicorn（Windows 下 SQLite 文件被占用时无法删除） |

## 11. 输出与审计

| 内容 | 位置 |
| --- | --- |
| SQLite 业务库与审计事件 | `data/auditsage.db` |
| LangGraph 检查点 | `data/checkpoints.db` |
| 运行快照 | `data/engagements/eng_huaxin_2025/runs/<task_id>/` |
| 提示单草稿与导出 | `data/engagements/eng_huaxin_2025/outputs/`（或导出时选择的文件夹） |
| mock 状态 | `data/mock/bank_state.json` |
| 合成资料 | `data/engagements/eng_huaxin_2025/documents/` |

「上传资料」页的 `全部移除` 只删除数据库中的资料记录（事件 `documents.cleared`），不删除磁盘文件；重启服务后会按 `manifest.json` 重新登记仍存在的资料。

审计事件只追加；页面刷新后从 SQLite 重新读取任务和事件。每条提示单引用保存 chunk、准则版本、条款、原文和来源，确认时会再次校验引用可解析。

## 12. 问题模板与场景速查

### 12.1 当前支持范围

| 能力 | 输入特征 | 处理方 |
| --- | --- | --- |
| 简单准则问答 | 不带「实施/执行/完成」等动作词 | 主 Agent 检索准则库，直接生成提示单 |
| 银行函证 | 含「银行函证/发函」+ 动作词 | 银行函证专员 |
| 固定资产折旧摊销 | 含「固定资产/折旧/摊销/无形资产」+ 动作词 | 固定资产专员 |
| 组合任务 | 同一条消息同时包含上述两类 | 两个专员顺序执行 |
| 暂不支持 | 存货、收入、应收应付等其他程序 | 计划为空，不会执行（06–11 包待开发） |

简单问答覆盖：函证、工作底稿、审计证据、重要性、风险评估、抽样、关联方、舞弊、通用方法论。

### 12.2 简单准则问答（simple）

| 输入模板 | 预期 |
| --- | --- |
| 银行函证应覆盖哪些账户？审计工作底稿需要记录什么？ | 引用 CSA-1312 第七条、CSA-1131 第十/十一条；直接到提示单 |
| 审计工作底稿应让有经验专业人士了解什么？ | 命中 CSA-1131 第九/十条 |
| 审计证据的充分性和适当性如何判断？ | 命中 CSA-1301 第三条 |
| 重要性的含义是什么？ | 命中 CSA-1221 第十四条 |
| 审计抽样中样本的代表性要求是什么？ | 命中 CSA-1314 第十七条 |
| 关联方交易的审计要求有哪些？ | 命中 CSA-1323 第三条 |
| 重大错报风险的识别和评估程序包括什么？ | 命中 CSA-1211 第三十五/四十四条 |

### 12.3 银行函证（complex）

模板：`对华信精密 2025 年度实施银行函证程序。`

- 默认场景：第 1 次审核因建行差异 50,000.00 阻断 → 自动重试 1 次 → 通过。
- 通过后保留警告：`BANK_DIFF_EXPLAINED_ba_002`（扣收贷款利息、日记账未入账、调整建议）、`BANK_NO_RESPONSE_ba_003`（招行注销未回函、替代程序）、`CROSS_FOOT_JOURNAL_CCB`。

```bash
curl -X POST "http://127.0.0.1:8001/api/mock/reset?force_persistent_difference=true"  # 2 次重试后转人工
curl -X POST "http://127.0.0.1:8001/api/mock/reset?force_tool_error=true"            # 首次工具调用超时
curl -X POST "http://127.0.0.1:8001/api/mock/reset"                                  # 恢复默认
```

### 12.4 固定资产（complex）

模板：`执行固定资产盘点与折旧摊销审计程序并形成底稿。`

首次运行会因 FA-002 少提 12,000.00 与 FA-003 政策年限（120 vs 144）直接转人工（auto_retry=0）。在 `data/engagements/eng_huaxin_2025/documents/` 修改原文件后人工重跑：

1. `13_固定资产及无形资产台账_2025.xlsx`：FA-002「本期账面折旧」748,000 → 760,000.00
2. `14_折旧摊销政策_2025.xlsx`：通用设备「使用月数」144 → 120
3. `02_试算平衡表_2025.xlsx`：科目 1602「期末余额」→ 13,608,750.00

通过后保留提示级警告：FA-004 已提足仍在用、FA-005 处置缺凭证、FA-006 新增缺采购合同。修改数据请直接改原文件，不要新增同名文件（数据集取最早匹配文件）。

### 12.5 组合任务

模板：`对华信精密实施银行函证程序，并执行固定资产折旧摊销测试。`

计划生成两条程序（银行 → 固定资产）；银行重试 1 次后通过，固定资产阻断转人工，按 12.4 修正后重跑汇总。

### 12.6 负例

| 输入 | 预期 |
| --- | --- |
| 最新可持续披露准则对水风险的要求 | 低置信简单任务；无引用，`NO_STANDARDS_EVIDENCE` 警告；不编造条款 |
| 对华信精密存货执行盘点程序并形成底稿。 | 复杂任务但计划为空；确认执行提示「计划没有可执行的程序」，应取消任务 |
