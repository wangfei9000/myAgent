"""java_code 技能的运行时编排：列文件 → 逐文件独立分析 → 综合分析。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import script_dir
from .util import clip, iter_files

# 单文件发给模型时的源码上限；超过则截断并在提示里说明。
_SOURCE_CHARS = 100_000
# 发给模型做综合分析时的报告上限。剩余文件判断始终读完整报告，不受此限制。
_REPORT_CHARS = 400_000

_BUILD_CANDIDATES = (
    "README.md",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
)


def report_name(root: Path) -> str:
    return f"{root.name or 'workspace'}_analysis.md"


def report_path(root: Path) -> Path:
    return root / "exports" / report_name(root)


_SKIP_SOURCE_DIRS = {
    "build",
    "target",
    "out",
    "bin",
    ".gradle",
    "node_modules",
    ".git",
    "exports",
}


def list_source_files(root: Path) -> list[str]:
    """列出工作区内的 *.groovy / *.java；跳过构建产物目录。"""
    groovy: list[str] = []
    java: list[str] = []
    for path in iter_files(root):
        rel = path.relative_to(root).as_posix()
        parts = set(Path(rel).parts)
        if parts & _SKIP_SOURCE_DIRS:
            continue
        suffix = path.suffix.lower()
        if suffix == ".groovy":
            groovy.append(rel)
        elif suffix == ".java":
            java.append(rel)
    groovy.sort()
    java.sort()
    # Groovy 在前，Java 随后；两类都会分析。
    return groovy + java


def _read_text(path: Path, limit: int | None = None) -> str:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return f"（无法读取：{exc}）"
    if limit is not None and len(text) > limit:
        return text[:limit] + f"\n...[已截断 {len(text) - limit} 个字符]"
    return text


def _numbered(text: str) -> str:
    lines = text.splitlines()
    return "\n".join(f"{index}|{line}" for index, line in enumerate(lines, start=1))


def _build_context(root: Path) -> str:
    parts: list[str] = []
    for name in _BUILD_CANDIDATES:
        path = root / name
        if path.is_file():
            parts.append(f"### {name}\n```\n{_read_text(path, 8000)}\n```")
    return "\n\n".join(parts) if parts else "（未找到 README / 构建文件）"


def _already_analyzed(report_text: str) -> set[str]:
    found = set()
    for match in re.finditer(r"^### `([^`]+)`\s*$", report_text, re.MULTILINE):
        found.add(match.group(1).strip())
    return found


def _strip_fences(text: str) -> str:
    content = (text or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:markdown|md)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    return content.strip()


def _model_text(client: Any, system: str, user: str) -> str:
    """单次无工具调用；每次独立上下文，不沿用 history。"""
    turn = client.complete(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        tools=[],
    )
    return (turn.content or "").strip()


def _write_report(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")


def _append_report(path: Path, chunk: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    body = existing.rstrip()
    addition = chunk.strip()
    if body:
        text = f"{body}\n\n{addition}\n"
    else:
        text = addition + "\n"
    path.write_text(text, encoding="utf-8")


def _sync_to_runtime(root: Path) -> Path | None:
    source = report_path(root)
    target = script_dir() / "exports" / report_name(root)
    if not source.is_file():
        return None
    if source.resolve() == target.resolve():
        return target
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError:
        return None
    return target


def run_pipeline(agent: Any, user_text: str) -> str:
    """
    编排流程：
    1. 扫描 java/groovy 文件清单，先给模型看一遍；
    2. 每个源码文件单独调用一次模型，分析结果追加到报告；
    3. 把整份阶段 1 报告再发给模型，做依赖与运行逻辑综合分析并追加。
    """
    root: Path = agent.root
    path = report_path(root)
    sources = list_source_files(root)
    if not sources:
        message = f"工作区 {root} 内未找到 *.java / *.groovy 文件。"
        agent.emit(message)
        return message

    build_ctx = _build_context(root)
    resume = path.is_file()
    if resume:
        existing = path.read_text(encoding="utf-8")
        done = _already_analyzed(existing)
        agent.emit(f"java_code：发现已有报告，已完成 {len(done)} 个文件，将跳过它们")
    else:
        done = set()
        header = "\n".join(
            [
                f"# Java/Groovy 代码分析：{root.name}",
                "",
                "## 分析对象",
                f"- 路径：`{root}`",
                f"- 原始任务：{user_text}",
                f"- 源码文件数：{len(sources)}（*.groovy / *.java）",
                "",
                "## 构建与说明摘录",
                build_ctx,
                "",
                "## 待分析文件清单",
                *[f"- `{item}`" for item in sources],
            ]
        )
        _write_report(path, header)
        agent.emit(f"java_code：已初始化报告 {path.relative_to(root)}")

        # —— 步骤 1：先让模型看文件清单 ——
        agent.emit(f"java_code：共 {len(sources)} 个源码文件，先把清单发给模型确认范围")
        try:
            overview = _model_text(
                agent.client,
                system=(
                    "你是 Java/Groovy 代码分析助手。用户会给出项目内全部源码文件清单。"
                    "请用简体中文简要确认分析范围：文件数量、主要目录结构、建议优先分析的入口类。"
                    "不要编造未列出的文件；不要输出完整报告；不超过 20 行。"
                ),
                user=(
                    f"工作区：{root}\n任务：{user_text}\n\n"
                    f"构建摘录：\n{clip(build_ctx, 6000)}\n\n"
                    "源码文件清单：\n"
                    + "\n".join(f"- {item}" for item in sources)
                ),
            )
        except Exception as exc:
            agent.emit(f"java_code：清单确认调用失败：{exc}")
            overview = f"（清单确认失败：{type(exc).__name__}: {exc}）"
        if overview:
            _append_report(path, "## 模型对文件清单的确认\n\n" + overview)
            agent.emit(f"java_code：清单确认完成：{clip(overview, 200)}")
        _append_report(path, "## 阶段 1：文件与方法清单")

    # —— 步骤 2：逐文件独立调用 ——
    report_now = path.read_text(encoding="utf-8") if path.is_file() else ""
    if "## 阶段 1：文件与方法清单" not in report_now:
        _append_report(path, "## 阶段 1：文件与方法清单")

    pending = [item for item in sources if item not in done]
    # max_rounds 作为本轮可新分析的文件数上限（预留综合分析等调用）。
    budget = max(int(getattr(agent, "max_rounds", 12) or 12) - 2, 1)
    if len(pending) > budget:
        agent.emit(
            f"java_code：待分析 {len(pending)} 个，受 --max-rounds={agent.max_rounds} 限制，"
            f"本轮只处理前 {budget} 个"
        )
        pending = pending[:budget]

    file_system = (
        "你是 Java/Groovy 单文件分析器。每次只分析用户给出的这一个源码文件。"
        "根据带行号的源码写出 Markdown 片段，使用简体中文，严格使用以下结构，不要输出其它文件的内容：\n\n"
        "### `<相对路径>`\n"
        "- 文件职责：...\n"
        "- 类型：`包.类型`（若无类型写“无类定义”）\n\n"
        "| 方法/构造器 | 起始行 | 职责 | 输入、输出或状态变化 |\n"
        "|---|---|---|---|\n"
        "| ... | ... | ... | ... |\n\n"
        "规则：\n"
        "- 列出该文件中声明的全部方法/构造器；行号必须来自源码左侧行号。\n"
        "- 不要分析其它文件，不要写阶段 2/3，不要用代码围栏包裹整段输出。\n"
        "- 无法确认的写“未确认”，禁止编造。"
    )

    for index, rel in enumerate(pending, start=1):
        abs_path = root / rel
        agent.emit(f"java_code：[{index}/{len(pending)}] 独立分析 `{rel}`")
        raw = _read_text(abs_path)
        numbered = _numbered(raw if len(raw) <= _SOURCE_CHARS else raw[:_SOURCE_CHARS])
        truncated_note = ""
        if len(raw) > _SOURCE_CHARS:
            truncated_note = f"\n（源码过长，已截断到 {_SOURCE_CHARS} 字符）\n"
        try:
            section = _model_text(
                agent.client,
                system=file_system,
                user=(
                    f"请分析下面这一个文件，并只输出该文件的 Markdown 小节。\n\n"
                    f"相对路径：`{rel}`\n{truncated_note}\n"
                    f"带行号源码：\n{numbered}"
                ),
            )
        except Exception as exc:
            section = (
                f"### `{rel}`\n"
                f"- 文件职责：分析失败（`{type(exc).__name__}: {exc}`）\n"
                f"- 类型：未确认\n\n"
                f"| 方法/构造器 | 起始行 | 职责 | 输入、输出或状态变化 |\n"
                f"|---|---|---|---|\n"
                f"| （分析失败） | - | - | - |"
            )
            agent.emit(f"java_code：`{rel}` 分析失败：{exc}")
        section = _strip_fences(section)
        if f"### `{rel}`" not in section and not section.lstrip().startswith("### "):
            section = f"### `{rel}`\n\n{section}"
        _append_report(path, section)
        _sync_to_runtime(root)
        agent.emit(f"java_code：已追加 `{rel}` 的分析结果")

    # —— 步骤 3：整份阶段 1 报告再交给模型做综合分析 ——
    # 是否还有未分析文件必须看完整报告；截断后会把末尾文件误判成「未完成」。
    report_full = path.read_text(encoding="utf-8") if path.is_file() else ""
    remaining = [item for item in sources if item not in _already_analyzed(report_full)]
    if remaining:
        agent.emit(
            f"java_code：仍有 {len(remaining)} 个文件未分析，本轮跳过综合分析；"
            "再次运行同一命令可续跑"
        )
        synced = _sync_to_runtime(root)
        rel_report = path.relative_to(root).as_posix()
        summary = (
            f"java_code 阶段 1 进行中。\n"
            f"- 报告：`{rel_report}`\n"
            f"- 源码文件：{len(sources)}（本轮新分析 {len(pending)}，剩余 {len(remaining)}）\n"
            f"- 分析对象：`{root}`"
        )
        if synced is not None:
            agent.emit(f"java_code：已同步到 {synced}")
        agent.history.append({"role": "user", "content": user_text})
        agent.history.append({"role": "assistant", "content": summary})
        return summary

    if "## 阶段 2：依赖关系" in report_full or "## 阶段 2" in report_full:
        agent.emit("java_code：报告已含阶段 2，跳过综合分析")
        synced = _sync_to_runtime(root)
        rel_report = path.relative_to(root).as_posix()
        summary = (
            f"java_code 分析已完成（报告已存在综合分析）。\n"
            f"- 报告：`{rel_report}`\n"
            f"- 源码文件：{len(sources)}\n"
            f"- 分析对象：`{root}`"
        )
        agent.history.append({"role": "user", "content": user_text})
        agent.history.append({"role": "assistant", "content": summary})
        return summary

    agent.emit(
        f"java_code：阶段 1 完成（{len(sources)}/{len(sources)}），"
        "把全部文件分析结果发给模型做综合分析"
    )
    report_text = report_full
    if len(report_text) > _REPORT_CHARS:
        agent.emit(
            f"java_code：报告 {len(report_text)} 字符，综合分析将截到 {_REPORT_CHARS}；"
            "文件结论仍全部保留在报告文件中"
        )
        report_text = report_text[:_REPORT_CHARS] + f"\n...[已截断 {len(report_full) - _REPORT_CHARS} 个字符]"
    synthesize_system = (
        "你是 Java/Groovy 项目综合分析助手。用户会提供已经完成的「阶段 1：文件与方法清单」报告。"
        "请基于这份报告（不要要求重新读源码）继续写出阶段 2 和阶段 3，使用简体中文，"
        "不要重复阶段 1 正文，不要用代码围栏包裹整段输出。严格使用以下结构：\n\n"
        "## 阶段 2：依赖关系\n"
        "| 来源 | 关系 | 目标 | 证据 |\n"
        "|---|---|---|---|\n\n"
        "## 阶段 3：从 main 开始的运行逻辑\n"
        "1. `文件:行号` — `类型.方法`：...\n\n"
        "## 未知与风险\n"
        "- ...\n\n"
        "规则：只依据报告中的证据；区分源码直接引用、框架注入与构建依赖；"
        "没有 main 时说明等效入口；不确定处写入未知与风险。"
    )
    try:
        synthesis = _model_text(
            agent.client,
            system=synthesize_system,
            user=(
                f"工作区：{root}\n任务：{user_text}\n\n"
                "下面是已完成的分析报告，请追加阶段 2、阶段 3 与未知与风险：\n\n"
                f"{report_text}"
            ),
        )
    except Exception as exc:
        synthesis = (
            "## 阶段 2：依赖关系\n\n"
            f"综合分析失败：`{type(exc).__name__}: {exc}`\n\n"
            "## 阶段 3：从 main 开始的运行逻辑\n\n"
            "（未完成）\n\n"
            "## 未知与风险\n\n"
            f"- 综合分析调用失败：{exc}"
        )
        agent.emit(f"java_code：综合分析失败：{exc}")

    synthesis = _strip_fences(synthesis)
    # 若模型把整份报告又抄了一遍，尽量只保留阶段 2 起的内容。
    for marker in ("## 阶段 2：依赖关系", "## 阶段 2"):
        if marker in synthesis:
            synthesis = synthesis[synthesis.index(marker) :].strip()
            break
    _append_report(path, synthesis)
    synced = _sync_to_runtime(root)
    rel_report = path.relative_to(root).as_posix()
    agent.emit(f"java_code：综合分析已追加，报告 {rel_report}")
    if synced is not None:
        agent.emit(f"java_code：已同步到 {synced}")

    summary = (
        f"java_code 分析完成。\n"
        f"- 报告：`{rel_report}`\n"
        f"- 源码文件：{len(sources)}（本轮新分析 {len(pending)}）\n"
        f"- 分析对象：`{root}`"
    )
    agent.history.append({"role": "user", "content": user_text})
    agent.history.append({"role": "assistant", "content": summary})
    return summary
