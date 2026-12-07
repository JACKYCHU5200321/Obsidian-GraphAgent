"""
接口契约层（src.schemas）。

【这一层是干嘛的？】
所有进出 FastAPI 接口的数据结构（DTO：Data Transfer Object）都集中定义在这里：
1. 自动做参数校验（比如标题不能为空、意图只能是 learning/organize），非法请求在入口就被拦下；
2. 自动生成规范的 OpenAPI / Swagger 接口文档（访问 http://127.0.0.1:8000/docs 即可查看）；
3. 让路由层、服务层、前端对数据结构有统一且明确的「契约」。
"""
