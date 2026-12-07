"""
双层隐私防护模块（src.ingestion.privacy）。

防止敏感笔记进入知识库：
- 第一层（物理路径拦截）：用 .ragignore（gitwildmatch 语法）+ 内置系统目录黑名单拦截；
- 第二层（文档属性拦截）：解析 Markdown 顶部 YAML Frontmatter，命中 private / rag:ignore / 隐私 tags 即拦截。
"""
import logging
import re
from pathlib import Path

import pathspec
import yaml

logger = logging.getLogger(__name__)

# 默认内置黑名单（即使没有 .ragignore 文件也生效，保护 Obsidian 内部目录）
DEFAULT_IGNORE_PATTERNS = [
    ".obsidian/**",
    ".trash/**",
    ".git/**",
    "*.tmp",
]


class PrivacyFilter:
    """隐私过滤器：加载 .ragignore 规则，并提供路径与 Frontmatter 两层拦截方法。"""

    def __init__(self, ignore_file_path: str | Path = ".ragignore") -> None:
        self.spec = self._load_ragignore(Path(ignore_file_path))

    def _load_ragignore(self, file_path: Path) -> pathspec.PathSpec:
        """加载内置黑名单 + 用户 .ragignore 规则（gitwildmatch 语法）。"""
        patterns = list(DEFAULT_IGNORE_PATTERNS)
        if file_path.exists():
            try:
                with open(file_path, encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
                    patterns.extend(lines)
            except Exception as exc:
                logger.warning("Failed to read %s, falling back to defaults: %s", file_path, exc)
        return pathspec.PathSpec.from_lines("gitwildmatch", patterns)

    def is_path_ignored(self, rel_path: str) -> bool:
        """第一层拦截：检查相对路径是否命中 .ragignore 规则。"""
        normalized = rel_path.replace("\\", "/")
        return self.spec.match_file(normalized)

    @staticmethod
    def is_frontmatter_ignored(content: str) -> bool:
        """第二层拦截：解析 YAML Frontmatter 属性，命中隐私标记则拦截。"""
        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if not fm_match:
            return False

        yaml_text = fm_match.group(1)
        try:
            data = yaml.safe_load(yaml_text)
            if not isinstance(data, dict):
                return False

            # 规则 1：private: true
            if data.get("private") is True or str(data.get("private")).lower() == "true":
                return True

            # 规则 2：rag: ignore / false / off
            rag_val = str(data.get("rag", "")).strip().lower()
            if rag_val in ("ignore", "false", "off"):
                return True

            # 规则 3：tags 里包含 private / no-rag / secret
            tags = data.get("tags", [])
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",")]
            if isinstance(tags, list):
                normalized_tags = [str(t).lower().lstrip("#") for t in tags]
                if any(t in ("private", "no-rag", "secret") for t in normalized_tags):
                    return True
        except Exception:
            # YAML 解析异常时做保底关键字检查，宁可误拦不漏泄
            lowered = yaml_text.lower()
            if "private: true" in lowered or "rag: ignore" in lowered:
                return True

        return False


# 模块级默认实例（单元测试可直接实例化自定义 PrivacyFilter）
privacy_filter = PrivacyFilter()
