"""
基础设施核心层（src.core）。

企业级分层架构中，core 层负责提供「与具体业务无关、但全系统都要用到」的通用能力：
- config.py     : 集中式配置管理与 E 盘缓存重定向
- logging.py    : 统一结构化日志（带 request_id 追踪 + E 盘日志轮转）
- exceptions.py : 统一业务异常体系（让接口报错格式规范一致）
- database.py   : MongoDB / Qdrant 连接生命周期管理、建索引与健康检查
- retry.py      : 外部 API 异步重试（指数退避 + 抖动 + 区分可重试异常）
"""
