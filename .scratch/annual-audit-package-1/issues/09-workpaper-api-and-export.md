# 09 底稿 API、签认与整套导出

Status: ready-for-agent
Type: task
Depends: 08
Design: [spec.md](../spec.md)

## 目标

把底稿能力暴露给 UI 和导出，同时保留 V1 提示单接口。

## 范围

- 新增 API：
  - `GET /api/engagements/{id}/data-requirements`
  - `GET /api/engagements/{id}/templates`
  - `GET /api/tasks/{id}/procedures`
  - `GET /api/tasks/{id}/workpapers`
  - `GET /api/workpapers/{id}`
  - `PUT /api/workpapers/{id}`
  - `POST /api/workpapers/{id}/signoff`
  - `POST /api/workpapers/{id}/reject`
  - `POST /api/workpapers/{id}/evidence`
  - `POST /api/tasks/{id}/workpapers/export`
  - `POST /api/tasks/{id}/procedures/{procedure_id}/rerun`
- 扩展 `GET /api/tasks/{id}`：返回 `procedures`、`workpapers` 摘要。
- 扩展 `POST /api/tasks/{id}/plan`：校验 specialist 已注册、参数白名单、必需输入。
- 实现整套导出：
  - `汇总`、`固定资产`、`应收`、`应付`、`银行核对`、`例外清单`、`证据索引`、`准则引用`；
  - 同时输出 JSON sidecar；
  - 金额两位小数、日期合法、可被 openpyxl 重新打开。
- 保留 V1 `GET/PUT /api/sheets/*`、确认/驳回/导出接口。
- 增加 API 测试：未签认不能导出、编辑叙述触发复核、非法计划返回 400/409。

## 退出条件

- 三个程序的部分/全部结果都能通过 API 查看。
- 底稿签认后整套导出成功；未签认导出被拒绝。
- 旧提示单导出仍可用。
- 计划中的未知 specialist 被拒绝。
- 所有导出文件路径写入审计轨迹。

## 备注

导出是「整套底稿」新增能力，不替代 V1 单提示单导出。
