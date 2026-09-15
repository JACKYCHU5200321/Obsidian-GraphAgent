import json
import re
import httpx
import streamlit as st

# 页面配置：窄屏优化
st.set_page_config(page_title="Obsidian GraphAgent", page_icon="🧠", layout="wide")

API_BASE = "http://127.0.0.1:8000"

# 注入 Obsidian 风格 CSS
st.markdown("""
<style>
    .obsidian-link {
        background-color: rgba(147, 51, 234, 0.15);
        color: #c084fc;
        padding: 2px 6px;
        border-radius: 4px;
        font-weight: 500;
        border: 1px solid rgba(147, 51, 234, 0.3);
    }
    .stChatMessage { padding: 0.8rem 1rem; }
</style>
""", unsafe_allow_html=True)

def render_obsidian_markdown(text: str) -> str:
    """将 [[笔记名]] 替换为带样式的标签组件"""
    return re.sub(r'\[\[(.*?)\]\]', r'<span class="obsidian-link">📄 \1</span>', text)

@st.cache_data(ttl=5)
def fetch_vault_tree():
    try:
        r = httpx.get(f"{API_BASE}/api/vault-tree", timeout=3.0)
        return r.json() if r.status_code == 200 else {"folders": [], "files": []}
    except Exception:
        return {"folders": [], "files": []}

# 侧边栏：范围选择与模式强制锁
with st.sidebar:
    st.title("⚙️ 上下文控制台")
    vault_data = fetch_vault_tree()

    scope_mode = st.radio("检索范围基准", ["全部知识库", "选定文件夹", "指定单篇笔记"])
    
    target_folder = ""
    selected_files = []

    if scope_mode == "选定文件夹":
        target_folder = st.selectbox("选择目标文件夹", vault_data["folders"])
    elif scope_mode == "指定单篇笔记":
        selected_file = st.selectbox("选择目标文件", vault_data["files"])
        if selected_file:
            selected_files = [selected_file]

    st.divider()
    mode_override = st.selectbox("交互模式偏好", ["🤖 自动路由 (DeepSeek)", "🧠 深度学习模式", "🕸️ 知识整理模式"])

# 主区域：聊天流
st.markdown("### 🧠 Obsidian RAG Copilot")

if "messages" not in st.session_state:
    st.session_state.messages = []

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(render_obsidian_markdown(msg["content"]), unsafe_allow_html=True)

if user_prompt := st.chat_input("向你的第二大脑提问，或要求整理结构..."):
    st.session_state.messages.append({"role": "user", "content": user_prompt})
    with st.chat_message("user"):
        st.markdown(user_prompt)

    # 模式覆盖参数
    intent_hint = ""
    if mode_override == "🧠 深度学习模式":
        intent_hint = "[学习提问] "
    elif mode_override == "🕸️ 知识整理模式":
        intent_hint = "[整理总结与双链推荐] "

    payload = {
        "query": intent_hint + user_prompt,
        "target_folder": target_folder,
        "selected_files": selected_files
    }

    with st.chat_message("assistant"):
        status_container = st.empty()
        response_container = st.empty()
        full_reply = ""

        try:
            with httpx.stream("POST", f"{API_BASE}/api/chat", json=payload, timeout=60.0) as resp:
                for line in resp.iter_lines():
                    if line.startswith("event: meta"):
                        continue
                    elif line.startswith("data: "):
                        data_str = line[6:]
                        try:
                            meta = json.loads(data_str)
                            if "intent" in meta:
                                tag = "🕸️ 整理模式" if meta["intent"] == "organize" else "🧠 学习模式"
                                status_container.caption(f"当前流转路线: `{tag}`")
                                continue
                        except Exception:
                            pass
                        full_reply += data_str
                        response_container.markdown(render_obsidian_markdown(full_reply), unsafe_allow_html=True)
        except Exception as e:
            response_container.error(f"连接后端服务失败: {e}")

        status_container.empty()
        st.session_state.messages.append({"role": "assistant", "content": full_reply})