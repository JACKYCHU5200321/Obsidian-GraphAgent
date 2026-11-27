"""
双层隐私防护：防止敏感笔记进入知识库。

第一层（物理路径拦截）：用 .ragignore（gitwildmatch 语法）拦截目录/文件名；
第二层（文档属性拦截）：解析 YAML Frontmatter，命中 private / rag:ignore / 特定 tags 即拦截。

两层命中时，入库流水线会级联删除该文件的向量、父块、三元组（见 pipeline.py）。
"""
import re
import yaml
import logging
from pathlib import Path
import pathspec

logger = logging.getLogger(__name__)

# 默认内置黑名单（即使没有 .ragignore 文件也生效，保护 Obsidian 系统目录）
DEFAULT_IGNORE_PATTERNS = [
    ".obsidian/**",   # Obsidian 配置目录
    ".trash/**",      # Obsidian 回收站
    ".git/**",        # 版本库
    "*.tmp"           # 临时文件
]

class PrivacyFilter:
    """隐私过滤器：加载 .ragignore 规则，并提供两层拦截方法。"""

    def __init__(self, ignore_file_path: str = ".ragignore"):
        self.spec = self._load_ragignore(ignore_file_path)

    def _load_ragignore(self, file_path: str) -> pathspec.PathSpec:
        """加载 .ragignore 规则（内置黑名单 + 用户自定义），用 gitwildmatch 语法匹配。"""
        patterns = list(DEFAULT_IGNORE_PATTERNS)
        p = Path(file_path)
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    # 过滤空行和注释行，只保留有效规则
                    lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
                    patterns.extend(lines)
            except Exception as e:
                logger.warning(f"Failed to read .ragignore, falling back to defaults: {e}")
        return pathspec.PathSpec.from_lines("gitwildmatch", patterns)

    def is_path_ignored(self, rel_path: str) -> bool:
        """第一层拦截：检查相对路径是否命中 .ragignore 规则。"""
        normalized = rel_path.replace("\\", "/")  # Windows 反斜杠统一成斜杠，保证匹配一致
        return self.spec.match_file(normalized)

    @staticmethod
    def is_frontmatter_ignored(content: str) -> bool:
        """第二层拦截：解析 YAML Frontmatter 属性，命中隐私标记则拦截。"""
        # 只匹配 Markdown 顶部的 YAML Frontmatter 区域 (--- ... ---)
        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if not fm_match:
            return False

        yaml_text = fm_match.group(1)
        try:
            data = yaml.safe_load(yaml_text)
            if not isinstance(data, dict):
                return False

            # 规则 1：明确的 private: true 标识
            if data.get("private") is True or str(data.get("private")).lower() == "true":
                return True

            # 规则 2：rag 控制标识（rag: ignore / false / off）
            rag_val = str(data.get("rag", "")).strip().lower()
            if rag_val in ("ignore", "false", "off"):
                return True

            # 规则 3：tags 里包含 private / no-rag / secret
            tags = data.get("tags", [])
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",")]  # tags 可能是逗号分隔字符串，先拆开
            if isinstance(tags, list):
                normalized_tags = [str(t).lower().lstrip("#") for t in tags]
                if any(t in ("private", "no-rag", "secret") for t in normalized_tags):
                    return True

        except Exception:
            # YAML 解析失败时，为避免漏泄，原文出现明确的 private/rag:ignore 关键字就保底拦截
            if "private: true" in yaml_text.lower() or "rag: ignore" in yaml_text.lower():
                return True

        return False

# 模块级单例，供 pipeline / watcher 直接复用
privacy_filter = PrivacyFilter()
