# CogniDuo — Local Hybrid-RAG & Graph-Assisted Study Agent for Obsidian

<p align="left">
  <img src="https://img.shields.io/badge/Python-3.11-blue?style=flat-square&logo=python" alt="Python" />
  <img src="https://img.shields.io/badge/FastAPI-0.141+-009688?style=flat-square&logo=fastapi" alt="FastAPI" />
  <img src="https://img.shields.io/badge/LangGraph-1.2+-1C3C3C?style=flat-square" alt="LangGraph" />
  <img src="https://img.shields.io/badge/Qdrant-Vector%20Store-DC2626?style=flat-square&logo=qdrant" alt="Qdrant" />
  <img src="https://img.shields.io/badge/MongoDB-Document%20Store-47A248?style=flat-square&logo=mongodb" alt="MongoDB" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react" alt="React" />
  <img src="https://img.shields.io/badge/TailwindCSS-v4-38B2AC?style=flat-square&logo=tailwind-css" alt="Tailwind CSS" />
</p>

CogniDuo 是一个面向本地 Obsidian 知识库的双屏伴学与笔记整理 Agent（左屏阅读/记录 Markdown 与 PDF，右屏检索答疑与知识图谱梳理）。系统采用读写分离的双流水线架构，所有大模型与重排计算走 OpenAI 兼容 API，本地仅运行轻量存储与编排进程。

---

## 1. 系统架构与核心实现

### 1.1 读写分离双流水线（CQRS）
- **写侧摄入流水线（`main.py` / `src/ingestion/`）**：
  - **文件监听与增量同步**：基于 `watchdog` 实现尾沿防抖（Trailing-Edge Debounce），支持单文件及整文件夹新增、修改、删除与重命名/跨目录移动；文件移动仅更新 MongoDB 与 Qdrant 中的路径元数据，不重复调用 Embedding。
  - **多格式加载与隐私过滤**：通过 `BaseDocumentLoader` 分发 `.md` 与 `.pdf`（`pymupdf4llm`）；提供 `.ragignore` 路径匹配与 YAML Frontmatter（`private: true` / `rag: ignore`）双层拦截，命中时级联清理已有索引。
  - **多模态图片水合**：解析笔记中引用的本地图片，调用视觉模型生成文本描述并在内存中注入对应段落（不修改原笔记文件）。
  - **Parent-Child 结构化切块**：剥离顶部 YAML 属性头，按 `H1~H3` 切分父块（自动向下合并无正文的空标题块，并对超过 `1800` 字符的长章节做带章节面包屑的二次分段），再按 `300` 字符（重叠 `50`）切分子块；使用确定性 `uuid5` 保证重复入库幂等，且在全部子块向量计算完成后再替换旧数据。
  - **知识三元组抽取**：对父块并发调用 Function Calling 提取 `(source, relation, target)` 边并持久化至 MongoDB `knowledge_edges`。

- **读侧推理流水线（`server.py` / `src/agent/`）**：
  - **LangGraph 状态机编排**：统一管理意图分类（`router`）、学习模式（`retrieve -> learning_agent ⇄ ToolNode(web_search)`）与整理模式（`organize_graph -> organize_agent`）。
  - **三段式 Hybrid RAG 检索**：
    1. **双路召回**：Qdrant 稠密向量检索（Dense Bi-Encoder，Top-20 子块回捞父块）与内存轻量 Okapi BM25 稀疏检索（支持代码驼峰标识符拆分、中文 Bigram 与文件名匹配，Top-15 父块）并行执行，均支持按单文件或文件夹递归范围过滤；
    2. **倒排秩融合（RRF）**：按 `1 / (60 + rank)` 融合两路候选并去重（Top-16）；
    3. **交叉编码器重排（Cross-Encoder Rerank）**：调用 `/v1/rerank`（如 `Qwen3-Reranker-8B`）重排并按最低相关性阈值剔除噪音（Top-5），外部接口超时或异常时自动降级回退至融合排序。
  - **轻量图拓扑分析（整理模式）**：按选定范围从 MongoDB 加载三元组，在内存中通过 `NetworkX` 计算度中心度（核心枢纽节点）与连通分量（游离孤岛子图），生成拓扑摘要供推理模型输出整理与 `[[双向链接]]` 建议。
  - **会话记忆与流式网关**：通过线程池包装的 `MongoDBSaver` 非阻塞持久化多轮对话状态，删除会话时级联清理对应 `checkpoints`；FastAPI 通过 SSE 推送阶段状态、命中来源与逐字生成流。

