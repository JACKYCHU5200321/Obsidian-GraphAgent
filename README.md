# 🧠 CogniDuo (ObsidianAgent): 企业级本地双屏学习与知识整理 AI Agent

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11-blue?style=flat-square&logo=python" alt="Python Version" />
  <img src="https://img.shields.io/badge/FastAPI-0.141+-009688?style=flat-square&logo=fastapi" alt="FastAPI" />
  <img src="https://img.shields.io/badge/LangGraph-1.2+-1C3C3C?style=flat-square" alt="LangGraph" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react" alt="React" />
  <img src="https://img.shields.io/badge/TailwindCSS-v4-38B2AC?style=flat-square&logo=tailwind-css" alt="Tailwind CSS" />
  <img src="https://img.shields.io/badge/Qdrant-Vector%20DB-DC2626?style=flat-square&logo=qdrant" alt="Qdrant" />
  <img src="https://img.shields.io/badge/MongoDB-Document%20DB-47A248?style=flat-square&logo=mongodb" alt="MongoDB" />
</p>

> **CogniDuo** 是一款采用**左屏阅读/记笔记、右屏 AI 实时互动**的双屏学习与知识管理 Agent。遵循企业级分层架构（`core / schemas / repositories / services / api / ingestion / agent`）与 SDLC 工程规范，兼顾高精准度检索、轻量 GraphRAG 拓扑洞察，以及**低内存 + 不占 C 盘**的本地硬件友好约束。

---

## 🌟 核心工程特性

- 🏗️ **企业级分层架构**：严格拆分 `api → services → repositories → core`，写侧（`ingestion`）与读侧（`agent`）完全解耦，所有接口均有强类型 Pydantic 契约、统一错误响应和 `X-Request-ID` 请求追踪。
- 🧩 **Parent-Child 两级父子检索**：300 字符 Child 向量精准召回 + Markdown H1/H2 Parent 原文还原，支持单笔记与**递归文件夹范围过滤**。
- 🕸️ **统一 LangGraph 双模式编排**：
  - **学习模式**：`router → retrieve → learning_agent ⇄ web_search (Tavily)`，结合本地笔记与联网搜索深度答疑；
  - **整理模式**：`router → organize_graph (NetworkX 核心度/孤岛) → organize_agent (DeepSeek)`，全程在图内流式生成并自动持久化历史。
- 📄 **可扩展文档加载器（Loader 策略模式）**：支持 `.md` 与 `.pdf`（`pymupdf4llm`），预留 PDF 内嵌图片提取与自动清理接口。
- 🔄 **高可靠写侧同步**：真尾沿防抖（Debounce，不丢最后一次保存）、先算向量再原子替换旧数据（防 API 抖动导致笔记消失）、零 Token 文件移动指针修正、双层隐私防护（`.ragignore` + YAML Frontmatter）。
- 🛡️ **低内存 & 零 C 盘膨胀设计**：Docker 容器显式设置 `1GB` 内存上限与 MongoDB `0.5GB` WiredTiger 缓存上限；`tiktoken` 词表缓存、临时目录与滚动日志全部定向至 E 盘项目目录，数据库卷挂载至 V 盘 NTFS VHDX。
- 🧪 **离线自动化测试与代码质检**：基于 `pytest` + `ruff` + `httpx`，零真实 API 消耗即可一键验证核心逻辑与全部 CRUD 接口。

---

## 📂 项目目录结构

