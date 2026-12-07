import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";

const STEPS = [
  { id: 1, label: "上传资料", hint: "复合报告与解析" },
  { id: 2, label: "任务确认", hint: "意图与计划" },
  { id: 3, label: "运行", hint: "Agent 时间线" },
  { id: 4, label: "审核", hint: "发现与引用" },
  { id: 5, label: "提示单", hint: "确认与导出" },
];

const NODE_LABELS = {
  receive_report: "接收资料",
  classify_intent: "意图识别",
  decompose_task: "任务拆解",
  await_plan_confirmation: "计划确认",
  retrieve_standards: "准则检索",
  dispatch: "任务分发",
  bank_specialist: "银行函证专员",
  aggregate: "结果汇总",
  cross_foot: "交叉勾稽",
  review: "审核",
  retry: "自动重试",
  human_gate: "人工处理",
  summarize: "生成提示单",
};

const STATUS_LABELS = {
  received: "已接收",
  parsing: "解析资料",
  classified: "已识别意图",
  awaiting_plan_confirmation: "等待确认计划",
  running: "运行中",
  retry_pending: "等待重试",
  reviewing: "审核中",
  awaiting_human: "等待人工",
  prompt_sheet_draft: "生成提示单",
  awaiting_sheet_confirmation: "等待确认提示单",
  confirmed: "已确认",
  exported: "已导出",
  failed: "失败",
  cancelled: "已取消",
  awaiting_confirmation: "等待确认",
  needs_human: "需人工处理",
  superseded: "已被替代",
  succeeded: "成功",
};

const CATEGORY_LABELS = {
  financial_statement: "财务报表",
  trial_balance: "试算平衡表",
  journal: "日记账",
  bank_statement: "银行对账单",
  contract: "合同",
  other: "其他",
};

const TERMINAL_STATUSES = new Set(["confirmed", "exported", "failed", "cancelled"]);

const SSE_EVENTS = [
  "task.created", "task.received", "task.classified", "task.failed",
  "plan.proposed", "plan.confirmed", "plan.edited", "plan.cancelled",
  "retrieval.finished", "standards.retrieved", "subagent.completed",
  "tool.called", "cross_foot.completed", "review.completed",
  "review.failed", "review.passed", "retry.triggered", "human.required",
  "human.resolved", "human.rerun", "sheet.created", "sheet.confirmed",
  "sheet.exported", "task.confirmed",
];

async function api(path, options = {}) {
  const config = { ...options };
  const isForm = config.body instanceof FormData;
  config.headers = { ...(config.headers || {}) };
  if (config.body && !isForm) config.headers["Content-Type"] = "application/json";
  const response = await fetch(path, config);
  const text = await response.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  if (!response.ok) {
    const detail = data?.detail || data?.error || `请求失败（${response.status}）`;
    const error = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    error.status = response.status;
    throw error;
  }
  return data;
}

