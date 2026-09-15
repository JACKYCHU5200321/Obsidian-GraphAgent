import re
import yaml
import logging
from pathlib import Path
import pathspec

logger = logging.getLogger(__name__)

# 默认内置黑名单（即使没有 .ragignore 也生效）
DEFAULT_IGNORE_PATTERNS = [
    ".obsidian/**",
    ".trash/**",
    ".git/**",
    "*.tmp"
]

class PrivacyFilter:
    def __init__(self, ignore_file_path: str = ".ragignore"):
        self.spec = self._load_ragignore(ignore_file_path)

    def _load_ragignore(self, file_path: str) -> pathspec.PathSpec:
        patterns = list(DEFAULT_IGNORE_PATTERNS)
        p = Path(file_path)
        if p.exists():
            try:
                with open(p, "r", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
                    patterns.extend(lines)
            except Exception as e:
                logger.warning(f"Failed to read .ragignore, falling back to defaults: {e}")
        return pathspec.PathSpec.from_lines("gitwildmatch", patterns)

    def is_path_ignored(self, rel_path: str) -> bool:
        """第一层拦截：检查相对路径是否命中 .ragignore 规则"""
        normalized = rel_path.replace("\\", "/")
        return self.spec.match_file(normalized)

    @staticmethod
    def is_frontmatter_ignored(content: str) -> bool:
        """第二层拦截：解析 YAML Frontmatter 属性"""
        # 仅匹配 Markdown 顶部的 YAML Frontmatter 区域 (--- ... ---)
        fm_match = re.match(r"^---\s*\n(.*?)\n---\s*\n", content, re.DOTALL)
        if not fm_match:
            return False

        yaml_text = fm_match.group(1)
        try:
            data = yaml.safe_load(yaml_text)
            if not isinstance(data, dict):
                return False

            # 规则 1：明确的 private 标识
            if data.get("private") is True or str(data.get("private")).lower() == "true":
                return True

            # 规则 2：rag 控制标识
            rag_val = str(data.get("rag", "")).strip().lower()
            if rag_val in ("ignore", "false", "off"):
                return True

            # 规则 3：tags 中包含 private 或 no-rag
            tags = data.get("tags", [])
            if isinstance(tags, str):
                tags = [t.strip() for t in tags.split(",")]
            if isinstance(tags, list):
                normalized_tags = [str(t).lower().lstrip("#") for t in tags]
                if any(t in ("private", "no-rag", "secret") for t in normalized_tags):
                    return True

        except Exception:
            # 若 YAML 格式解析报错，为避免漏泄，包含明确 private 关键字时保底拦截
            if "private: true" in yaml_text.lower() or "rag: ignore" in yaml_text.lower():
                return True

        return False

privacy_filter = PrivacyFilter()