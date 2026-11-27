# 🧠 Obsidian-GraphAgent: Dual-Brain Local RAG Copilot

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%20%7C%203.11-blue?style=flat-square&logo=python" alt="Python Version" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=flat-square&logo=fastapi" alt="FastAPI" />
  <img src="https://img.shields.io/badge/React-18-61DAFB?style=flat-square&logo=react" alt="React" />
  <img src="https://img.shields.io/badge/TailwindCSS-v4-38B2AC?style=flat-square&logo=tailwind-css" alt="Tailwind CSS" />
  <img src="https://img.shields.io/badge/Qdrant-Vector%20DB-DC2626?style=flat-square" alt="Qdrant" />
  <img src="https://img.shields.io/badge/MongoDB-Document%20DB-47A248?style=flat-square&logo=mongodb" alt="MongoDB" />
  <img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License" />
</p>

> **Obsidian-GraphAgent** 是一款专为 Obsidian 重度用户打造的企业级本地外脑 Copilot。采用**左屏记录笔记、右屏智能体实时互动**的双屏交互模式。通过自研轻量化 GraphRAG、父子分块检索以及系统级内存控制，在提供极高语义检索精准度与全局知识网络洞察的同时，保持本地硬件资源的极低消耗。

---

## 🌟 核心工程特性

- 🛡️ **VHDX 磁盘解耦架构 (防 exFAT 损坏)**：针对外部扩展数据盘为 exFAT 格式导致数据库锁死的问题，自研 50GB 动态 NTFS VHDX 挂载方案，确保 Docker 容器数据安全。
- 🧩 **Parent-Child 两级父子检索**：小片段向量匹配（300 字符 Child 块）确保高余弦相似度命中，大片段上下文还原（Markdown Header 划分 Parent 块）保证模型获取完整逻辑。
- 🕸️ **轻量级持久化 GraphRAG**：告别 Neo4j 等沉重的图数据库。入库时单次提取知识三元组沉淀至 MongoDB；整理时利用本地 CPU (`networkx`) 毫秒级计算图谱拓扑与孤岛节点，由 DeepSeek 精准输出 `[[双向链接]]` 建议。
- 🔄 **零 Token 文件移动自适应**：在 Obsidian 内部自由拖拽文件夹或重命名笔记，Watchdog 会触发底层数据库指针原子级修正，无需耗费任何模型 API 算力重新向量化。
- 🏷️ **双层隐私防护盾**：物理层 `.ragignore` 零开销忽略系统目录；文档属性层解析 YAML Frontmatter，命中 `private: true` 立即级联抹除向量数据。
- ⚡ **硬件级防 OOM 与并发限流**：引入协程信号量 (`Semaphore=10`) 与 `tiktoken` 上下文硬性截断，确保主机后台运行 IDE、游戏时显卡与内存平稳无抖动。
- 🎨 **极客暗色交互工作台**：采用 React 18 + Vite + Tailwind CSS v4 打造，支持全键盘交互、上下文范围热切换、SSE 流式打字机以及 Obsidian 原生紫色双链徽章高亮。

---

## 🏗️ 整体系统架构

```text
[ Obsidian Vault (OneDrive / Local) ]
                  │
                  ▼ (Watchdog 异步防抖监听)
      [ 双层隐私隔离过滤器 (.ragignore + Frontmatter) ]
                  │
                  ├──► 物理拦截 / 隐私标记 ──► 级联清除数据并注销
                  │
                  ▼ (放行正常技术文档)
      [ 异步摄入流水线 (Semaphore 控频) ]
                  │
                  ├─► 正则匹配图片 ──► Qwen-VL-Max (内存多模态水合)
                  ├─► 结构化切分 ────► Qwen-Plus (实体三元组抽取 -> Mongo knowledge_edges)
                  └─► 父子两级切块 ──► Parent 存入 Mongo / Child 经 text-embedding-v3 存入 Qdrant
                                                         ▲
                                                         │
[ 右屏 Web 工作台 (React 18 + Tailwind v4) ]              │
                  │                                      │
                  ▼ (POST SSE 流式请求)                  │
[ FastAPI 智能体核心网关 ]                                │
                  │                                      │
                  ▼                                      │
      [ LangGraph 状态机编排中枢 ]                       │
                  ├─► 学习模式 (Learning) ──► [ Qwen 3.8-Max 推理引擎 ] ──► 精准答疑
                  │       └─ 上下文不足时 ──► 触发 DuckDuckGo 外部检索
                  │
                  └─► 整理模式 (Organize) ──► [ DeepSeek-Chat 推理引擎 ]
                          └─ 本地 NetworkX 拓扑分析 (核心度/孤岛)
                                  │
                                  ▼ (流式输出)
      [ 全局脉络总结 + 逻辑盲区排查 + [[双向链接落地建议]] ]
```

## 🛠️快速上手
1. 前置依赖
- Windows 10/11
- 已安装并启动 Docker Desktop
- Python 3.10 或 3.11
- Node.js 18+ 与 npm

