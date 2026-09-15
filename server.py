import json
from typing import List, Optional
from fastapi import FastAPI
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse
from langchain_core.messages import SystemMessage, HumanMessage
from src.config import settings
from src.db import file_registry
from src.agent.workflow import agent_app, llm
from src.agent.truncator import truncate_to_max_tokens
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Obsidian RAG Agent", version="2.0.0")

# 允许前端 Vite 跨域调用
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    query: str
    selected_files: Optional[List[str]] = []
    target_folder: Optional[str] = None

TUTOR_SYSTEM_PROMPT = """你是一位资深的 AI 与软件工程导师。
基于提供的 [本地笔记] 和 [网络搜索]，解答学生的疑问。
规则：
1. 如果本地笔记有提及，优先以本地笔记为基准解答；
2. 如果本地笔记有误或已过时，请温和指出并基于网络搜索补充最新知识；
3. 输出请保持排版清晰，使用 Markdown 格式，适当高亮核心概念。"""

ORGANIZER_SYSTEM_PROMPT = """你是一位精通第二大脑架构的 Obsidian 知识管理大师。
我为你提供了一个目录下所有笔记的『拓扑结构切片』，其中明确标注了各个概念所属的【来源文件】。

请完成以下三项任务：
### 1. 🧭 全局知识脉络 (300字内)
梳理当前目录下各篇笔记共同构成的核心技术体系与脉络。

### 2. 🧩 逻辑断层与盲区 (查漏补缺)
根据笔记内容与孤岛节点，指出当前知识库还缺少哪些前置概念、桥梁技术或实践场景。

### 3. 🔗 跨笔记双向链接建议 (必须基于真实存在的笔记文件名)
请基于【来源文件】信息，指出哪些笔记与哪些笔记应当连通，给出至少 3 条落地建议。
格式必须严格遵守：
- **建议在** `[[来源笔记A文件名]]` **中添加指向** `[[目标笔记B文件名]]` **的链接**
  - **关联逻辑**: 解释为什么这两篇笔记需要关联。
  - **建议落地语句**: 给出一句可以直接复制进该笔记正文的 Markdown 语句（可配合锚点或短语概念）。"""

@app.get("/api/vault-tree")
async def get_vault_tree():
    """供前端下拉框拉取所有已同步的文件与目录"""
    cursor = file_registry.find({"sync_status": "synced"})
    docs = await cursor.to_list(length=2000)

    folders = set()
    files = []

    for doc in docs:
        files.append(doc["_id"])
        folder = doc.get("folder_path", "").strip()
        if folder and folder != ".":
            folders.add(folder)

    return {
        "folders": sorted(list(folders)),
        "files": sorted(files)
    }

@app.post("/api/chat")
async def chat_stream(request: ChatRequest):
    async def event_generator():
        inputs = {
            "query": request.query,
            "selected_files": request.selected_files or [],
            "target_folder": request.target_folder or "",
            "intent": "",
            "retrieved_context": "",
            "graph_analysis": "",
            "needs_web_search": False,
            "web_search_results": "",
            "final_answer": ""
        }
        state = await agent_app.ainvoke(inputs)

        # 硬件级 Token 安全截断保护
        safe_graph = truncate_to_max_tokens(state.get("graph_analysis") or "", max_tokens=15000)
        safe_context = truncate_to_max_tokens(state.get("retrieved_context") or "", max_tokens=20000)
        safe_web = truncate_to_max_tokens(state.get("web_search_results") or "", max_tokens=4000)

        intent = state.get("intent")
        yield {
            "event": "meta",
            "data": json.dumps({"intent": intent, "target_folder": request.target_folder})
        }

        if intent == "organize":
            # 整理模式：组装图谱上下文
            user_content = (
                f"【整理目标】: 文件夹 [{request.target_folder or '选定文件'}]\n"
                f"【用户诉求】: {request.query}\n\n"
                f"{safe_graph}"
            )
            messages = [
                SystemMessage(content=ORGANIZER_SYSTEM_PROMPT),
                HumanMessage(content=user_content)
            ]
        else:
            # 学习模式：组装检索与搜索上下文
            user_content = (
                f"【学生提问】: {request.query}\n\n"
                f"【本地笔记上下文】:\n{safe_context or '无匹配本地笔记'}\n\n"
                f"【网络参考资料】:\n{safe_web or '未触发网络搜索'}"
            )
            messages = [
                SystemMessage(content=TUTOR_SYSTEM_PROMPT),
                HumanMessage(content=user_content)
            ]

        # 流式返回：以 json.dumps 打包保护换行符 \n 与空格，防止前端 SSE 丢失格式
        async for chunk in llm.astream(messages):
            if chunk.content:
                yield {
                    "event": "message",
                    "data": json.dumps({"text": chunk.content})
                }

    return EventSourceResponse(event_generator())

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)