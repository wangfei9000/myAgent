"""为本地模型构建有界的请求视图；不改原始会话和已执行的工具调用。"""

from __future__ import annotations

import json
import re

TOOL_NUDGE = "你这一轮没有调用工具，任务还没做完。请立刻调用下一个工具，不要只用文字描述。"


def _cost(value: object) -> int:
    # 无需安装某个模型的 tokenizer。序列化后按 UTF-8 字节估算，中英文区别计费。
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return 8 + (len(data) + 1) // 2


def message_groups(messages: list[dict]) -> list[list[dict]]:
    """一个 assistant 的所有并行调用和对应结果必须一起保留或一起丢弃。"""
    groups = []
    i = 0
    while i < len(messages):
        msg = messages[i]
        i += 1
        if msg.get("role") == "tool":
            continue  # 旧版 /compact 保存的会话可能从工具结果中间开始
        group = [msg]
        calls = msg.get("tool_calls") or []
        if calls:
            ids = {call["id"] for call in calls}
            while i < len(messages) and messages[i].get("role") == "tool":
                result = messages[i]
                i += 1
                if result.get("tool_call_id") in ids:
                    ids.remove(result["tool_call_id"])
                    group.append(result)
            if ids:  # 不重放中断时没有收齐结果的一组
                continue
        groups.append(group)
    return groups


def _excerpt(text: str, chars: int) -> str:
    if len(text) <= chars:
        return text
    head = chars * 3 // 4
    return text[:head] + "\n…[上下文预算：中段已省略]…\n" + text[-(chars - head):]


def _fold_old_pages(groups: list[list[dict]]) -> int | None:
    latest = None
    for i in reversed(range(len(groups))):
        group = groups[i]
        names = {c["id"]: c["function"]["name"] for c in group[0].get("tool_calls", [])}
        for j in reversed(range(1, len(group))):
            msg = group[j]
            text = msg.get("content", "")
            if not names.get(msg.get("tool_call_id"), "").startswith("mcp__playwright__"):
                continue
            if "### Snapshot" not in text or not ("[ref=" in text or "```yaml" in text):
                continue
            if latest is None:
                latest = i
                continue
            # 保留页面和操作结果的线索，但不让旧快照里的 ref 再指导点击。
            facts = [line.strip() for line in text.splitlines()
                     if "Page URL:" in line or "Page Title:" in line or line.startswith("新页面截图：")]
            sample = re.sub(r"\s*\[ref=[^\]]*\]", "", text.split("### Snapshot", 1)[1])
            summary = "\n".join(["[旧页面快照摘要，不可用于定位]", *facts, _excerpt(sample, 360)])
            group[j] = {**msg, "content": summary}
    return latest


def mcp_server_from_tool_name(name: str) -> str | None:
    parts = name.split("__")
    if len(parts) >= 3 and parts[0] == "mcp" and parts[1]:
        return parts[1]
    return None


def _tool_server(tool: dict) -> str | None:
    if not isinstance(tool, dict):
        return None
    function = tool.get("function")
    if isinstance(function, dict):
        name = str(function.get("name") or "")
    else:
        name = str(tool.get("name") or "")
    return mcp_server_from_tool_name(name)


def _largest_mcp_server(tools: list[dict], keep: set[str] | None) -> str | None:
    sizes: dict[str, int] = {}
    for tool in tools:
        server = _tool_server(tool)
        if server is None or (keep is not None and server in keep):
            continue
        sizes[server] = sizes.get(server, 0) + _cost(tool)
    if not sizes:
        return None
    return max(sizes, key=lambda name: (sizes[name], name))


