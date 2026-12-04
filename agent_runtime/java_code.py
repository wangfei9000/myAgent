"""java_code：入口驱动的架构与主调用链分析（非全仓方法盘点）。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import script_dir
from .util import clip, iter_files

_SOURCE_CHARS = 80_000
_NOTE_CHARS = 12_000
_SYNTHESIS_CHARS = 120_000

_BUILD_CANDIDATES = (
    "README.md",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
)

# 构建产物与常见噪声目录（通用，不含具体业务项目名）。
_SKIP_DIRS = {
    "build",
    "target",
    "out",
    "bin",
    ".gradle",
    "node_modules",
    ".git",
    "exports",
    "docs",
    "doc",
    "test",
    "tests",
    "testdata",
    "__tests__",
}

# 目录名命中则视为领域模型/实体：默认只统计，不深读。
_DOMAIN_DIR_NAMES = {
    "domain",
    "domains",
    "entity",
    "entities",
    "model",
    "models",
    "po",
    "pojo",
}

# 目录角色（通用启发式，用于分层与排序，不绑定具体项目类名）。
# 注意：不要把 main/app 当入口目录，否则 src/main/java 会全被误判。
_ENTRY_DIR_NAMES = {"init", "bootstrap", "boot", "startup"}
_WEB_DIR_NAMES = {
    "controller",
    "controllers",
    "rest",
    "api",
    "web",
    "endpoint",
    "endpoints",
    "servlet",
    "servlets",
}
_SERVICE_DIR_NAMES = {"service", "services", "usecase", "usecases"}
_INFRA_DIR_NAMES = {
    "config",
    "configuration",
    "security",
    "auth",
    "filter",
    "filters",
    "interceptor",
    "interceptors",
    "sandbox",
    "storage",
    "infra",
    "infrastructure",
}


def report_name(root: Path) -> str:
    return f"{root.name or 'workspace'}_analysis.md"


def report_path(root: Path) -> Path:
    return root / "exports" / report_name(root)


def list_source_files(root: Path) -> list[str]:
    """兼容旧接口：返回跳过噪声后的源码相对路径。"""
    classified = classify_sources(root)
    return (
        classified["candidates"]
        + classified["web_other"]
        + classified["domain"]
        + classified["other"]
    )


def classify_sources(root: Path) -> dict[str, list[str]]:
    """按通用目录/文件名启发式分层；不写死任何业务项目类名。"""
    groovy: list[str] = []
    java: list[str] = []
    for path in iter_files(root):
        rel = path.relative_to(root).as_posix()
        parts_lower = {part.lower() for part in Path(rel).parts}
        if parts_lower & {name.lower() for name in _SKIP_DIRS}:
            continue
        name = Path(rel).name.lower()
        if rel.count("/") == 0 and (
            name.startswith("test") or name.endswith("test.java") or name.endswith("test.groovy")
        ):
            continue
        suffix = path.suffix.lower()
        if suffix == ".groovy":
            groovy.append(rel)
        elif suffix == ".java":
            java.append(rel)
    all_files = sorted(groovy) + sorted(java)

    candidates: list[str] = []
    web_other: list[str] = []
    domain: list[str] = []
    other: list[str] = []
    for rel in all_files:
        layer = _file_layer(rel)
        if layer == "domain":
            domain.append(rel)
        elif layer in {"entry", "web_key", "service", "infra"}:
            candidates.append(rel)
        elif layer == "web_other":
            web_other.append(rel)
        else:
            other.append(rel)

    candidates.sort(key=lambda item: (_heuristic_score(item), item))
    return {
        # deep 兼容旧字段名：启发式候选；真正深读列表由模型从候选中挑选。
        "deep": candidates,
        "candidates": candidates,
        "controllers_other": web_other,
        "web_other": web_other,
        "domain": domain,
        "other": other,
        "all": all_files,
    }


def _path_dirs(rel: str) -> set[str]:
    return {part.lower() for part in Path(rel).parts[:-1]}


def _file_layer(rel: str) -> str:
    dirs = _path_dirs(rel)
    stem = Path(rel).stem.lower()
    name = Path(rel).name.lower()

    if dirs & _DOMAIN_DIR_NAMES:
        return "domain"

    entry_name = (
        stem in {"application", "bootstrap", "main", "app", "startup"}
        or stem.endswith("application")
        or stem.endswith("bootstrap")
        or "urlmapping" in stem
        or stem in {"routes", "router", "routing"}
        or stem.endswith("routes")
        or stem.endswith("router")
    )
    if dirs & _ENTRY_DIR_NAMES or entry_name:
        return "entry"

    web_name = any(
        token in stem
        for token in (
            "controller",
            "resource",
            "endpoint",
            "servlet",
            "handler",
            "facade",
        )
    ) or name.endswith("controller.groovy") or name.endswith("controller.java")
    if web_name or dirs & _WEB_DIR_NAMES:
        if _is_key_web_name(stem):
            return "web_key"
        return "web_other"

    service_name = stem.endswith("service") or stem.endswith("usecase") or stem.endswith("manager")
    if service_name or dirs & _SERVICE_DIR_NAMES:
        return "service"

    infra_name = any(
        token in stem
        for token in (
            "security",
            "auth",
            "filter",
            "interceptor",
            "config",
            "configuration",
            "sandbox",
            "storage",
            "adapter",
            "factory",
            "listener",
            "encoder",
            "decoder",
        )
    )
    if infra_name or dirs & _INFRA_DIR_NAMES:
        return "infra"

    return "other"


def _is_key_web_name(stem: str) -> bool:
    """通用“更可能是入口/骨架”的 Web 类名，不绑定具体业务。"""
    keys = (
        "base",
        "abstract",
        "login",
        "auth",
        "security",
        "home",
        "index",
        "main",
        "root",
        "gateway",
        "api",
        "admin",
        "session",
        "oauth",
        "sso",
        "workflow",
        "process",
        "job",
        "task",
        "component",
        "script",
        "upload",
        "file",
        "message",
        "chat",
        "webhook",
        "callback",
    )
    return any(token in stem for token in keys)


def _heuristic_score(rel: str) -> int:
    """分数越小越优先；仅作模型未给出清单时的回退排序。"""
    layer = _file_layer(rel)
    stem = Path(rel).stem.lower()
    base = {
        "entry": 0,
        "web_key": 100,
        "service": 200,
        "infra": 300,
        "web_other": 400,
        "other": 500,
        "domain": 900,
    }.get(layer, 500)
    # 同层内再按通用关键词微调。
    bonus = 0
    for index, token in enumerate(
        (
            "application",
            "bootstrap",
            "urlmapping",
            "route",
            "base",
            "abstract",
            "login",
            "auth",
            "security",
            "home",
            "config",
            "filter",
            "service",
        )
    ):
        if token in stem:
            bonus = index
            break
    return base + bonus


def _parse_deep_read_list(text: str, allowed: set[str]) -> list[str]:
    """从模型输出中解析深读清单；只保留清单里真实存在的路径。"""
    content = _strip_fences(text)
    lines = content.splitlines()
    collected: list[str] = []
    in_block = False
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^DEEP_READ\s*[:：]", line, re.IGNORECASE):
            in_block = True
            inline = re.split(r"[:：]", line, maxsplit=1)[1].strip()
            if inline:
                for part in re.split(r"[,，\s]+", inline):
                    if part:
                        collected.append(part.strip(" `"))
            continue
        if in_block:
            if line.startswith("#") and not line.startswith("#"):
                break
            if re.match(r"^##\s+", line):
                break
            if line.startswith("-") or line.startswith("*") or re.match(r"^\d+[.)]", line):
                item = re.sub(r"^[-*\d.)\s]+", "", line).strip().strip("`")
                if item:
                    collected.append(item)
                continue
            # 遇到非列表行则结束区块
            if collected:
                break
            continue
    ordered: list[str] = []
    seen: set[str] = set()
    for item in collected:
        # 允许模型少写前缀时做后缀匹配
        match = None
        if item in allowed:
            match = item
        else:
            for cand in allowed:
                if cand.endswith("/" + item) or cand.endswith(item):
                    match = cand
                    break
        if match and match not in seen:
            seen.add(match)
            ordered.append(match)
    return ordered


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
            parts.append(f"### {name}\n```\n{_read_text(path, 6000)}\n```")
    return "\n\n".join(parts) if parts else "（未找到 README / 构建文件）"


def _strip_fences(text: str) -> str:
    content = (text or "").strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:markdown|md)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    return content.strip()


def _model_text(client: Any, system: str, user: str) -> str:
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
    text = f"{body}\n\n{addition}\n" if body else addition + "\n"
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


def _extract_evidence(rel: str, source: str) -> str:
    """从源码抽取硬证据，供综合分析使用，不依赖模型记忆。"""
    imports = []
    for match in re.finditer(r"^\s*import\s+([^\s;]+)", source, re.MULTILINE):
        name = match.group(1)
        if name.startswith("com.next") or name.startswith("grails") or "springframework" in name:
            imports.append(name)
    extends = re.findall(
        r"^\s*(?:class|interface|trait)\s+(\w+)(?:\s+extends\s+([\w.]+))?(?:\s+implements\s+([\w.,\s]+))?",
        source,
        re.MULTILINE,
    )
    injections = re.findall(
        r"^\s*(?:def|@Autowired|@Inject)?\s*(?:def\s+)?(\w+(?:Service|Repository|Manager|Helper|Adapter|Factory))\b",
        source,
        re.MULTILINE,
    )
    # Grails 常见：def xxxService
    grails_inject = re.findall(r"^\s*def\s+(\w+Service)\b", source, re.MULTILINE)
    methods = re.findall(
        r"^\s*(?:public|private|protected|static|\s)*\s*(?:def|void|String|boolean|int|long|Object|Map|List|[\w.<>]+)\s+(\w+)\s*\(",
        source,
        re.MULTILINE,
    )
    lines = [f"- 文件：`{rel}`"]
    if extends:
        for item in extends[:5]:
            cls, parent, ifaces = item
            detail = cls
            if parent:
                detail += f" extends {parent}"
            if ifaces:
                detail += f" implements {ifaces.strip()}"
            lines.append(f"- 类型声明：`{detail}`")
    if imports:
        uniq = sorted(set(imports))[:20]
        lines.append("- import：" + ", ".join(f"`{item}`" for item in uniq))
    inj = sorted(set(injections + grails_inject))
    if inj:
        lines.append("- 疑似注入/协作：" + ", ".join(f"`{item}`" for item in inj[:20]))
    interesting = [m for m in methods if m not in {"if", "for", "while", "switch", "catch", "get", "set"}]
    if interesting:
        lines.append("- 方法名抽样：" + ", ".join(f"`{item}`" for item in interesting[:25]))
    return "\n".join(lines)


def _already_deep_read(report_text: str) -> set[str]:
    found = set()
    for match in re.finditer(r"^### `([^`]+)`\s*$", report_text, re.MULTILINE):
        found.add(match.group(1).strip())
    return found


def _layer_inventory(classified: dict[str, list[str]]) -> str:
    candidates = classified.get("candidates") or classified.get("deep") or []
    web_other = classified.get("web_other") or classified.get("controllers_other") or []
    lines = [
        "## 代码分层清单（已排除构建产物与常见测试/文档目录）",
        "",
        f"- 启发式候选（入口/关键 Web/服务/基础设施）：{len(candidates)}",
        f"- 其它 Web 层文件（默认可不深读）：{len(web_other)}",
        f"- Domain/实体（仅统计）：{len(classified['domain'])}",
        f"- 其它源码：{len(classified['other'])}",
        "",
        "### 启发式候选",
        *[f"- `{item}`" for item in candidates],
    ]
    if web_other:
        lines.extend(
            [
                "",
                "### 其它 Web 层文件",
                *[f"- `{item}`" for item in web_other],
            ]
        )
    if classified["domain"]:
        sample = classified["domain"][:15]
        more = len(classified["domain"]) - len(sample)
        lines.extend(
            [
                "",
                "### Domain/实体抽样",
                *[f"- `{item}`" for item in sample],
            ]
        )
        if more > 0:
            lines.append(f"- ... 另有 {more} 个实体文件未展开")
    return "\n".join(lines)


def run_pipeline(agent: Any, user_text: str) -> str:
    """
    架构分析流水线：
    1. 分层列清单，先让模型看范围；
    2. 按优先级逐个深读关键文件（每次只发一个文件）；
    3. 分多次综合：启动链、请求/业务链、依赖与风险。
    """
    root: Path = agent.root
    path = report_path(root)
    classified = classify_sources(root)
    candidates = classified.get("candidates") or classified.get("deep") or []
    # 模型还可从 web_other 里挑选；允许集合=候选+其它 Web。
    selectable = candidates + (classified.get("web_other") or classified.get("controllers_other") or [])
    if not classified["all"]:
        message = f"工作区 {root} 内未找到可分析的 *.java / *.groovy 文件。"
        agent.emit(message)
        return message

    build_ctx = _build_context(root)
    budget = max(int(getattr(agent, "max_rounds", 12) or 12) - 4, 1)

    resume = path.is_file() and "## 架构总览" in path.read_text(encoding="utf-8")
    planned_from_report: list[str] = []
    if resume:
        existing = path.read_text(encoding="utf-8")
        done = _already_deep_read(existing)
        planned_from_report = _parse_deep_read_list(existing, set(selectable) | set(classified["all"]))
        agent.emit(f"java_code：续跑架构报告，已深读 {len(done)} 个文件")
        to_read = (planned_from_report or candidates)[:budget]
    else:
        done = set()
        header = "\n".join(
            [
                f"# Java/Groovy 架构与主调用链分析：{root.name}",
                "",
                "## 分析对象",
                f"- 路径：`{root}`",
                f"- 原始任务：{user_text}",
                "- 分析模式：入口驱动（架构 / 主调用链），非全仓方法盘点",
                f"- 深读预算：最多 {budget} 个文件（`--max-rounds={getattr(agent, 'max_rounds', 12)}`）",
                "",
                "## 构建与说明摘录",
                build_ctx,
                "",
                _layer_inventory(classified),
            ]
        )
        _write_report(path, header)
        agent.emit(f"java_code：已初始化架构报告 {path.relative_to(root)}")

        # —— 步骤 1：让模型看分层清单，并选出本轮深读文件 ——
        agent.emit("java_code：把分层清单发给模型，确认架构范围并选择深读文件")
        try:
            overview = _model_text(
                agent.client,
                system=(
                    "你是 Java/Groovy 项目架构分析助手，不假设特定业务项目或框架专有类名。"
                    "根据文件清单与构建摘录，用简体中文输出：\n"
                    "1) 系统定位；2) 主要模块及职责；3) 建议追踪的 2～4 条主调用链；"
                    "4) 哪些目录可先忽略。\n"
                    "然后必须输出一个深读清单，格式严格如下（路径必须来自用户清单，按重要性排序，数量不超过预算）：\n"
                    "DEEP_READ:\n"
                    "- relative/path/One.groovy\n"
                    "- relative/path/Two.java\n"
                    "不要编造未列出的文件；不要输出方法表。"
                ),
                user=(
                    f"工作区：{root}\n任务：{user_text}\n深读预算：{budget}\n\n"
                    f"构建摘录：\n{clip(build_ctx, 5000)}\n\n"
                    f"{_layer_inventory(classified)}\n\n"
                    "也可从「其它 Web 层文件」中挑选真正关键的入口；"
                    "Domain/实体默认不要列入 DEEP_READ。"
                ),
            )
        except Exception as exc:
            overview = f"（架构总览草稿失败：{type(exc).__name__}: {exc}）"
            agent.emit(f"java_code：架构总览调用失败：{exc}")
        overview = _strip_fences(overview)
        picked = _parse_deep_read_list(overview, set(selectable) | set(classified["all"]))
        if picked:
            to_read = picked[:budget]
            agent.emit(f"java_code：模型选定深读 {len(to_read)} 个文件")
        else:
            to_read = candidates[:budget]
            agent.emit(
                f"java_code：未能解析模型深读清单，回退启发式前 {len(to_read)} 个候选"
            )
        _append_report(path, "## 架构总览\n\n" + overview)
        _append_report(
            path,
            "## 本轮深读计划\n\nDEEP_READ:\n"
            + "\n".join(f"- `{item}`" for item in to_read),
        )
        _append_report(path, "## 核心文件要点")

    report_now = path.read_text(encoding="utf-8")
    if "## 核心文件要点" not in report_now:
        _append_report(path, "## 核心文件要点")
        done = _already_deep_read(path.read_text(encoding="utf-8"))

    pending = [item for item in to_read if item not in done]
    evidence_blocks: list[str] = []
    # 续跑时也收集已有章节对应文件的证据，便于综合。
    for rel in to_read:
        abs_path = root / rel
        if abs_path.is_file():
            evidence_blocks.append(_extract_evidence(rel, _read_text(abs_path)))

    file_system = (
        "你是 Grails/Java/Groovy 架构分析员。只分析用户给出的这一个源码文件，"
        "目标是支撑后续主调用链梳理，不是写完整方法盘点。"
        "用简体中文输出，严格使用以下结构，不要用代码围栏包裹整段：\n\n"
        "### `<相对路径>`\n"
        "- 模块角色：<在整体架构中的位置>\n"
        "- 类型：`包.类型`\n"
        "- 关键职责：...\n"
        "- 对外入口：<主要 public/action 方法及行号>\n"
        "- 下游协作：<调用的服务/组件/框架点，需有源码依据>\n"
        "- 对主链路的意义：<启动 / 鉴权 / 请求处理 / 工作流 / 沙箱 等>\n"
        "- 风险或动态点：<可选>\n\n"
        "规则：行号来自左侧行号；禁止编造未出现的调用；不要分析其它文件。"
    )

    for index, rel in enumerate(pending, start=1):
        abs_path = root / rel
        agent.emit(f"java_code：[{index}/{len(pending)}] 深读 `{rel}`")
        raw = _read_text(abs_path)
        numbered = _numbered(raw if len(raw) <= _SOURCE_CHARS else raw[:_SOURCE_CHARS])
        note = f"\n（源码过长，已截断到 {_SOURCE_CHARS} 字符）\n" if len(raw) > _SOURCE_CHARS else ""
        try:
            section = _model_text(
                agent.client,
                system=file_system,
                user=(
                    f"请分析下面这一个文件，输出架构要点小节。\n\n"
                    f"相对路径：`{rel}`\n{note}\n"
                    f"带行号源码：\n{numbered}"
                ),
            )
        except Exception as exc:
            section = (
                f"### `{rel}`\n"
                f"- 模块角色：分析失败（`{type(exc).__name__}: {exc}`）\n"
                f"- 类型：未确认\n"
                f"- 关键职责：未确认\n"
                f"- 对外入口：未确认\n"
                f"- 下游协作：未确认\n"
                f"- 对主链路的意义：未确认"
            )
            agent.emit(f"java_code：`{rel}` 深读失败：{exc}")
        section = _strip_fences(section)
        if f"### `{rel}`" not in section and not section.lstrip().startswith("### "):
            section = f"### `{rel}`\n\n{section}"
        evidence = _extract_evidence(rel, raw)
        section = section.rstrip() + "\n\n#### 源码证据摘要\n" + evidence
        _append_report(path, section)
        _sync_to_runtime(root)
        agent.emit(f"java_code：已追加 `{rel}` 的架构要点")

    report_full = path.read_text(encoding="utf-8")
    done_now = _already_deep_read(report_full)
    unread_in_plan = [item for item in to_read if item not in done_now]
    unread_priority = [item for item in candidates if item not in done_now and item not in to_read]
    if unread_in_plan:
        synced = _sync_to_runtime(root)
        rel_report = path.relative_to(root).as_posix()
        summary = (
            f"java_code 深读进行中。\n"
            f"- 报告：`{rel_report}`\n"
            f"- 已深读：{len(done_now)} / 计划 {len(to_read)}（启发式候选 {len(candidates)}）\n"
            f"- 分析对象：`{root}`"
        )
        if synced is not None:
            agent.emit(f"java_code：已同步到 {synced}")
        agent.history.append({"role": "user", "content": user_text})
        agent.history.append({"role": "assistant", "content": summary})
        return summary

    if "## 主调用链" in report_full and "## 关键依赖" in report_full:
        agent.emit("java_code：报告已含主调用链与依赖，跳过综合")
        synced = _sync_to_runtime(root)
        rel_report = path.relative_to(root).as_posix()
        summary = (
            f"java_code 架构分析已完成（综合章节已存在）。\n"
            f"- 报告：`{rel_report}`\n"
            f"- 深读文件：{len(done_now)}\n"
            f"- 分析对象：`{root}`"
        )
        agent.history.append({"role": "user", "content": user_text})
        agent.history.append({"role": "assistant", "content": summary})
        return summary

    notes = _section_after(report_full, "## 核心文件要点")
    overview = _section_between(report_full, "## 架构总览", "## 核心文件要点")
    evidence_text = "\n\n".join(evidence_blocks)
    synthesis_base = (
        f"工作区：{root}\n任务：{user_text}\n\n"
        f"## 架构总览\n{clip(overview, 8000)}\n\n"
        f"## 核心文件要点\n{clip(notes, _SYNTHESIS_CHARS // 2)}\n\n"
        f"## 源码证据汇总\n{clip(evidence_text, _SYNTHESIS_CHARS // 2)}"
    )

    # —— 步骤 3a：主调用链 ——
    agent.emit("java_code：综合分析主调用链")
    try:
        chains = _model_text(
            agent.client,
            system=(
                "你是架构师。基于已提供的架构总览、核心文件要点和源码证据，"
                "用简体中文写出「主调用链」，不要重复粘贴要点全文，不要编造未出现的类/方法。"
                "严格使用：\n\n"
                "## 主调用链\n\n"
                "### 1. 启动链\n"
                "1. `文件:行号` — `类型.方法`：...\n\n"
                "### 2. 登录/鉴权链\n"
                "1. ...\n\n"
                "### 3. 典型业务请求链（Controller → Service → Domain/组件）\n"
                "1. ...\n\n"
                "### 4. 工作流或组件脚本链（若证据不足标明未知）\n"
                "1. ...\n"
            ),
            user=synthesis_base + "\n\n请输出主调用链。",
        )
    except Exception as exc:
        chains = f"## 主调用链\n\n综合失败：`{type(exc).__name__}: {exc}`"
        agent.emit(f"java_code：主调用链综合失败：{exc}")
    chains = _strip_fences(chains)
    if "## 主调用链" not in chains:
        chains = "## 主调用链\n\n" + chains
    else:
        chains = chains[chains.index("## 主调用链") :].strip()
    _append_report(path, chains)
    _sync_to_runtime(root)

    # —— 步骤 3b：依赖与风险 ——
    agent.emit("java_code：综合分析关键依赖与风险")
    try:
        deps = _model_text(
            agent.client,
            system=(
                "你是架构师。基于架构总览、核心文件要点、源码证据和主调用链，"
                "用简体中文输出依赖与风险。只写有证据的关系；区分源码直接引用、框架注入、构建依赖。"
                "严格使用：\n\n"
                "## 关键依赖\n"
                "| 来源 | 关系 | 目标 | 证据 |\n"
                "|---|---|---|---|\n\n"
                "## 模块职责摘要\n"
                "- `模块/目录`：...\n\n"
                "## 未知与风险\n"
                "- ...\n"
            ),
            user=(
                synthesis_base
                + "\n\n## 主调用链（刚生成）\n"
                + clip(chains, 12000)
                + "\n\n请输出关键依赖、模块职责摘要、未知与风险。"
            ),
        )
    except Exception as exc:
        deps = (
            "## 关键依赖\n\n"
            f"综合失败：`{type(exc).__name__}: {exc}`\n\n"
            "## 模块职责摘要\n\n（未完成）\n\n"
            "## 未知与风险\n\n"
            f"- 综合分析失败：{exc}"
        )
        agent.emit(f"java_code：依赖综合失败：{exc}")
    deps = _strip_fences(deps)
    for marker in ("## 关键依赖", "## 模块职责摘要"):
        if marker in deps:
            deps = deps[deps.index(marker) :].strip()
            break
    _append_report(path, deps)

    if unread_priority:
        _append_report(
            path,
            "## 未深读但相关的候选\n\n"
            + "\n".join(f"- `{item}`" for item in unread_priority[:40])
            + (
                f"\n- ... 另有 {len(unread_priority) - 40} 个"
                if len(unread_priority) > 40
                else ""
            )
            + "\n\n增大 `--max-rounds` 后重跑可继续深读这些文件。",
        )

    synced = _sync_to_runtime(root)
    rel_report = path.relative_to(root).as_posix()
    agent.emit(f"java_code：架构分析完成，报告 {rel_report}")
    if synced is not None:
        agent.emit(f"java_code：已同步到 {synced}")

    summary = (
        f"java_code 架构与主调用链分析完成。\n"
        f"- 报告：`{rel_report}`\n"
        f"- 深读文件：{len(done_now)} / 计划 {len(to_read)}（启发式候选 {len(candidates)}，domain {len(classified['domain'])} 仅统计）\n"
        f"- 分析对象：`{root}`"
    )
    agent.history.append({"role": "user", "content": user_text})
    agent.history.append({"role": "assistant", "content": summary})
    return summary


def _section_after(text: str, heading: str) -> str:
    if heading not in text:
        return ""
    return text.split(heading, 1)[1].strip()


def _section_between(text: str, start: str, end: str) -> str:
    if start not in text:
        return ""
    rest = text.split(start, 1)[1]
    if end in rest:
        rest = rest.split(end, 1)[0]
    return rest.strip()
