"""Agent 循环：组工具、做权限检查、请求模型、写会话。"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import browser, java_code, skill_exec, subagent, workspace
from .context import TOOL_NUDGE, mcp_server_from_tool_name, message_groups
from .config import (
    MAX_TOOL_CHARS,
    PERMISSION_MODES,
    READ_ONLY_TOOLS,
    provider_by_id,
    script_dir,
)
from .mcp import McpManager, PLAYWRIGHT_RESULT_CHARS
from .model import OpenAIClient
from .skills import discover_skills, format_skill_hits, retrieve_skills
from .util import asks_for_another_tool, clip, load_dotenv

@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], str]


class Agent:
    def __init__(
        self,
        root: Path,
        client: Any,
        permission_mode: str = "default",
        max_rounds: int = 12,
        enable_mcp: bool = True,
        save_session: bool = True,
        quiet: bool = False,
        depth: int = 0,
        system_prompt: str | None = None,
        allowed_tools: set[str] | None = None,
        user_skill_dir: Path | None = None,
    ):
        if permission_mode not in PERMISSION_MODES:
            raise ValueError(f"未知权限模式：{permission_mode}")
        self.root = root.resolve()
        self.client = client
        self.permission_mode = permission_mode
        self.max_rounds = max_rounds
        self.enable_mcp = enable_mcp
        self.save_session = save_session
        self.quiet = quiet
        self.depth = depth
        self.system_override = system_prompt
        self.allowed_tools = allowed_tools
        self.user_skill_dir = user_skill_dir
        self.history: list[dict[str, Any]] = []
        self.logs: list[str] = []
        self.read_state: dict[str, int] = {}
        self._last_call_signature = ""
        self._consecutive_repeats = 0
        self._last_page_url = ""
        self._screenshot_seq = 0
        # 本轮要连接并交给模型的 MCP。空集合表示不加载。
        self.mcp_servers: set[str] = set()
        self._protected_mcp_servers: set[str] = set()
        self.screenshot_dir = "screenshots/model"
        self.mcp = McpManager(self.root)
        self.skills = discover_skills(self.root, self.user_skill_dir)
        self.selected_skills: set[str] = set()
        # all：命令行列出全部技能。selected：网页只提交勾选的技能；没勾选时不列清单，检索到再提交。
        self.skill_exposure = "all"
        self.tool_map = {tool.name: tool for tool in self._build_tools()}

    def close(self) -> None:
        self.mcp.close()

    def reset_conversation(self) -> None:
        self.history.clear()
        self.read_state.clear()
        self.selected_skills = set()
        self._last_page_url = ""
        # MCP 选择、连接、截图序号和运行日志属于本次运行，不属于上一段对话。

    def emit(self, text: str) -> None:
        self.logs.append(text)
        if not self.quiet:
            print("  " * self.depth + text, flush=True)

    def refresh_skills(self) -> None:
        self.skills = discover_skills(self.root, self.user_skill_dir)

    def resolve_inside(self, raw: str) -> Path:
        return workspace.resolve_inside(self, raw)

    def authorize(self, name: str, args: dict[str, Any]) -> str | None:
        if self.permission_mode == "plan" and name not in READ_ONLY_TOOLS | {"skill", "agent"}:
            return "权限拒绝：当前是 plan 模式，只能读文件、查看技能或派发只读子 Agent"
        if name == "run_shell" and self.permission_mode != "accept-edits":
            return "权限拒绝：当前权限不能执行 Shell。需要时用 --accept-edits 启动"
        if name.startswith("mcp__") and self.permission_mode == "plan":
            return "权限拒绝：plan 模式不能调用 MCP 工具"
        if name == "agent" and self.depth >= 1:
            return "权限拒绝：子 Agent 不能再创建子 Agent"
        if name == "run_shell":
            return workspace.authorize_shell(str(args.get("command", "")))
        return None

    def ensure_mcp(self) -> None:
        if not self.enable_mcp:
            return
        for note in self.mcp.connect_named(self.mcp_servers):
            self.emit(note)

    def use_mcp(self, names: set[str]) -> str | None:
        """按名单加载 MCP。不在 .mcp.json 里的名称会拒绝，不会顺带启动其它服务。"""
        if names and not self.enable_mcp:
            return "当前进程没有启用 MCP"
        configured = self.mcp.configured_names()
        unknown = [name for name in names if name not in configured]
        if unknown:
            known = "、".join(configured) or "无"
            return f"未知 MCP：{'、'.join(unknown)}。可选：{known}"
        self.mcp_servers = set(names)
        self._protected_mcp_servers = set(names)
        self._publish_mcp_scope()
        return None

    def _publish_mcp_scope(self) -> None:
        client = self.client
        if client is None or not hasattr(client, "required_mcp_servers"):
            return
        protected = self._protected_mcp_servers
        client.required_mcp_servers = set(protected) if protected else None

    def visible_tools(self) -> list[Tool]:
        self.ensure_mcp()
        names = list(self.tool_map)
        if self.allowed_tools is not None:
            names = [name for name in names if name in self.allowed_tools]
        else:
            if self.depth > 0:
                names = [name for name in names if name != "agent"]
            if self.permission_mode == "plan":
                names = [name for name in names if name in READ_ONLY_TOOLS or name == "skill"]
            elif self.permission_mode != "accept-edits":
                names = [name for name in names if name != "run_shell"]
        tools = [self.tool_map[name] for name in names]
        if self.allowed_tools is None and self.permission_mode != "plan":
            for spec in self.mcp.definitions:
                server = str(spec.get("server") or "") or mcp_server_from_tool_name(str(spec.get("name") or ""))
                if server not in self.mcp_servers:
                    continue
                tools.append(
                    Tool(spec["name"], spec["description"], spec["parameters"], self._mcp_handler)
                )
        return tools

    def tool_schemas(self) -> list[dict[str, Any]]:
        schemas = []
        for tool in self.visible_tools():
            parameters = tool.parameters
            if tool.name == "agent":
                parameters = json.loads(json.dumps(parameters))
                parameters["properties"]["agent_type"]["enum"] = subagent.agent_types(self)
            schemas.append(
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": parameters,
                    },
                }
            )
        return schemas

    def _mcp_handler(self, args: dict[str, Any]) -> str:
        raise RuntimeError("MCP 工具必须走路由表")

    def _emit_generated_files(self, before: dict[str, int]) -> None:
        after = workspace.file_stamps(self.root)
        for raw, mtime in sorted(after.items()):
            if before.get(raw) == mtime:
                continue
            path = Path(raw)
            self.emit(f"生成文件 {path.name} {path}")

    def dispatch(self, name: str, args: dict[str, Any]) -> str:
        try:
            if name not in self.tool_map and name not in self.mcp.routes:
                return f"未知工具：{name}"
            denied = self.authorize(name, args)
            if denied:
                return denied
            if name in self.mcp.routes:
                result = self.mcp.call(name, args)
                result = browser.capture_new_page(self, name, result)
                server, _tool = self.mcp.routes[name]
                limit = PLAYWRIGHT_RESULT_CHARS if server == "playwright" else MAX_TOOL_CHARS
                return clip(result, limit)
            return clip(self.tool_map[name].handler(args))
        except PermissionError as exc:
            return f"权限拒绝：{exc}"
        except subprocess.TimeoutExpired:
            return "工具执行失败：命令超时"
        except (ValueError, FileNotFoundError, NotADirectoryError, OSError) as exc:
            return f"工具参数错误：{exc}"
        except Exception as exc:
            return f"工具执行失败：{type(exc).__name__}: {exc}"

    def _skills_for_prompt(self) -> list:
        """命令行列出全部技能。网页只列出勾选的技能；没勾选时不列清单。"""
        if self.skill_exposure == "selected":
            if not self.selected_skills:
                return []
            return [skill for skill in self.skills if skill.name in self.selected_skills]
        return list(self.skills)

    def system_prompt_text(self) -> str:
        if self.system_override:
            return self.system_override
        visible = self._skills_for_prompt()
        if visible:
            skill_lines = "\n".join(
                f"- {skill.name}: {skill.description or '无描述'}" for skill in visible
            )
        elif self.skill_exposure == "selected":
            skill_lines = "（本次未选择。需要时再提交对应技能，不要假定未给出的技能。）"
        else:
            skill_lines = "（暂无。把 SKILL.md 放到 skills/<名称>/ 即可）"
        return f"""你是工作区里的通用 Agent。你只负责推理和提出工具调用；读写文件、执行命令、加载技能、调用 MCP 和派子 Agent 都由运行时完成，并先做权限检查。

