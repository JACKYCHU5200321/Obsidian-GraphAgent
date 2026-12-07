"""
应用服务层（src.services）。

【这一层是干嘛的？】
Service 层负责编排具体的业务用例（相当于餐厅的「主厨」）：
- 向下调用 Repository（读写数据库）和 Agent（运行 LangGraph 状态机）；
- 向上给 API 路由层提供干净的业务方法；
- 抛出语义清晰的领域异常（如 NotFoundError），不关心 HTTP 状态码或前端框架。
"""
