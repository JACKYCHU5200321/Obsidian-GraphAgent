"""
写侧数据摄入域（src.ingestion）。

【这一层是干嘛的？】
负责把你 Obsidian 仓库里的各种文档（Markdown、PDF，以及未来的 PDF 内嵌图片等）
加工成可供 Agent 检索的结构化知识，写入 MongoDB 与 Qdrant。

内部模块分工：
- loaders/   : 文档加载器（策略模式：按后缀分发给 MarkdownLoader / PdfLoader）
- privacy.py : 双层隐私防护（.ragignore + YAML Frontmatter）
- vision.py  : 多模态图片解析（Qwen-VL-Max）
- chunker.py : Parent-Child 父子两级切块
- extractor.py : 知识三元组结构化抽取（GraphRAG 边）
- pipeline.py  : 原子化入库流水线（先算向量再替换旧数据，防笔记消失）
- watcher.py   : 真正的尾沿防抖监听器（连续保存不丢最后一次修改）
"""
