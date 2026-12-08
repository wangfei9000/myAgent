"""运行时常量和项目根目录。"""

from __future__ import annotations

import json
from pathlib import Path

READ_ONLY_TOOLS = frozenset({"read_file", "list_files", "grep_search"})
SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".idea",
    "my_knowledge_db",
}
SKIP_SUFFIXES = {".bin", ".sqlite3", ".pickle", ".pyc", ".png", ".jpg", ".jpeg", ".whl", ".zip"}
MAX_TOOL_CHARS = 6000
PERMISSION_MODES = ("plan", "default", "accept-edits")


def script_dir() -> Path:
    """项目根目录。技能、MCP 配置和入口脚本都在这里。"""
    return Path(__file__).resolve().parent.parent


def load_providers() -> list[dict]:
    """读取项目根目录的 providers.json。"""
    path = script_dir() / "providers.json"
    return json.loads(path.read_text(encoding="utf-8"))


def provider_by_id(provider_id: str | None) -> dict:
    """按 providers.json 的 id 取服务。未指定时用第一项。"""
    providers = load_providers()
    if provider_id is None or not str(provider_id).strip():
        return providers[0]
    wanted = str(provider_id).strip().lower()
    for item in providers:
        if str(item["id"]).lower() == wanted:
            return item
    known = ", ".join(str(item["id"]) for item in providers)
    raise ValueError(f"未知模型服务 {provider_id}。可选：{known}")