### 1.2 分层解耦与本地资源约束
- **代码分层**：拆分为 `api`（路由、依赖注入、全局异常与 `X-Request-ID` 中间件）→ `services`（用例编排）→ `repositories`（隔离全部 MongoDB / Qdrant 读写）→ `core`（Pydantic Settings、滚动日志、连接池生命周期、异步指数退避重试），辅以 `schemas` 定义严格接口契约。
- **本地存储与内存边界**：`docker-compose.yml` 为 MongoDB（限制 WiredTiger 缓存 `0.5GB`）与 Qdrant 设定 `1GB` 容器内存上限；运行期缓存（`tiktoken` 词表、测试缓存、临时文件）与滚动日志均定向至项目目录，数据库卷挂载至独立磁盘分区。

---

## 2. 模型路由与职责分工

所有模型端点均通过 `.env` 配置解耦，可按需替换为任意 OpenAI 兼容服务：

| 配置项 | 默认模型示例 | 承担职责 |
| :--- | :--- | :--- |
| `ROUTER_MODEL` | `deepseek-flash` | 自动意图二分类（`learning` / `organize`）及 RAGAS 离线评测裁判 |
| `LEARNING_MODEL` | `qwen4-max` | 学习模式多轮答疑与 ReAct 联网工具调用（Tavily） |
| `DEEPSEEK_MODEL` | `deepseek-v4-pro` | 整理模式图拓扑推理、知识盲区分析与双链规划 |
| `EXTRACTION_MODEL` | `deepseek-flash` | 写侧父块知识三元组结构化抽取 |
| `EMBEDDING_MODEL` | `Qwen/Qwen3-VL-Embedding-8B` | 1024 维文本向量化（支持独立配置 `EMBEDDING_BASE_URL`） |
| `RERANK_MODEL` | `Qwen/Qwen3-Reranker-8B` | 候选父块 Cross-Encoder 重排序与低分过滤 |
| `VISION_MODEL` | `qwen-vl-max` | 笔记内引用图片的多模态文本转译 |

---

## 3. 目录结构

```text
ObsidianAgent/
├── pyproject.toml                  # Ruff 与 Pytest 配置
├── docker-compose.yml              # Qdrant + MongoDB 容器编排（含内存限制与 healthcheck）
├── .env.example                    # 环境变量配置模板
├── server.py                       # FastAPI 服务启动入口
├── main.py                         # Watchdog 常驻监听与异步消费队列入口
├── scan_vault.py                   # 增量扫描与 --rechunk 快速重切 CLI
├── scripts/
│   ├── generate_eval_dataset.py    # 从现有父块跨文件抽样生成评测问答集
│   ├── run_ragas_eval.py           # Hybrid RAG 检索与生成质量评测运行器
│   └── repair_qdrant.py            # Qdrant payload 倒排索引原地重建脚本
├── src/
│   ├── core/                       # 配置、结构化日志、领域异常、数据库连接管理、异步重试
│   ├── schemas/                    # 请求/响应/错误/健康检查 Pydantic 模型
│   ├── repositories/               # Session / File / Document / Graph 数据访问层
│   ├── services/                   # Session CRUD、目录树与状态统计、SSE 对话编排服务
│   ├── api/                        # FastAPI 工厂、Depends 装配与领域路由
│   ├── ingestion/                  # Loaders(MD/PDF)、隐私过滤、视觉水合、切块、三元组抽取、入库与监听
│   └── agent/                      # Prompt 模板、State、BM25+RRF、Reranker、Retriever、NetworkX 分析、LangGraph
├── tests/
│   ├── unit/                       # 核心组件、切块、防抖、BM25/RRF、Reranker 降级与评测公式离线单测
│   ├── integration/                # 基于内存 Fake 仓储的 FastAPI 接口集成测试
│   └── evals/                      # RAGAS 指标计算实现（Hit Rate / MRR / Context Precision / Recall / Faithfulness）
└── frontend/                       # React 19 + TypeScript + Vite + Tailwind CSS v4 前端工作台
    └── src/
        ├── types/                  # 前后端契约类型定义
        ├── services/api.ts         # REST 请求与 SSE 流式分帧解析
        ├── utils/markdown.tsx      # Markdown 预处理与 Obsidian [[双链]] 渲染
        ├── components/             # TopBar / Sidebar / ChatInput / MessageBubble / ContextPanel
        └── App.tsx                 # 主界面状态协调
```

