# Local-first deployment with a private model

AuditSage V1 is a single-auditor, local-first application: audit documents and workpapers stay on the auditor's machine, and all model inference runs against a private model inside the same trust boundary. We chose this over a public SaaS or third-party LLM API because audit evidence is highly sensitive and must not leave the firm's environment; the cost is that model capability is bounded by local hardware.