2. 初始化虚拟磁盘 (PowerShell 管理员模式)
若你的代码或存储盘位于 exFAT 分区，请先在目标路径建立 NTFS 虚拟磁盘：
```bash
New-VHD -Path "E:\workspace\obsidian_rag_data.vhdx" -Dynamic -SizeBytes 50GB
Mount-VHD -Path "E:\workspace\obsidian_rag_data.vhdx"

$diskNumber = (Get-VHD -Path "E:\workspace\obsidian_rag_data.vhdx").DiskNumber
Initialize-Disk -Number $diskNumber -PartitionStyle GPT
New-Partition -DiskNumber $diskNumber -DriveLetter V -UseMaximumSize
Format-Volume -DriveLetter V -FileSystem NTFS -NewFileSystemLabel "RAG_DB"

New-Item -ItemType Directory -Force -Path "V:\qdrant_data"
New-Item -ItemType Directory -Force -Path "V:\mongo_data"
```
3. 克隆仓库与环境变量配置
```bash
git clone [https://github.com/your-username/Obsidian-GraphAgent.git](https://github.com/your-username/Obsidian-GraphAgent.git)
cd Obsidian-GraphAgent

# 复制环境变量模板
cp .env.example .env
```
根据实际情况填写 .env 中的核心密钥：
- OBSIDIAN_VAULT_PATH: 你的 Obsidian 仓库绝对物理路径。
- DASHSCOPE_API_KEY: 阿里云 DashScope API 密钥。
- DEEPSEEK_API_KEY: DeepSeek 开放平台 API 密钥。

4. 启动数据库与后端依赖
```bash
# 1. 后台启动 Qdrant 与 MongoDB 容器
docker-compose up -d

# 2. 安装 Python 核心依赖
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt

# 3. 执行首次全量索引扫描
python scan_vault.py
```

5. 启动开发环境
推荐开启三个终端进行协同运行：
- 终端 1（文件监听守护进程）：
```bash
python main.py
```
- 终端 2（FastAPI 路由引擎）：
```bash
python server.py
```
- 终端 3（React Web UI）：
```bash
cd frontend
npm install
npm run dev
```
浏览器访问 http://localhost:5173，将窗口平铺至屏幕右半屏，开启双屏交互。

## ⚙️ 环境变量速查表

| 配置项 | 示例值 | 说明 |
| --- | --- | --- |
| OBSIDIAN_VAULT_PATH | D:/OneDrive/MyVault | 本地 Obsidian 仓库物理路径 |
| MONGODB_URI | mongodb://localhost:27017/ | MongoDB 异步连接串 |
| QDRANT_URL | http://localhost:6333 | Qdrant REST/gRPC 服务地址 |
| DASHSCOPE_API_KEY | sk-ws-xxxxxxxx | 阿里 DashScope 密钥（多模态/向量化/学习模式） |
| DASHSCOPE_BASE_HTTP_API_URL | https://dashscope-intl.aliyuncs.com/api/v1 | 国际站/国内站 API 端点 |
| EMBEDDING_MODEL | text-embedding-v3 | 向量化模型 |
| VISION_MODEL | qwen-vl-max | 图片解析模型 |
| LEARNING_MODEL | qwen4-max | 学习模式推理模型（Qwen） |
| EXTRACTION_MODEL | qwen3.8-flash | 三元组抽取模型（Qwen） |
| QWEN_BASE_URL | https://dashscope-intl.aliyuncs.com/compatible-mode/v1 | Qwen OpenAI 兼容接口基地址 |
| DEEPSEEK_API_KEY | sk-xxxxxxxx | DeepSeek 推理密钥 |
| DEEPSEEK_BASE_URL | https://api.deepseek.com | OpenAI 兼容接口基地址 |
| DEEPSEEK_MODEL | deepseek-chat | 整理模式推理模型（DeepSeek） |

## 📂 项目结构规范
```Plaintext
Obsidian-GraphAgent/
├── docker-compose.yml       # Qdrant 与 MongoDB 容器编排
├── requirements.txt         # 后端 Python 依赖清单
├── scan_vault.py            # 全量建库与增量对齐脚本
├── main.py                  # Watchdog 常驻监听服务入口
├── server.py                # FastAPI 后端服务与 SSE 接口
├── .env.example             # 开源环境变量配置模板
├── .gitignore               # 隐私与运行时文件拦截清单
├── .ragignore               # 知识库层物理路径忽略黑名单
├── src/
│   ├── config.py            # Pydantic 集中式环境配置
│   ├── db.py                # MongoDB 与 Qdrant 异步连接池与索引声明
│   ├── privacy.py           # 双层隐私过滤器核心逻辑
│   ├── vision.py            # Qwen-VL 图片异步解析模块
│   ├── extractor.py         # Qwen 实体三元组抽取器
│   ├── chunker.py           # Parent-Child 结构化分块算法
│   ├── pipeline.py          # 异步批处理流式入库与原子移动管道
│   ├── watcher.py           # 防抖文件监听处理器
│   ├── graph.py             # NetworkX 内存拓扑计算与孤岛分析
│   ├── tools/
│   │   └── search.py        # DuckDuckGo 免费联网搜索工具包装
│   └── agent/
│       ├── truncator.py     # Token 硬件截断与熔断保护
│       └── workflow.py      # LangGraph 状态机中枢与节点流转
└── frontend/                # React + Vite + Tailwind CSS v4 现代前端
    ├── package.json
    ├── vite.config.ts
    └── src/
        ├── App.tsx          # 核心双屏交互工作台 UI
        └── index.css        # Tailwind v4 主题定义与自定义滚动条
```

## 📜 开源协议
本项目采用 MIT License 开源协议。