def fit_request(
    messages: list[dict],
    tools: list[dict],
    budget: int,
    keep_servers: set[str] | None = None,
) -> tuple[list[dict], list[dict], int, list[str]]:
    """装进预算。放不下时按整个 MCP 服务丢掉最大的那组，不改单个工具的参数。"""
    current = list(tools)
    dropped: list[str] = []
    while True:
        try:
            view, estimate = fit_messages(messages, current, budget)
        except ValueError:
            server = _largest_mcp_server(current, keep_servers)
            if server is None:
                raise
            current = [tool for tool in current if _tool_server(tool) != server]
            dropped.append(server)
            continue
        return view, current, estimate, dropped


def fit_messages(messages: list[dict], tools: list[dict], budget: int) -> tuple[list[dict], int]:
    """返回可发送的消息及估算的输入 tokens（包括工具定义和模板余量）。"""
    groups = message_groups(messages)
    latest_page = _fold_old_pages(groups)
    costs = [sum(_cost(msg) for msg in group) for group in groups]
    total = 96 + _cost(tools) + sum(costs)
    if total <= budget:
        return [msg for group in groups for msg in group], total
    last = len(groups) - 1
    users = [i for i, g in enumerate(groups) if g[0]["role"] == "user"]
    task = next((i for i in reversed(users) if groups[i][0]["content"] != TOOL_NUDGE),
                users[-1] if users else None)
    pinned = {i for i, g in enumerate(groups) if g[0]["role"] == "system"}
    if groups:
        pinned.add(last)
    if task is not None:
        pinned.add(task)
        recent_call = next((i for i in range(last, task, -1) if len(groups[i]) > 1), None)
        if recent_call is not None:
            pinned.add(recent_call)
    if latest_page is not None and (task is None or latest_page >= task):
        pinned.add(latest_page)

    def shorten(i: int, chars: int) -> None:
        nonlocal total
        for j, msg in enumerate(groups[i][1:], start=1):
            text = msg.get("content")
            if isinstance(text, str) and len(text) > chars:
                groups[i][j] = {**msg, "content": _excerpt(text, chars)}
        size = sum(_cost(msg) for msg in groups[i])
        total += size - costs[i]
        costs[i] = size

    # 先缩短旧工具输出，保留动作与首尾证据。优先保留最近一次追问的问答。
    for i in range(len(groups)):
        if total <= budget:
            break
        if i not in pinned and len(groups[i]) > 1:
            shorten(i, 480)
    for i in range(len(groups)):
        if total <= budget:
            break
        if i not in pinned and len(groups[i]) > 1:
            total -= costs[i]
            groups[i] = []
    # 追问常依赖上一问的结论。先给长问答保留首尾，再考虑整段丢弃。
    if task is not None:
        for i in range(task):
            if total <= budget:
                break
            if not groups[i] or i in pinned:
                continue
            msg = groups[i][0]
            text = msg.get("content")
            if len(groups[i]) == 1 and isinstance(text, str) and len(text) > 800:
                groups[i][0] = {**msg, "content": _excerpt(text, 800)}
                size = _cost(groups[i][0])
                total += size - costs[i]
                costs[i] = size
    # 仍然放不下时，按整个旧问答移除，避免请求以无来源的 assistant 回答开头。
    for start, end in zip(users, users[1:]):
        if total <= budget or start == task:
            break
        for i in range(start, end):
            if groups[i] and i not in pinned:
                total -= costs[i]
                groups[i] = []
    # 当前任务中间的文字（例如多次工具提醒）也可丢弃。
    for i in range(len(groups)):
        if total <= budget:
            break
        if groups[i] and i not in pinned:
            total -= costs[i]
            groups[i] = []
    # 最后才缩最近的工具结果。系统规则、当前用户任务和调用参数永不截断。
    for chars in (6000, 2000, 480, 96):
        if total <= budget:
            break
        for i in sorted(pinned):
            if total > budget and len(groups[i]) > 1:
                shorten(i, chars)
    if total > budget:
        raise ValueError(f"本轮必要输入约 {total} tokens，超过输入预算 {budget}；"
                         "请拆分任务、减少所选技能，或核对服务端窗口与 context_window 配置。")
    return [msg for group in groups for msg in group], total