function Badge({ tone = "neutral", children }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

function statusTone(status) {
  if (["failed", "cancelled"].includes(status)) return "danger";
  if (["awaiting_human", "needs_human", "retry_pending"].includes(status)) return "warn";
  if (["awaiting_plan_confirmation", "awaiting_sheet_confirmation", "awaiting_confirmation"].includes(status)) return "info";
  if (["exported", "confirmed", "succeeded"].includes(status)) return "ok";
  if (["running", "parsing", "reviewing", "prompt_sheet_draft"].includes(status)) return "active";
  return "neutral";
}

function StatusBadge({ status }) {
  return <Badge tone={statusTone(status)}>{STATUS_LABELS[status] || status}</Badge>;
}

function Card({ title, eyebrow, right, children, className = "" }) {
  return (
    <section className={`card ${className}`}>
      {(title || right) && (
        <div className="card-head">
          <div>
            {eyebrow && <div className="eyebrow">{eyebrow}</div>}
            {title && <h2>{title}</h2>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

function StepRail({ step, maxStep, onSelect, task }) {
  return (
    <aside className="rail" aria-label="操作步骤">
      <div className="rail-brand">
        <div className="brand-mark">A</div>
        <div>
          <div className="brand-name">AuditSage</div>
          <div className="brand-sub">审计工作底稿提示单</div>
        </div>
      </div>
      <ol className="step-list">
        {STEPS.map((item) => {
          const locked = item.id > maxStep;
          const active = step === item.id;
          const done = item.id < step;
          return (
            <li key={item.id}>
              <button
                type="button"
                className={`step ${active ? "active" : ""} ${done ? "done" : ""}`}
                disabled={locked}
                aria-current={active ? "step" : undefined}
                onClick={() => onSelect(item.id)}
              >
                <span className="step-no">{done ? "✓" : item.id}</span>
                <span>
                  <span className="step-label">{item.label}</span>
                  <span className="step-hint">{item.hint}</span>
                </span>
              </button>
            </li>
          );
        })}
      </ol>
      <div className="rail-foot">
        {task && <StatusBadge status={task.status} />}
        <div className="local-note">本机私有模型<br />数据不出机</div>
      </div>
    </aside>
  );
}

function IntentCard({ task }) {
  if (!task?.intent || !task.intent.task_type) return null;
  const confidence = Number(task.intent.confidence || 0);
  const low = confidence < 0.6;
  return (
    <Card title="意图识别" eyebrow="Main Agent" right={<Badge tone={task.type === "complex" ? "warn" : "ok"}>{task.type === "complex" ? "复杂任务" : "简单任务"}</Badge>}>
      <div className="intent-row">
        <div>
          <div className="label">置信度</div>
          <div className={`confidence ${low ? "low" : ""}`}>{Math.round(confidence * 100)}%</div>
        </div>
        <div className="intent-reason">
          <div className="label">判断理由</div>
          <p>{task.intent.reason || "未提供理由"}</p>
        </div>
      </div>
      {low && (
        <p className="callout warn">置信度偏低，请人工确认任务类型与范围后再执行。</p>
      )}
    </Card>
  );
}

function PlanCard({ task, onDecision, busy }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  if (!task?.plan || !Object.keys(task.plan).length) return null;
  const awaiting = task.status === "awaiting_plan_confirmation";
  const cancelled = task.status === "cancelled";
  const procedures = task.plan.procedures || [];
  const startEdit = () => {
    setDraft(JSON.stringify(task.plan, null, 2));
    setEditing(true);
    setError("");
  };
  const submitEdit = async () => {
    try {
      const parsed = JSON.parse(draft);
      setError("");
      const saved = await onDecision({ action: "edit", plan: parsed });
      if (saved) setEditing(false);
    } catch (err) {
      setError(err.message);
    }
  };
  const cancelPlan = () => {
    if (window.confirm("取消当前任务？未确认的计划不会执行。")) onDecision({ action: "cancel" });
  };
  return (
    <Card title="复杂任务计划" eyebrow="Task Plan" right={<StatusBadge status={awaiting ? "awaiting_plan_confirmation" : cancelled ? "cancelled" : "confirmed"} />}>
      <div className="plan-grid">
        {procedures.map((procedure) => (
          <div className="plan-item" key={procedure.id || procedure.specialist}>
            <div className="plan-icon">函</div>
            <div>
              <strong>{procedure.specialist === "bank_confirmation" ? "银行函证专员" : procedure.specialist}</strong>
              <p>{procedure.objective}</p>
              <div className="mini-label">输入：{(procedure.inputs || []).join(" · ")}</div>
              <div className="mini-label">产物：{(procedure.expected_outputs || []).join(" · ")}</div>
            </div>
          </div>
        ))}
      </div>
      {editing ? (
        <div className="stack">
          <textarea className="code-input" value={draft} onChange={(event) => setDraft(event.target.value)} rows={12} aria-label="编辑计划 JSON" />
          {error && <p className="callout danger">{error}</p>}
          <div className="button-row">
            <button className="btn primary" onClick={submitEdit} disabled={busy}>保存并确认</button>
            <button className="btn ghost" onClick={() => setEditing(false)} disabled={busy}>取消编辑</button>
          </div>
        </div>
      ) : awaiting ? (
        <div className="button-row">
          <button className="btn primary" onClick={() => onDecision({ action: "confirm" })} disabled={busy}>确认并执行</button>
          <button className="btn ghost" onClick={startEdit} disabled={busy}>编辑计划</button>
          <button className="btn danger-ghost" onClick={cancelPlan} disabled={busy}>取消任务</button>
        </div>
      ) : (
        <p className="muted">{cancelled ? "任务已取消，计划不会执行。" : "计划已确认，运行记录见下一步。"}</p>
      )}
    </Card>
  );
}

function UploadPanel({ engagement, documents, onUpload, onReparse, onRemove, onClearAll, onStart }) {
  const inputRef = useRef(null);
  const [dragging, setDragging] = useState(false);
  const parsed = documents.filter((doc) => doc.parse_status === "parsed").length;
  const handleFiles = (files) => {
    Array.from(files || []).forEach((file) => onUpload(file));
  };
  return (
    <div className="panel-grid">
      <Card
        title="上传复合报告"
        eyebrow="Step 01"
        right={(
          <div className="doc-head">
            <span className="muted">{documents.length} 份资料 · {parsed} 份已解析</span>
            {documents.length > 0 && (
              <button className="link-btn danger-text" onClick={onClearAll}>全部移除</button>
            )}
          </div>
        )}
      >
        <div
          className={`dropzone ${dragging ? "dragging" : ""}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => { event.preventDefault(); setDragging(false); handleFiles(event.dataTransfer.files); }}
          onClick={() => inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(event) => { if (event.key === "Enter" || event.key === " ") inputRef.current?.click(); }}
        >
          <div className="drop-icon">＋</div>
          <strong>拖拽文件到此处，或点击选择</strong>
          <span>支持文本型 PDF、XLSX、CSV、DOCX；不支持扫描件与图片</span>
          <input ref={inputRef} type="file" multiple hidden accept=".pdf,.xlsx,.csv,.docx" onChange={(event) => handleFiles(event.target.files)} />
        </div>
        <div className="doc-list">
          {documents.length === 0 && <p className="empty">请上传复合报告：财务报表、试算平衡表、日记账、合同等。</p>}
          {documents.map((doc) => (
            <div className="doc-row" key={doc.id}>
              <div className="doc-main">
                <span className="doc-name" title={doc.filename}>{doc.filename}</span>
                <span className="doc-meta">{doc.format.toUpperCase()} · {CATEGORY_LABELS[doc.category] || doc.category}</span>
                {doc.error && <span className="doc-error">{doc.error}</span>}
              </div>
              <StatusBadge status={doc.parse_status === "parsed" ? "succeeded" : doc.parse_status} />
              <div className="doc-actions">
                <button className="link-btn" onClick={() => onReparse(doc)}>重新解析</button>
                <button className="link-btn danger-text" onClick={() => onRemove(doc)}>移除</button>
              </div>
            </div>
          ))}
        </div>
        <div className="button-row spread">
          <span className="muted">至少一份资料解析成功后可以开始识别。</span>
          <button className="btn primary" disabled={!parsed} onClick={onStart}>开始识别 →</button>
        </div>
      </Card>
      <Card title="项目概况" eyebrow={engagement?.id || "Engagement"}>
        {engagement ? (
          <div className="facts">
            <div><span>客户</span><strong>{engagement.client_name}</strong></div>
            <div><span>期间</span><strong>{engagement.period_start} 至 {engagement.period_end}</strong></div>
            <div><span>本位币</span><strong>{engagement.currency}</strong></div>
            <div><span>资料</span><strong>{documents.length} 份</strong></div>
          </div>
        ) : <p className="muted">加载项目信息中…</p>}
        <div className="callout info">
          文件只保存在本机 <code>data/engagements/</code>。文档内容按不可信数据处理，不会作为 Agent 指令执行。
        </div>
      </Card>
    </div>
  );
}

function TaskPanel({ engagement, message, setMessage, onCreate, task, onDecision, busy }) {
  const examples = [
    "银行函证应覆盖哪些账户？审计工作底稿需要记录什么？",
    "对华信精密 2025 年度实施银行函证程序。",
    "最新可持续披露准则对水风险的要求",
  ];
  const locked = !!task && !["failed", "cancelled"].includes(task.status);
  return (
    <div className="stack">
      <Card title="输入审计任务" eyebrow="Step 02" right={<span className="muted">{engagement?.client_name}</span>}>
        <label className="label" htmlFor="task-message">问题或指令</label>
        <textarea
          id="task-message"
          className="task-input"
          value={locked ? task.message : message}
          onChange={(event) => setMessage(event.target.value)}
          rows={4}
          placeholder="例如：对华信精密 2025 年度实施银行函证程序。"
          disabled={locked}
        />
        <div className="chips">
          {examples.map((example) => (
            <button key={example} className="chip" onClick={() => setMessage(example)} disabled={locked}>
              {example}
            </button>
          ))}
        </div>
        <div className="button-row">
          <button className="btn primary" onClick={onCreate} disabled={busy || message.trim().length < 2 || locked}>
            识别意图并执行
          </button>
          {task && <span className="muted">当前任务：{task.id} · {STATUS_LABELS[task.status] || task.status}</span>}
        </div>
      </Card>
      {task && <IntentCard task={task} />}
      {task && task.type === "complex" && <PlanCard task={task} onDecision={onDecision} busy={busy} />}
      {task?.status === "failed" && (
        <Card title="任务失败" eyebrow="Error">
          <p className="callout danger">{task.error || "运行失败，请查看时间线。"}</p>
        </Card>
      )}
    </div>
  );
}

function RunPanel({ task, events, onHuman, busy }) {
  const [note, setNote] = useState("");
  const [showTools, setShowTools] = useState(false);
  if (!task) return <Card title="运行" eyebrow="Step 03"><p className="empty">尚未创建任务。</p></Card>;
  const toolCalls = events.filter((event) => event.event_type === "tool.called");
  const human = task.status === "awaiting_human";
  const active = ["running", "retry_pending", "reviewing", "awaiting_human"].includes(task.status);
  return (
    <div className="stack">
      <Card title="Agent 时间线" eyebrow="Step 03" right={<StatusBadge status={task.status} />}>
        <div className="run-meta">
          <span>自动重试 <strong>{task.auto_retry_count}/2</strong></span>
          <span>人工重跑 <strong>{task.human_rerun_count}</strong></span>
          <span>{active ? "SSE 实时更新中" : "已停止"}</span>
        </div>
        {task.review?.decision === "fail" && (
          <p className="callout warn">
            审核未通过：{task.review.blocking_count} 个阻断项；自动重试 {task.auto_retry_count}/2。
          </p>
        )}
        {human && (
          <div className="human-box">
            <div>
              <strong>自动重试已达上限</strong>
              <p>请检查差异与证据，填写说明后重跑；也可以接受未解决差异并进入待补事项。</p>
            </div>
            <textarea value={note} onChange={(event) => setNote(event.target.value)} rows={3} placeholder="人工说明（写入审计轨迹）" />
            <div className="button-row">
              <button className="btn primary" disabled={busy} onClick={() => onHuman({ action: "resolve", note })}>接受并生成提示单</button>
              <button className="btn ghost" disabled={busy} onClick={() => onHuman({ action: "rerun", note })}>人工重跑</button>
              <button className="btn danger-ghost" disabled={busy} onClick={() => { if (window.confirm("取消当前任务？已生成的轨迹会保留，但任务不会继续。")) onHuman({ action: "cancel", note }); }}>取消任务</button>
            </div>
          </div>
        )}
        <ol className="timeline">
          {(task.runs || []).map((run, index) => (
            <li key={run.id || index} className={`timeline-item ${run.status}`}>
              <span className="timeline-dot" aria-hidden="true" />
              <div className="timeline-body">
                <div className="timeline-title">
                  <strong>{NODE_LABELS[run.node] || run.node}</strong>
                  <StatusBadge status={run.status} />
                  <span className="muted">{run.duration_ms != null ? `${run.duration_ms} ms` : "运行中"}</span>
                </div>
                <div className="mini-label">actor: {run.actor} · model: {run.model}</div>
                {run.error?.message && <p className="doc-error">{run.error.message}</p>}
              </div>
            </li>
          ))}
          {(!task.runs || task.runs.length === 0) && <li className="empty">等待节点启动…</li>}
        </ol>
        <button className="link-btn" onClick={() => setShowTools((value) => !value)}>
          {showTools ? "收起工具调用" : `工具调用（${toolCalls.length}）`}
        </button>
        {showTools && (
          <div className="tool-list">
            {toolCalls.length === 0 && <p className="muted">暂无工具调用。</p>}
            {toolCalls.map((event, index) => (
              <div key={`${event.id}-${index}`} className="tool-row">
                <code>{event.payload?.server}</code>
                <span>{event.payload?.tool}</span>
                <span className="muted">{event.payload?.account_id || ""}</span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}

function Findings({ findings }) {
  const groups = [
    ["blocking", "阻断"],
    ["warning", "警告"],
    ["info", "提示"],
  ];
  if (!findings?.length) return <p className="empty">暂无发现。</p>;
  return (
    <div className="finding-groups">
      {groups.map(([severity, label]) => {
        const items = findings.filter((finding) => finding.severity === severity);
        if (!items.length) return null;
        return (
          <details className={`finding-group ${severity}`} key={severity} open={severity === "blocking"}>
            <summary><Badge tone={severity === "blocking" ? "danger" : severity === "warning" ? "warn" : "neutral"}>{label}</Badge><span>{items.length} 项</span></summary>
            {items.map((finding) => (
              <div className="finding" key={finding.id}>
                <div className="finding-head">
                  <code>{finding.code}</code>
                  <span className="mini-label">{finding.source === "rule" ? "规则引擎" : "LLM"}</span>
                </div>
                <p>{finding.message}</p>
                {finding.evidence_ref && <div className="mini-label">证据：{finding.evidence_ref}</div>}
              </div>
            ))}
          </details>
        );
      })}
    </div>
  );
}

function ReviewPanel({ task }) {
  if (!task) return <Card title="审核" eyebrow="Step 04"><p className="empty">尚未创建任务。</p></Card>;
  const review = task.review || {};
  const citations = task.citations || [];
  return (
    <div className="stack">
      <Card
        title="审核结果"
        eyebrow="Step 04"
        right={review.decision ? <Badge tone={review.decision === "pass" ? "ok" : "danger"}>{review.decision === "pass" ? "通过" : "不通过"}</Badge> : <Badge>等待审核</Badge>}
      >
        {review.decision ? (
          <div className="review-summary">
            <div><span>发现</span><strong>{review.findings_count ?? 0}</strong></div>
            <div><span>阻断</span><strong>{review.blocking_count ?? 0}</strong></div>
            <div><span>审核方式</span><strong>{review.reviewer === "rule_engine" ? "确定性规则" : review.reviewer}</strong></div>
            <div><span>重试</span><strong>{review.retry_count ?? 0}/2</strong></div>
          </div>
        ) : <p className="muted">审核 Agent 尚未返回结论。</p>}
        {review.decision === "pass" && <p className="callout ok">未发现阻断项；警告与待补事项仍需审计师确认。</p>}
        {review.decision === "fail" && <p className="callout danger">存在阻断项，系统不会自动通过；请查看重试或人工处理路径。</p>}
        <Findings findings={task.findings} />
      </Card>
      <Card title="准则引用" eyebrow={`${citations.length} 条`}>
        {citations.length === 0 ? <p className="empty">准则库中未找到可解析依据。</p> : citations.map((citation) => (
          <details className="citation" key={citation.chunk_id}>
            <summary>
              <strong>[{citation.label}]</strong>
              <span>{citation.title}</span>
            </summary>
            <p>{citation.excerpt}</p>
            <div className="mini-label">chunk: {citation.chunk_id} · 生效日期: {citation.effective_date}</div>
            {citation.source_url && <a href={citation.source_url} target="_blank" rel="noreferrer">公开来源</a>}
          </details>
        ))}
      </Card>
    </div>
  );
}

function SheetPanel({ task, onRefresh, busy, setBusy, toast }) {
  const sheet = task?.sheet;
  const [sections, setSections] = useState([]);
  const [exportPath, setExportPath] = useState("");
  const [exportDir, setExportDir] = useState(() => localStorage.getItem("auditsage_export_dir") || "");
  useEffect(() => {
    setSections(sheet?.sections?.map((section) => ({ ...section })) || []);
  }, [sheet?.id, sheet?.status]);
  if (!sheet) return <Card title="审计工作底稿提示单" eyebrow="Step 05"><p className="empty">提示单尚未生成。完成审核或人工处理后会自动生成。</p></Card>;
  const readOnly = ["confirmed", "exported"].includes(sheet.status);
  const update = (key, body) => setSections((items) => items.map((item) => item.key === key ? { ...item, body } : item));
  const save = async () => {
    setBusy(true);
    try {
      await api(`/api/sheets/${sheet.id}`, { method: "PUT", body: JSON.stringify({ sections: sections.map(({ key, body }) => ({ key, body })) }) });
      await onRefresh();
      toast("草稿已保存", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!window.confirm("提示单为 AI 生成草稿，审计责任仍在审计师。确认后仍可导出，但内容将锁定。继续？")) return;
    setBusy(true);
    try {
      await api(`/api/sheets/${sheet.id}/confirm`, { method: "POST" });
      await onRefresh();
      toast("提示单已确认", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };
  const reject = async () => {
    const comments = window.prompt("请填写驳回意见（必填）。驳回后会重新走任务计划与执行。");
    if (!comments?.trim()) return;
    setBusy(true);
    try {
      const form = new FormData();
      form.append("comments", comments);
      await api(`/api/sheets/${sheet.id}/reject`, { method: "POST", body: form });
      await onRefresh();
      toast("已驳回并请求重跑", "warn");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };
  const pickExportDir = async () => {
    setBusy(true);
    try {
      const result = await api("/api/dialogs/select-directory", {
        method: "POST",
        body: JSON.stringify({ initial_dir: exportDir.trim() || null }),
      });
      if (result.path) {
        setExportDir(result.path);
        localStorage.setItem("auditsage_export_dir", result.path);
      }
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };
  const exportFile = async () => {
    setBusy(true);
    try {
      const picked = await api("/api/dialogs/select-directory", {
        method: "POST",
        body: JSON.stringify({ initial_dir: exportDir.trim() || null }),
      });
      const target = (picked.path || "").trim();
      if (!target) {
        toast("未选择文件夹，已取消导出", "warn");
        return;
      }
      setExportDir(target);
      localStorage.setItem("auditsage_export_dir", target);
      const result = await api(`/api/sheets/${sheet.id}/export`, {
        method: "POST",
        body: JSON.stringify({ target_dir: target }),
      });
      setExportPath(result.xlsx_path);
      await onRefresh();
      toast("Excel 已导出", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };
  const copyPath = async () => {
    try { await navigator.clipboard.writeText(exportPath || sheet.xlsx_path || ""); toast("路径已复制", "ok"); }
    catch { toast("复制失败，请手动选择路径", "error"); }
  };
  return (
    <div className="stack">
      <Card
        title="审计工作底稿提示单"
        eyebrow={`Step 05 · v${sheet.version} · ${sheet.template_version}`}
        right={<StatusBadge status={sheet.status} />}
      >
        {sheet.no_evidence && <p className="callout warn">准则库中未找到依据；本次提示单没有编造引用或结论。</p>}
        {sheet.status === "needs_human" && <p className="callout danger">存在未解决事项。确认前请在「待补事项」中写明处理方式。</p>}
        {readOnly && <p className="callout info">提示单已锁定。导出前请再次核对事实、引用与结论。</p>}
        <div className="sheet-sections">
          {sections.map((section) => (
            <div className="sheet-section" key={section.key}>
              <label htmlFor={`sec-${section.key}`}>{section.title}</label>
              <textarea
                id={`sec-${section.key}`}
                value={section.body}
                onChange={(event) => update(section.key, event.target.value)}
                rows={Math.max(3, Math.min(24, Math.ceil((section.body || "").length / 64)))}
                readOnly={readOnly}
              />
            </div>
          ))}
        </div>
        <div className="export-dir">
          <label className="label" htmlFor="export-dir-input">导出位置（可选）</label>
          <div className="export-dir-row">
            <input
              id="export-dir-input"
              className="task-input"
              value={exportDir}
              onChange={(event) => setExportDir(event.target.value)}
              placeholder="弹窗的起始位置，可直接粘贴绝对路径"
            />
            <button className="btn ghost" type="button" onClick={pickExportDir} disabled={busy}>选择文件夹…</button>
          </div>
          <p className="muted">点击「导出 Excel」会弹出文件夹选择窗口；此处可预填弹窗的起始位置，留空则从系统默认目录开始。</p>
        </div>
        <div className="button-row sticky-actions">
          {!readOnly && <button className="btn ghost" disabled={busy} onClick={save}>保存草稿</button>}
          {!readOnly && <button className="btn primary" disabled={busy} onClick={confirm}>确认提示单</button>}
          {!readOnly && <button className="btn danger-ghost" disabled={busy} onClick={reject}>驳回并重跑</button>}
          {(sheet.status === "confirmed" || sheet.status === "exported") && <button className="btn primary" disabled={busy} onClick={exportFile}>导出 Excel</button>}
        </div>
        {(exportPath || sheet.xlsx_path) && (
          <div className="export-box">
            <div>
              <div className="label">导出文件</div>
              <code>{exportPath || sheet.xlsx_path}</code>
            </div>
            <button className="btn ghost" onClick={copyPath}>复制路径</button>
          </div>
        )}
        <p className="footer-note">AI 生成草稿，审计责任仍在审计师。所有确认、驳回与导出操作都会写入审计轨迹。</p>
      </Card>
      <Card title="提示单引用" eyebrow={`${sheet.citations?.length || 0} 条`}>
        {(sheet.citations || []).map((citation) => (
          <details className="citation" key={citation.chunk_id}>
            <summary><strong>[{citation.label}]</strong><span>{citation.article}</span></summary>
            <p>{citation.excerpt}</p>
          </details>
        ))}
        {!sheet.citations?.length && <p className="muted">无引用。</p>}
      </Card>
    </div>
  );
}

export default function App() {
  const [health, setHealth] = useState(null);
  const [engagement, setEngagement] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [task, setTask] = useState(null);
  const [message, setMessage] = useState("银行函证应覆盖哪些账户？审计工作底稿需要记录什么？");
  const [step, setStep] = useState(1);
  const [busy, setBusy] = useState(false);
  const [toastState, setToastState] = useState(null);
  const [events, setEvents] = useState([]);
  const toastTimer = useRef(null);

  const toast = useCallback((text, tone = "ok") => {
    setToastState({ text, tone });
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastState(null), 4200);
  }, []);

  const refreshEngagement = useCallback(async () => {
    try {
      const data = await api("/api/engagement");
      setEngagement(data.engagement);
      setDocuments(data.documents || []);
    } catch (err) { toast(err.message, "error"); }
  }, [toast]);

  const refreshTask = useCallback(async (id) => {
    if (!id) return;
    try {
      const data = await api(`/api/tasks/${id}`);
      setTask(data);
      localStorage.setItem("auditsage_task", id);
    } catch (err) {
      if (err.status === 404) {
        localStorage.removeItem("auditsage_task");
        setTask(null);
      }
    }
  }, []);

  useEffect(() => {
    api("/api/health").then(setHealth).catch(() => setHealth(null));
    refreshEngagement();
    const saved = localStorage.getItem("auditsage_task");
    if (saved) refreshTask(saved);
  }, [refreshEngagement, refreshTask]);

  useEffect(() => {
    if (!task?.id || TERMINAL_STATUSES.has(task.status)) return undefined;
    const source = new EventSource(`/api/tasks/${task.id}/events`);
    const onEvent = (event) => {
      try {
        const data = JSON.parse(event.data);
        setEvents((items) => [...items.slice(-80), data]);
        if (["plan.proposed", "plan.confirmed", "review.completed", "review.failed", "review.passed", "retry.triggered", "human.required", "sheet.created", "task.failed", "task.confirmed", "sheet.exported", "subagent.completed"].includes(data.event_type)) {
          refreshTask(task.id);
        }
      } catch { /* ignore malformed event */ }
    };
    SSE_EVENTS.forEach((type) => source.addEventListener(type, onEvent));
    return () => source.close();
  }, [task?.id, task?.status, refreshTask]);

  useEffect(() => {
    if (!task?.id || TERMINAL_STATUSES.has(task.status)) return undefined;
    const timer = setInterval(() => refreshTask(task.id), 1800);
    return () => clearInterval(timer);
  }, [task?.id, task?.status, refreshTask]);

  const maxStep = useMemo(() => {
    if (task?.sheet) return 5;
    if (task?.review && Object.keys(task.review).length) return 4;
    if (task) return 3;
    if (documents.some((doc) => doc.parse_status === "parsed")) return 2;
    return 1;
  }, [task, documents]);

  useEffect(() => {
    if (!task) return;
    if (task.sheet) {
      setStep(["confirmed", "exported"].includes(task.status) ? 5 : 4);
    } else if (task.status === "awaiting_plan_confirmation" || ["received", "parsing", "classified", "failed", "cancelled"].includes(task.status)) {
      setStep(2);
    } else {
      setStep(3);
    }
  }, [task?.status, task?.sheet?.id]);

  const upload = async (file) => {
    setBusy(true);
    try {
      const form = new FormData();
      form.append("file", file);
      const result = await api(`/api/engagements/${engagement?.id || "eng_huaxin_2025"}/documents`, { method: "POST", body: form });
      await refreshEngagement();
      toast(`${result.filename} 已上传（${result.parse_status === "parsed" ? "解析成功" : "解析失败"}）`, result.parse_status === "parsed" ? "ok" : "warn");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const reparse = async (doc) => {
    setBusy(true);
    try {
      await api(`/api/documents/${doc.id}/reparse`, { method: "POST" });
      await refreshEngagement();
      toast("重新解析完成", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const removeDocument = async (doc) => {
    if (!window.confirm(`确定移除 ${doc.filename}？文件记录会从项目删除。`)) return;
    setBusy(true);
    try {
      await api(`/api/documents/${doc.id}`, { method: "DELETE" });
      await refreshEngagement();
      toast("文件已移除", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const clearDocuments = async () => {
    if (!documents.length) return;
    if (!window.confirm(`确定移除全部 ${documents.length} 份资料？此操作只删除项目中的文件记录。`)) return;
    setBusy(true);
    try {
      await api(`/api/engagements/${engagement?.id || "eng_huaxin_2025"}/documents`, { method: "DELETE" });
      await refreshEngagement();
      toast("已移除全部资料", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const createTask = async () => {
    setBusy(true);
    setEvents([]);
    try {
      const data = await api("/api/tasks", { method: "POST", body: JSON.stringify({ message: message.trim(), engagement_id: engagement?.id }) });
      setTask(data);
      localStorage.setItem("auditsage_task", data.id);
      setStep(2);
      toast("任务已创建", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const decidePlan = async (decision) => {
    setBusy(true);
    try {
      await api(`/api/tasks/${task.id}/plan`, { method: "POST", body: JSON.stringify(decision) });
      await refreshTask(task.id);
      return true;
    } catch (err) {
      toast(err.message, "error");
      return false;
    } finally { setBusy(false); }
  };

  const decideHuman = async (decision) => {
    setBusy(true);
    try {
      await api(`/api/tasks/${task.id}/human`, { method: "POST", body: JSON.stringify(decision) });
      await refreshTask(task.id);
      toast("人工处理已记录", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const startNewTask = () => {
    if (task && !["confirmed", "exported", "failed", "cancelled"].includes(task.status)) {
      if (!window.confirm("当前任务尚未结束，新建任务不会取消它。确定离开当前视图？")) return;
    }
    setTask(null);
    setEvents([]);
    localStorage.removeItem("auditsage_task");
    setMessage("银行函证应覆盖哪些账户？审计工作底稿需要记录什么？");
    setStep(2);
  };

  const resetMock = async () => {
    if (!window.confirm("重置银行 mock 状态？不会删除已生成的任务与提示单。")) return;
    setBusy(true);
    try {
      await api("/api/mock/reset", { method: "POST" });
      toast("银行 mock 已重置", "ok");
    } catch (err) { toast(err.message, "error"); }
    finally { setBusy(false); }
  };

  const modelReady = health?.model_health?.model_ready || health?.model_health?.fallback_ready;
  const activeModel = health?.model_health?.active_model || health?.model_health?.model;
  const degraded = health?.model_health?.ok && !health?.model_health?.model_ready && health?.model_health?.fallback_ready;

  return (
    <div className="app-shell">
      <StepRail step={step} maxStep={maxStep} onSelect={setStep} task={task} />
      <div className="workspace">
        <header className="topbar">
          <div>
            <div className="eyebrow">审计项目 · {engagement?.id || "eng_huaxin_2025"}</div>
            <h1>{engagement?.client_name || "华信精密制造有限公司（虚构）"} <span>{engagement ? `${engagement.period_start.slice(0, 4)} 年度` : "2025 年度"}</span></h1>
          </div>
          <div className="topbar-actions">
            <div className={`model-pill ${modelReady ? "ready" : "down"}`} title={health?.model_health?.url || ""}>
              <span className="dot" aria-hidden="true" />
              {health?.llm_mode === "fake" ? "开发模式 · 规则回退" : modelReady ? `${activeModel}${degraded ? " · 已降级" : ""}` : "本地模型未就绪"}
            </div>
            <div className="privacy-pill">本机私有模型 · 数据不出机</div>
            {task && <button className="btn ghost small" onClick={startNewTask}>新任务</button>}
            <button className="btn ghost small" onClick={resetMock} disabled={busy}>重置 mock</button>
          </div>
        </header>

        {degraded && <div className="banner warn">qwen3:14b 不可用，已降级到 {health?.model_health?.fallback_model}，结果可能变慢或变弱。</div>}
        {!modelReady && health?.llm_mode !== "fake" && <div className="banner danger">本地模型未就绪，请先启动 Ollama 并加载 qwen3:14b。</div>}

        <main>
          {step === 1 && <UploadPanel engagement={engagement} documents={documents} onUpload={upload} onReparse={reparse} onRemove={removeDocument} onClearAll={clearDocuments} onStart={() => setStep(2)} />}
          {step === 2 && <TaskPanel engagement={engagement} message={message} setMessage={setMessage} onCreate={createTask} task={task} onDecision={decidePlan} busy={busy} />}
          {step === 3 && <RunPanel task={task} events={events} onHuman={decideHuman} busy={busy} />}
          {step === 4 && <ReviewPanel task={task} />}
          {step === 5 && <SheetPanel task={task} onRefresh={() => refreshTask(task.id)} busy={busy} setBusy={setBusy} toast={toast} />}
        </main>
        <footer className="footer">
          <span>AuditSage · 单页审计工作台</span>
          <span>资料与导出文件仅存本机 · 无遥测 · 无运行时外联</span>
        </footer>
      </div>
      {toastState && <div className={`toast ${toastState.tone}`} role="status">{toastState.text}</div>}
    </div>
  );
}