```text
ObsidianAgent/
├── pyproject.toml                  # 统一工程配置（ruff / pytest）
├── docker-compose.yml              # Qdrant + MongoDB（带内存上限与健康检查）
├── .env.example                    # 完整环境变量配置模板
├── server.py                       # 薄入口：启动 FastAPI 服务
├── main.py                         # 薄入口：启动 Watchdog 常驻监听服务
├── scan_vault.py                   # 薄入口：手动全量/增量建库脚本
├── src/
│   ├── core/                       # 基础设施层：配置(E盘缓存)、日志、统一异常、DB管家、重试
│   ├── schemas/                    # 数据契约层：请求/响应/错误/健康检查 Pydantic 模型
│   ├── repositories/               # 数据访问层：MongoDB & Qdrant 唯一读写入口（含级联清 checkpoint）
│   ├── services/                   # 业务编排层：Session / Vault / Chat SSE 服务
│   ├── api/                        # Web 接口层：FastAPI 工厂、Depends 注入与 4 个领域路由
│   ├── ingestion/                  # 写侧摄入域：loaders(MD/PDF)、隐私、视觉、切块、抽取、流水线、真防抖监听
│   └── agent/                      # 读侧智能体域：集中式 prompts、state、检索、图谱分析、工具、LangGraph 状态机
├── tests/
│   ├── conftest.py                 # 离线隔离测试夹具
│   ├── unit/                       # core / ingestion / agent 单元测试
│   └── integration/                # FastAPI CRUD、404/422 校验、健康检查集成测试
└── frontend/                       # React 19 + Vite + Tailwind CSS v4 模块化前端
    └── src/
        ├── types/                  # TypeScript 领域契约
        ├── services/api.ts         # REST 与 SSE 流式通信封装
        ├── utils/markdown.tsx      # Markdown 预处理与 Obsidian [[双链]] 徽章
        ├── components/             # Sidebar / MessageBubble / ChatInput / ContextPanel
        └── App.tsx                 # 主页面组装层
```

---

## 🛠️ 快速启动

### 1. 启动数据库容器（数据卷在 V 盘）
```bash
docker-compose up -d
```

### 2. 配置环境与首次扫描
```bash
cp .env.example .env
# 编辑 .env 填写 OBSIDIAN_VAULT_PATH、DASHSCOPE_API_KEY、DEEPSEEK_API_KEY、TAVILY_API_KEY

.\venv\Scripts\activate
python scan_vault.py
```

### 3. 启动三个开发终端
```bash
# 终端 1：后台文件监听守护进程
python main.py

# 终端 2：FastAPI 后端服务（Swagger 文档：http://127.0.0.1:8000/docs）
python server.py

# 终端 3：React 前端工作台（http://localhost:5173）
cd frontend
npm run dev
```

---

## 🧪 工程质量校验（SDLC）

```bash
# 后端代码规范检查
.\venv\Scripts\ruff.exe check server.py main.py scan_vault.py src tests

# 后端全量自动化测试（纯离线，不消耗 API 额度）
.\venv\Scripts\pytest.exe

# RAGAS 检索与生成质量量化评测（半自动抽题 + 输出 logs/ragas_eval_report.md 诊断报告）
python scripts/generate_eval_dataset.py --count 8
python scripts/run_ragas_eval.py --top-k 5

# 前端规范与打包校验
cd frontend
npm run lint
npm run build

# 运维急救：若电脑休眠/断电后 Qdrant 报 500 索引截断错误，一键原地修复（不丢向量、零 API 消耗）
python scripts/repair_qdrant.py
```

---

## 🔌 核心 API 速查

| 方法 | 路径 | 说明 |
| :--- | :--- | :--- |
| `GET` | `/api/health` | 实时探测 MongoDB 与 Qdrant 连通性（200 / 503） |
| `POST` | `/api/sessions` | 新建会话（返回 201） |
| `GET` | `/api/sessions?limit=50&offset=0` | 分页获取历史会话列表 |
| `PATCH` | `/api/sessions/{session_id}` | 重命名会话（不存在返回 404） |
| `DELETE` | `/api/sessions/{session_id}` | 删除会话并**级联清理 LangGraph checkpoint** |
| `GET` | `/api/sessions/{session_id}/history` | 拉取清洗后的会话历史 |
| `GET` | `/api/vault-tree` | 获取已索引文件夹与文件列表 |
| `GET` | `/api/vault/status` | 获取全库同步健康统计与 `error/partial` 异常文件清单 |
| `POST` | `/api/chat` | SSE 流式对话（支持学习/整理双模式与单文件/文件夹过滤） |

---

## 📜 开源协议
本项目采用 MIT License 开源协议。