---

## 4. 本地部署与运行

### 4.1 启动存储容器
若存储盘为 exFAT 格式，建议先挂载 NTFS VHDX 虚拟盘（如 `V:`）以保证容器文件锁兼容，随后启动数据库：
```bash
docker-compose up -d
```

### 4.2 配置环境变量与初始化索引
```bash
cp .env.example .env
# 编辑 .env 填入 OBSIDIAN_VAULT_PATH 及对应模型 API Key

python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt

# 首次全量/增量扫描入库
python scan_vault.py
```

### 4.3 启动服务
```bash
# 终端 1：文件变动监听进程
python main.py

# 终端 2：FastAPI 服务（OpenAPI 文档：http://127.0.0.1:8000/docs）
python server.py

# 终端 3：前端开发服务器（http://localhost:5173）
cd frontend
npm install
npm run dev
```

---

## 5. 代码检查、测试与 RAGAS 评测

```bash
# 1. 静态检查（Ruff）与离线单元/集成测试（无需数据库连接，不消耗 API 额度）
.\venv\Scripts\ruff.exe check server.py main.py scan_vault.py src tests scripts
.\venv\Scripts\pytest.exe

# 2. 调整切块策略后快速重建父子块与向量（保留已有知识图谱三元组）
python scan_vault.py --rechunk

# 3. 检索质量量化评测（生成本地测试集 -> 输出 logs/ragas_eval_report.md 逐题诊断报告）
python scripts/generate_eval_dataset.py --count 8
python scripts/run_ragas_eval.py
# 可选：追加 --with-generation 同时评测生成回答的 Faithfulness

# 4. 前端 Lint 与生产构建校验
cd frontend
npm run lint
npm run build

# 5. 索引维护：若异常断电导致 Qdrant payload 索引损坏报 500，原地重建字段索引
python scripts/repair_qdrant.py
```

---

## 6. HTTP API 概览

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/health` | 探测 MongoDB 与 Qdrant 连通性（正常返回 `200`，降级返回 `503`） |
| `POST` | `/api/sessions` | 创建会话（`201 Created`） |
| `GET` | `/api/sessions?limit=50&offset=0` | 分页获取会话列表（按更新时间倒序） |
| `PATCH` | `/api/sessions/{session_id}` | 重命名会话（不存在返回 `404`） |
| `DELETE` | `/api/sessions/{session_id}` | 删除会话并级联清理 LangGraph `checkpoints` |
| `GET` | `/api/sessions/{session_id}/history` | 获取过滤工具调用中间消息后的会话历史 |
| `GET` | `/api/vault-tree` | 获取已同步文件夹与文件树 |
| `GET` | `/api/vault/status` | 获取文件同步状态分布与 `error / partial` 文件列表 |
| `POST` | `/api/chat` | SSE 流式问答接口（推送 `status` / `meta` / `context` / `message` 事件） |

---

## License
MIT License
