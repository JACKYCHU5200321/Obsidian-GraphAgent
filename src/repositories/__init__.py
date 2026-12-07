"""
数据访问层（src.repositories）。

【这一层是干嘛的？】
在企业级架构里，Repository（仓储层）是「唯一允许直接写 MongoDB / Qdrant 查询语句的地方」：
- 业务层（Service）和路由层（API）只调用语义化的方法（如 session_repo.delete_with_checkpoints(id)），
  不关心底层表名、索引名或数据库语法；
- 将来如果想换数据库、加缓存或写单元测试 Mock，只需要替换这一层即可。
"""
