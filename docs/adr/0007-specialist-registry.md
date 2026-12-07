# Specialist registry and procedure loop

V1 的 LangGraph 图里固定写死 `bank_specialist` 节点，任务分发只发事件，新增一种审计程序就必须改图。第一包改为 `Specialist` 协议 + 注册表 + 通用程序循环：计划中的每个 `specialist` 必须已注册，`run_procedure` 按当前程序调用对应专员，`review_procedure` 按程序复核和重试，全部程序结束后再做任务级交叉勾稽；V1 银行函证包装成 `LegacyBankConfirmationSpecialist` 保留兼容。代价是多一层抽象、状态字段和图分支，但新增程序只需注册专员和数据模板，不必重接主图，重试也能限制在出问题的程序上。
