"""
Web 接口层（src.api）。

【这一层是干嘛的？】
相当于餐厅的「前厅与服务员」：
- 只负责接收 HTTP 请求、用 Pydantic 校验参数、通过 Depends 注入 Service、把结果或异常转成标准 HTTP 响应；
- 绝不在这里直接写 MongoDB 查询、Prompt 拼接或复杂的业务判断。
"""