工作区：{self.root}
权限模式：{self.permission_mode}
- plan：只能读文件、检索和查看技能
- default：可以修改工作区内文件，不能执行 Shell
- accept-edits：可以修改工作区内文件，并执行 Shell（可用管道/重定向/heredoc，仍禁止 sudo、rm 等危险程序）

规则：
- 涉及当前工作区的事实时先读文件或搜索，不要凭空编造。
- 修改已有文件前必须先 read_file；edit_file 的原文必须能唯一匹配。
- 路径必须留在工作区内。密钥文件不可读、不可写。
- 需要可复用方法时调用 skill。inline 返回 SKILL.md 正文；fork 开一个只读子任务按技能执行。只使用本次给出的技能，不要调用没有给出的技能。
- 大范围找代码时调用 agent，类型用 explore，避免把无关文件堆进当前对话。
- 拿到足够结果后直接回答，不要重复同一个工具调用。
- 用简体中文回答。

可用技能：
{skill_lines}

子 Agent：explore（只读搜索）、plan（只读计划）、general（继承当前权限，不能再派生子 Agent）。
MCP 工具会以 mcp__服务器__工具名 出现在工具列表里。"""

    def chat(self, user_text: str, *, augment_skills: bool = True, skill: str | list[str] | None = None) -> str:
        self._last_call_signature = ""
        self._consecutive_repeats = 0
        content = user_text
        if isinstance(skill, str):
            skill_names = [part.strip() for part in skill.split(",") if part.strip()]
        elif isinstance(skill, list):
            skill_names = [str(part).strip() for part in skill if str(part).strip()]
        else:
            skill_names = []
        if self.depth == 0:
            self.selected_skills = set(skill_names)
        # java_code 由运行时编排：列文件 → 逐文件独立调用模型 → 整份报告综合分析。
        if "java_code" in skill_names:
            if len(skill_names) > 1:
                raise ValueError("java_code 需要单独执行，不能与其它 --skill 组合")
            try:
                final = java_code.run_pipeline(self, user_text)
            except Exception as exc:
                self._write_java_code_report(user_text, "流水线失败", exc)
                raise
            if self.save_session and self.depth == 0:
                self._write_session()
            return final
        if skill_names:
            self.refresh_skills()
            loaded_parts = []
            for name in skill_names:
                loaded = skill_exec.execute_skill(self, {"name": name, "mode": "inline"})
                if loaded.startswith("没有名为"):
                    raise ValueError(loaded)
                loaded_parts.append(loaded)
            content = user_text + "\n\n" + "\n\n".join(loaded_parts)
        elif augment_skills:
            # 没有指定技能时，只附上检索到的少量候选，不把全部技能塞进这次请求。
            self.refresh_skills()
            hint = format_skill_hits(retrieve_skills(self.skills, user_text))
            if hint:
                content = user_text + "\n\n" + hint
        self.history.append({"role": "user", "content": content})
        final = ""
        tool_nudges = 0
        for round_index in range(1, self.max_rounds + 1):
            self.emit(f"[第 {round_index} 轮] 正在请求模型...")
            try:
                turn = self.client.complete(self._request_messages(), self.tool_schemas())
                omitted = list(getattr(self.client, "omitted_mcp_servers", None) or [])
                if omitted:
                    note = "上下文放不下这些 MCP 服务，本轮未附带：" + "、".join(omitted)
                    if note not in self.logs:
                        self.emit(note)
            except Exception as exc:
                self._write_failure_report(user_text, skill_names, exc)
                raise
            assistant: dict[str, Any] = {"role": "assistant", "content": turn.content or ""}
            if turn.tool_calls:
                assistant["tool_calls"] = [
                    {
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": call["name"],
                            "arguments": json.dumps(call["arguments"], ensure_ascii=False),
                        },
                    }
                    for call in turn.tool_calls
                ]
            self.history.append(assistant)
            if turn.content:
                self.emit(f"[第 {round_index} 轮] {clip(turn.content, 400)}")
            if not turn.tool_calls:
                if tool_nudges < 3 and asks_for_another_tool(turn.content or ""):
                    tool_nudges += 1
                    self.history.append(
                        {
                            "role": "user",
                            "content": TOOL_NUDGE,
                        }
                    )
                    self.emit(f"[第 {round_index} 轮] 未调用工具，继续下一轮")
                    continue
                final = turn.content or "（模型没有返回文本）"
                break
            stop = False
            for call in turn.tool_calls:
                signature = json.dumps(
                    [call["name"], call["arguments"]], ensure_ascii=False, sort_keys=True
                )
                if signature == self._last_call_signature:
                    self._consecutive_repeats += 1
                else:
                    self._last_call_signature = signature
                    self._consecutive_repeats = 1
                arguments = call["arguments"] if isinstance(call["arguments"], dict) else {}
                sql_text = arguments.get("sql") if isinstance(arguments, dict) else None
                if isinstance(sql_text, str) and sql_text.strip():
                    self.emit(f"[第 {round_index} 轮] 调用 {call['name']}")
                    self.emit("SQL:\n" + sql_text.strip())
                else:
                    shown = json.dumps(call["arguments"], ensure_ascii=False)
                    self.emit(f"[第 {round_index} 轮] 调用 {call['name']} {clip(shown, 240)}")
                watches_files = call["name"] in {"write_file", "edit_file", "run_shell"}
                before_files = workspace.file_stamps(self.root) if watches_files else {}
                if self._consecutive_repeats >= 4:
                    result = "已中断：相同工具和参数连续重复了 4 次。请根据已有结果直接回答。"
                    stop = True
                else:
                    result = self.dispatch(call["name"], call["arguments"])
                self.emit(f"[第 {round_index} 轮] 结果 {clip(result, 300)}")
                if watches_files:
                    self._emit_generated_files(before_files)
                self.history.append(
                    {"role": "tool", "tool_call_id": call["id"], "content": result}
                )
            if stop:
                final = "相同工具调用连续重复次数过多，循环已停止。请缩小问题或更换权限模式后重试。"
                break
        else:
            final = "达到最大轮次，Agent 停止。可以增大 --max-rounds，或先 /compact 再继续。"
        if self.save_session and self.depth == 0:
            self._write_session()
        return final

    def _request_messages(self) -> list[dict[str, Any]]:
        return [{"role": "system", "content": self.system_prompt_text()}, *self.history]

    def compact(self) -> str:
        compacted = []
        groups = message_groups(self.history)
        start = max(0, len(groups) - 8)
        task = next((i for i in range(min(start + 1, len(groups)) - 1, -1, -1)
                     if groups[i][0]["role"] == "user" and groups[i][0]["content"] != TOOL_NUDGE), None)
        for i, group in enumerate(groups):
            if i < start and i != task:
                continue
            for message in group:
                if message.get("role") == "tool" and len(message.get("content", "")) > 500:
                    compacted.append({**message, "content": message["content"][:500] + "\n...[compacted]"})
                else:
                    compacted.append(message)
        self.history = compacted
        return f"上下文已折叠，保留最近 {len(self.history)} 条消息。"

    def _write_session(self) -> None:
        path = self.root / "sessions" / "latest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "permission_mode": self.permission_mode,
            "messages": self.history,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _write_failure_report(
        self, user_text: str, skill_names: list[str], error: Exception
    ) -> None:
        """模型中断时保留已经完成的工具结果，避免分析任务完全丢失。"""
        path = self.root / "exports" / "model_failure.md"
        calls: dict[str, tuple[str, str]] = {}
        completed: list[str] = []
        for message in self.history:
            if message.get("role") == "assistant":
                for call in message.get("tool_calls") or []:
                    function = call.get("function") or {}
                    calls[str(call.get("id") or "")] = (
                        str(function.get("name") or "未知工具"),
                        str(function.get("arguments") or "{}"),
                    )
            elif message.get("role") == "tool":
                call_id = str(message.get("tool_call_id") or "")
                name, arguments = calls.get(call_id, ("未知工具", "{}"))
                result = str(message.get("content") or "")
                if name == "read_file":
                    result = result.splitlines()[0] if result else "（无返回内容）"
                else:
                    result = clip(result, 1000)
                completed.append(
                    f"- `{name}` `{arguments}`\n  - 结果：{result.replace(chr(10), ' ')}"
                )

        section = "\n".join(
            [
                "# Agent 执行中断记录",
                "",
                "## 执行状态",
                "- 状态：模型请求失败，分析未完成。",
                f"- 原始任务：{user_text}",
                f"- 错误：`{type(error).__name__}: {error}`",
                "",
                "## 已完成的工具结果",
                *(completed or ["- 模型在调用任何工具前中断。"]),
                "",
                "## 后续处理",
                "模型服务恢复后，可重新运行同一任务；本文件仅保留中断前已获得的原始证据，不把它们当作完整分析结论。",
            ]
        )
        try:
            if path.is_file():
                existing = path.read_text(encoding="utf-8").rstrip()
                section = f"{existing}\n\n---\n\n{section}"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(section + "\n", encoding="utf-8")
            self.emit(f"模型请求失败，已保留中断报告：{path.relative_to(self.root)}")
        except OSError as report_error:
            self.emit(f"模型请求失败，且无法写入中断报告：{report_error}")

    def _write_java_code_report(
        self, user_text: str, status: str, error: Exception | None = None
    ) -> None:
        """流水线异常时，把失败状态追加到工作区与运行时 exports 报告。"""
        lines = [
            "## 运行记录",
            f"- 状态：{status}",
            f"- 原始任务：{user_text}",
        ]
        if error is not None:
            lines.append(f"- 错误：`{type(error).__name__}: {error}`")
        section = "\n".join(lines)
        for path in (
            java_code.report_path(self.root),
            script_dir() / "exports" / java_code.report_name(self.root),
        ):
            try:
                if path.is_file():
                    existing = path.read_text(encoding="utf-8").rstrip()
                    text = f"{existing}\n\n---\n\n{section}\n"
                else:
                    text = f"# Java/Groovy 代码分析\n\n{section}\n"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
                self.emit(f"已保留 java_code 失败记录：{path}")
            except OSError as report_error:
                self.emit(f"无法写入 java_code 失败记录：{report_error}")

    def load_session(self) -> str:
        path = self.root / "sessions" / "latest.json"
        if not path.is_file():
            return "没有可恢复的会话。"
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.history = list(payload.get("messages") or [])
        return f"已恢复 {len(self.history)} 条消息。"

    def _build_tools(self) -> list[Tool]:
        return [
            Tool(
                "read_file",
                "读取工作区内的文本文件，返回带行号的内容。",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "相对工作区的路径"},
                        "offset": {"type": "integer", "description": "从 1 开始的行号"},
                        "limit": {"type": "integer", "description": "最多读取的行数，默认 200"},
                    },
                    "required": ["path"],
                },
                lambda args: workspace.read_file(self, args),
            ),
            Tool(
                "write_file",
                "在工作区内创建或覆盖文本文件。覆盖已有文件前必须先 read_file。",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["path", "content"],
                },
                lambda args: workspace.write_file(self, args),
            ),
            Tool(
                "edit_file",
                "把文件中唯一匹配的原文替换成新文。调用前必须先 read_file。",
                {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "old_string": {"type": "string"},
                        "new_string": {"type": "string"},
                    },
                    "required": ["path", "old_string", "new_string"],
                },
                lambda args: workspace.edit_file(self, args),
            ),
            Tool(
                "list_files",
                "按 glob 列出工作区内的文件。",
                {
                    "type": "object",
                    "properties": {"pattern": {"type": "string", "description": "例如 *.py 或 rag/*.md"}},
                    "required": ["pattern"],
                },
                lambda args: workspace.list_files(self, args),
            ),
            Tool(
                "grep_search",
                "在工作区文本里搜索正则表达式，返回 文件:行号:内容。",
                {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string"},
                        "glob": {"type": "string", "description": "可选，例如 *.py"},
                    },
                    "required": ["pattern"],
                },
                lambda args: workspace.grep_search(self, args),
            ),
            Tool(
                "run_shell",
                "在工作区执行 Shell 命令。可用管道、重定向、heredoc；禁止 sudo、rm 等危险程序。仅 accept-edits 可用。",
                {
                    "type": "object",
                    "properties": {"command": {"type": "string"}},
                    "required": ["command"],
                },
                lambda args: workspace.run_shell(self, args),
            ),
            Tool(
                "skill",
                "按名称加载 SKILL.md。mode=inline 返回正文；mode=fork 用只读子任务执行该技能。",
                {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "mode": {"type": "string", "enum": ["inline", "fork"]},
                        "task": {"type": "string", "description": "fork 时交给子任务的具体问题"},
                    },
                    "required": ["name"],
                },
                lambda args: skill_exec.execute_skill(self, args),
            ),
            Tool(
                "skill_create",
                "把可复用方法写成项目级 skills/<名称>/SKILL.md。",
                {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "description": {"type": "string"},
                        "when_to_use": {"type": "string"},
                        "body": {"type": "string"},
                    },
                    "required": ["name", "description", "body"],
                },
                lambda args: skill_exec.create_skill(self, args),
            ),
            Tool(
                "agent",
                "派一个上下文隔离的子 Agent。explore/plan 只读，general 继承当前权限。",
                {
                    "type": "object",
                    "properties": {
                        "agent_type": {"type": "string", "enum": ["explore", "plan", "general"]},
                        "task": {"type": "string"},
                    },
                    "required": ["agent_type", "task"],
                },
                lambda args: subagent.run_subagent(self, args),
            ),
        ]


def create_agent(
    root: str | Path = ".",
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    permission_mode: str = "default",
    max_rounds: int = 12,
    enable_mcp: bool = True,
    save_session: bool = True,
    quiet: bool = False,
    timeout: float = 300,
    client: Any = None,
    user_skill_dir: Path | None = None,
    log_model: bool = False,
) -> Agent:
    """创建一个绑定到工作区的 Agent。传入 client 时可替换模型实现。"""
    root_path = Path(root).resolve()
    load_dotenv(root_path)
    if client is None:
        log_path = None
        if log_model:
            # 模型日志属于运行时本身；--root 只切换 Agent 的工作区，不能把日志写入目标项目。
            log_path = script_dir() / "logs" / "model.log"
        provider = provider_by_id(model)
        client = OpenAIClient(
            base_url=base_url or provider["base_url"],
            api_key=api_key if api_key is not None else provider["api_key"],
            model=provider["model"],
            timeout=timeout,
            log_path=log_path,
            context_window=provider.get("context_window"),
        )
    return Agent(
        root=root_path,
        client=client,
        permission_mode=permission_mode,
        max_rounds=max_rounds,
        enable_mcp=enable_mcp,
        save_session=save_session,
        quiet=quiet,
        user_skill_dir=user_skill_dir,
    )
