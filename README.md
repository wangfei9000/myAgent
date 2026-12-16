# Agent Runtime

工作区里的通用 Agent。模型只负责推理和提出工具调用；读文件、改文件、执行命令、加载技能、调用 MCP 和派子 Agent 都由运行时完成，并先做权限检查。

对接 OpenAI 兼容的 `/chat/completions`。不依赖 `openai` 包，标准库即可跑 HTTP 服务。浏览器通过本机的 Playwright MCP 接入，PostgreSQL 通过只读的 postgres MCP 接入。

## 启动

在项目根目录执行：

```bash
python3 server.py
```

默认监听 `http://127.0.0.1:8080`。常用参数：

```bash
python server.py --host 127.0.0.1 --port 8080 --permission default
python server.py --model deepseek-flash --base-url https://api.deepseek.com --api-key "$OPENAI_API_KEY"
python server.py --no-mcp
python server.py --root /path/to/workspace --log-model
python -m agent_runtime.cli --log-model --max-rounds 40 --skill oem3_page '先进行登录，然后点击建筑物菜单，搜索五栋大楼小区，然后打开小区详情，返回小区id'
python -m agent_runtime.cli  --model qwen3.8:27bs  --log-model --max-rounds 900 --root /Users/edy/Downloads/work/newgitee/ksanatalk-server  --skill java_code
```

| 参数 | 默认 | 作用 |
|---|---|---|
| `--host` | `127.0.0.1` | 监听地址 |
| `--port` | `8080` | 监听端口 |
| `--permission` | `default` | `plan`、`default`、`accept-edits` |
| `--model` | 见下方配置 | 模型名 |
| `--base-url` | 见下方配置 | OpenAI 兼容接口根地址 |
| `--api-key` | 见下方配置 | 接口密钥 |
| `--max-rounds` | `12` | 单次对话最多轮数 |
| `--timeout` | `300` | 单次模型请求最长等待秒数 |
| `--root` | HTTP 默认 `exports` | Agent 的工作区。命令行不传时仍是项目根目录 |
| `--no-mcp` | 关闭 | 不连接 MCP |
| `--log-model` | HTTP 开启，命令行关闭 | 把发给模型和模型返回的文字写入 myAgent 的 `logs/model.log`（不受 `--root` 影响）。网页服务用 `--no-log-model` 关闭 |

`/api/chat` 串行执行。网页上的「运行新任务」默认不带上次对话，也不继承“已经读过某文件”的状态；「继续追问」才沿用当前对话。两种模式使用同一个工作区和浏览器连接，不会删除已生成的文件或退出网站登录。命令行 REPL 仍是连续对话。启动时如果 myAgent 的 `logs/model.log` 已存在，会把它和工作区的 `screenshots/model/` 归档成带序号的上一轮记录；`--root` 只改变 Agent 工作区，模型日志始终留在 myAgent。

终端对话仍可用：

```bash
python -m agent_runtime.cli
python -m agent_runtime.cli --plan "只读看看这个项目"
python -m agent_runtime.cli --skill project_brief "这个项目在做什么"
python -m agent_runtime.cli --accept-edits "跑一条命令并记下结果"
python -m agent_runtime.cli --resume
```

`--plan` 和 `--accept-edits` 只在命令行里有，不能同时使用。HTTP 用 `--permission` 指定同一种模式。

命令行里不给任务就进入 REPL。可用命令：`/skill 名称 [任务]`、`/plan`、`/default`、`/accept-edits`、`/skills`、`/tools`、`/compact`、`/quit`。

## HTTP

打开 `http://127.0.0.1:8080` 就是工作台。左侧菜单是「任务」和「设置」。任务页先勾选技能再填写查询。右上角依次是当前模型服务 ID 和数据库源。每次运行在项目根目录的 `logs/` 下新写一份 `数字.log`，已有文件不删除、不覆盖；页面上每次运行追加一块运行日志，刷新后不再显示这些面板。服务的默认工作区是项目里的 `exports`。设置页可以改模型服务、最大轮次、权限、请求超时和数据库连接，保存后写入项目根目录的配置文件，下次启动会继续使用。

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 任务页面 `web/index.html` |
| `GET` | `/api/health` | `{"ok": true}` |
| `GET` | `/api/status` | 当前模型、权限、轮次、是否在执行 |
| `GET` | `/api/skills` | 可用技能 |
| `GET` | `/api/run` | 当前任务的过程、结果、错误和截图 |
| `POST` | `/api/chat` | 开始一个任务，立刻返回，不等模型结束 |
| `POST` | `/api/reset` | 清空当前对话。任务执行中会拒绝 |
| `GET` | `/screenshots/<文件名>` | 本次工作区 `screenshots/model/` 里的截图 |

`POST /api/chat` 的请求体：

```json
{"message": "先登录，再打开建筑物菜单", "skill": "oem3_page", "permission": "default", "max_rounds": 40}
```

`skill` 可省略。默认启动独立任务；要追问上一个任务，发送 `{"message":"把刚才的结果写成表格","follow_up":true}`。旧调用方如果需要连续对话，也需要显式传 `follow_up: true`。任务已开始时返回 202。已有任务在执行时返回 409。没有可追问的历史、缺 `message` 或请求体不是 JSON，返回 400。

浏览器操作需要 `default` 或 `accept-edits`。`plan` 不能调用 MCP。

## 模型配置

模型服务写在项目根目录的 `providers.json`，是一个数组。启动时用第一项，页面和 `--model` 按其中的 `id` 选择。命令行的 `--base-url`、`--api-key` 会覆盖选中的那一项。改完文件后刷新设置页即可，不用改代码。

| 字段 | 含义 |
|---|---|
| `id` | 选择用的名字，例如 `deepseek`、`ollama` |
| `label` | 页面上显示的名称 |
| `base_url` | 接口根地址，例如 `https://api.deepseek.com` 或 `http://127.0.0.1:11434/v1` |
| `model` | 发给接口的模型名 |
| `api_key` | 密钥。本机服务可以填任意非空字符串 |
| `context_window` | 可选，填服务端实际启用的上下文窗口（tokens），不是模型宣传的最大长度。回环地址默认按 32768 预算；远程服务未配置时保持原行为。 |

启用预算时，每轮给输出预留窗口的四分之一（最多 4096 tokens），其余用于系统提示、任务、历史和工具定义。运行时用 UTF-8 字节估算输入，不依赖模型 tokenizer；只在请求视图中折叠过时的浏览器快照，必要时缩短工具结果、成组移除更早的调用。系统提示和当前任务不会被静默截断：必要输入仍然过大时会在发送前给出提示。如果服务端明确返回实际窗口和超限 token 数，会按该反馈重新预算，最多再请求一次；断连和 502 不会触发这个重试。开启模型日志后可查看每轮实际模型名、估算输入、预算和成功请求的耗时。

数据库连接不读 `.env`，也不读 `DATABASE_URL`。

## 权限

| 模式 | 能做的事 |
|---|---|
| `plan` | 读文件、查看技能、派只读子 Agent |
| `default` | 在工作区内改文件。不能执行 Shell，也不能在 plan 下调用 MCP |
| `accept-edits` | 可以改文件，并执行单条命令 |

Shell 可用管道、重定向和 heredoc，仍禁止 `sudo`、`rm` 等危险程序。路径必须留在工作区内。`.env`、私钥、证书和 `databases.json` 不可通过工作区工具读写。覆盖或编辑已有文件之前必须先 `read_file`；文件在读取后变过，要重新读。

## 工具

模型可以调用：

- `read_file`、`list_files`、`grep_search`：读和搜索
- `write_file`、`edit_file`：写文件
- `run_shell`：仅 `accept-edits`
- `skill`：加载技能。`inline` 把正文放进当前对话，`fork` 开只读子任务执行
- `skill_create`：写成 `skills/<名称>/SKILL.md`
- `agent`：派子 Agent。`explore` 和 `plan` 只读，`general` 继承当前权限。子 Agent 不能再派子 Agent
- `mcp__服务器__工具名`：外部 MCP 工具

相同工具和相同参数连续重复 4 次会停下来。

## 技能

技能是带 frontmatter 的 `SKILL.md`。项目级放在 `skills/<名称>/`，用户级放在 `~/skills/<名称>/`。同名时项目级覆盖用户级。

命令行把全部技能的名称和说明放进系统提示。指定 `--skill` 时，再把该技能正文附在任务后面。

网页按勾选提交，避免没选的技能影响判断：

- 勾了哪些，请求里就只有这些技能的说明和正文。模型再调用没勾选的技能会被拒绝。
- 一个都不勾，系统提示不列技能清单。只按当前问题附上检索到的少量候选（最多 3 个名称和说明）。需要完整步骤时，模型再调用 `skill`，这时才提交那一个技能的正文。

当前项目里有：`project_brief`、`code_review`、`code_analysis`、`java_code`、`browser`、`shell_script`、`rag_lookup`、`oem3_page`、`oem3_layout`、`docx`、`pdf`、`xlsx`、`pg_query`、`sql_tongji`、`valuation`。各技能的用法见文末。

自定义子 Agent 放在工作区的 `agents/*.md`，或用户技能目录旁边的 `agents/*.md`。`explore`、`plan`、`general` 这三个名字保留给内置类型。

## MCP

配置读 `.mcp.json` 或 `settings.json` 里的 `mcpServers`。项目根目录和 `--root` 都会看，先读到的同名服务会被后读到的覆盖。当前仓库的 `.mcp.json` 启动本机 Playwright，以及只读的 PostgreSQL：

```json
{
  "mcpServers": {
    "playwright": {
      "command": "node",
      "args": ["node_modules/@playwright/mcp/cli.js", "--headless", "--timeout-settle", "3000"]
    },
    "postgres": {
      "command": "python3",
      "args": ["-m", "agent_runtime.postgres_mcp"]
    }
  }
}
```

`postgres` 只提供 `query`，暴露给模型的名字是 `mcp__postgres__query`。连接固定读项目根目录的 `databases.json`（`myAgent/databases.json`），用其中 `active` 指向的那一条。这个文件不在工作区里。模型不要 `read_file`、`list_files` 或搜索它，直接提交 SQL。连接串不要写进 `.mcp.json`，也不要写进对话。服务启动时不连数据库，第一次查询才连接。设置页保存数据库时写的也是这个文件。

只允许一条 `SELECT`、`WITH`、`SHOW`、`EXPLAIN`、`TABLE` 或 `VALUES`。写入语句在连库前拒绝。语句超时 20 秒，最多返回 100 行。`default` 即可调用，`plan` 不能调用 MCP，启动时也不要加 `--no-mcp`。查库步骤由 `pg_query` 技能规定。

```bash
python3 -m pip install "psycopg[binary]"
python -m agent_runtime.cli --skill pg_query "列出 public 下的表"
```

启动后日志里应出现 `MCP 已连接 postgres（1 个工具）`。

第一次没有 `node_modules/@playwright/mcp/cli.js` 时，运行时会执行 `npm install`。也可以自己安装：

```bash
npm install
```

Playwright 只把这些工具交给模型：`browser_navigate`、`browser_snapshot`、`browser_click`、`browser_type`、`browser_press_key`、`browser_wait_for`、`browser_take_screenshot`。地址变化后，运行时会等页面稳定，截图到 `screenshots/model/`，再把新快照交给下一步。

## 代码在哪

| 路径 | 内容 |
|---|---|
| `server.py` | HTTP 入口 |
| `agent_runtime/cli.py` | 命令行和 REPL |
| `agent_runtime/agent.py` | 对话循环、权限、工具表、会话 |
| `agent_runtime/model.py` | OpenAI 兼容客户端 |
| `agent_runtime/skills.py` | 发现和检索技能 |
| `agent_runtime/skill_exec.py` | 执行和创建技能 |
| `agent_runtime/subagent.py` | 子 Agent |
| `agent_runtime/workspace.py` | 工作区读写、搜索、Shell |
| `agent_runtime/mcp.py` | MCP 连接和工具路由 |
| `agent_runtime/postgres_mcp.py` | 只读 PostgreSQL MCP |
| `agent_runtime/pg.py` | 只读 SQL 校验和执行；连接读项目根目录的 `databases.json` |
| `databases.json` | 数据库列表和当前选中的库，不在工作区 |
| `agent_runtime/browser.py` | 页面稳定后截图，以及归档上一轮日志 |
| `providers.json` | 模型服务：id、显示名、接口、模型名、密钥 |
| `agent_runtime/config.py` | 常量、权限模式，以及读取 `providers.json` |
| `agent_runtime/util.py` | dotenv、frontmatter、分词、路径判断 |

会话写在工作区的 `sessions/latest.json`。命令行用 `--resume` 恢复。HTTP 启动时不恢复，但对话过程仍会覆盖这份会话文件。

需要 Python 3.10 或更新版本。要用浏览器工具时再装 Node.js。要查 PostgreSQL 时再装 `psycopg[binary]`。

## 技能怎么用

指定技能有三种方式：命令行加 `--skill 名称`，REPL 里输入 `/skill 名称 任务`，网页勾选后由请求体里的 `"skill"` 提交。命令行不指定时，系统提示仍包含全部技能，并按问题再附上少量候选。网页不勾选时不提交技能清单，只附上检索到的候选。

网页任务使用设置里保存的权限。要跑命令的技能需要 `accept-edits`。

### project_brief

用正好三句话介绍当前项目：解决什么问题、怎么启动、可以先试什么。先读 `README.md`，用户点了子目录再读那个目录里的说明。只读即可。

```bash
python -m agent_runtime.cli --plan --skill project_brief "这个项目在做什么"
```

### code_review

审查工作区里的 Python 文件，先指出会让功能出错的问题。每条写明严重程度、文件和行号、实际后果和改法。没读过的代码不评论。只读即可。

```bash
python -m agent_runtime.cli --plan --skill code_review "看一下 agent_runtime/workspace.py"
```

### code_analysis

按用户指定的代码目录梳理架构、入口、模块职责与调用链，并把完整报告写成 Markdown。分析过程只用 `list_files`、`grep_search`、`read_file` 和只读的 `agent(explore)`，不改业务源码；最后用 `write_file` 落盘，对话里只回路径和摘要。需要能写文件（`default` 或 `accept-edits`），不要用 `--plan`。

必须先明确分析对象（目录、子路径或符号）。没给目标时会先追问，不会默认分析当前工作区，也不会把 myAgent 本身当成目标（除非你明确要求）。工具只能读工作区内路径；要分析别的项目时，用 `--root` 把工作区指过去（myAgent 自带的 `skills/` 仍会加载）。

默认写入 `exports/code_analysis.md`，或 `exports/code_analysis-<主题>.md`；报告里会写明分析对象路径和带行号的证据。找 bug 用 `code_review`，三句话简介用 `project_brief`。

```bash
# 分析工作区内的某个目录
python -m agent_runtime.cli --skill code_analysis "分析 src/api 的请求入口与调用链"

# 分析别的项目：把工作区指到目标代码目录
python -m agent_runtime.cli --root /path/to/other/project --skill code_analysis "分析整体架构"
```

### browser

用 Playwright 打开网页、看页面、点击和填写表单。先打开网址，再看快照，点击和输入都用快照里的 ref。`plan` 不能用。需要本机 Playwright MCP。

```bash
python -m agent_runtime.cli --skill browser "打开 https://example.com 并说出页面标题"
```

### shell_script

把脚本先写进工作区，再用一条命令执行，并报告退出码。需要 `accept-edits`，不能用 `fork`。

```bash
python -m agent_runtime.cli --accept-edits --skill shell_script "写一个脚本，打印当前目录下的 py 文件数量"
```

### rag_lookup

只根据 `rag/docs/`、`rag2/docs/`、`rag/SIMPLE_RAG.md`、`rag2/RAG2.md` 回答。先列出文档，再搜索相关句子，回答时引用文件名。资料里没有的内容要明确说没找到。只读即可。

```bash
python -m agent_runtime.cli --plan --skill rag_lookup "小区资料里怎么写的"
```

### oem3_page

在 OEM3 上按菜单名查看或配置页面。用 `layoutCode` 区分 Layout，不要把详情页的数字 ID 当成业务地址。未明确确认前只读，不点保存。权限用 `default` 或 `accept-edits`。

```bash
python -m agent_runtime.cli --skill oem3_page "先登录，再打开建筑物菜单，搜索五栋大楼小区，返回小区 id"
```

### docx

创建、阅读或修改 Word 文档（`.docx`、`.dotx`）。新建文档写 `docx` 脚本；修改已有文档时先解包 XML，改完再打包。阅读可以用 `pandoc`。生成或改文件需要 `accept-edits`。

```bash
python -m agent_runtime.cli --accept-edits --skill docx "把 prom_community.txt 做成一份 docx"
```

### pdf

阅读、拆分、合并、旋转、加水印、填写表单或新建 PDF。用 `pypdf` 处理；填写表单时先读 `skills/pdf/FORMS.md`。生成或修改文件需要 `accept-edits`。

```bash
python -m agent_runtime.cli --accept-edits --skill pdf "抽出 report.pdf 里的文字"
```

### xlsx

创建、阅读或修改表格（`.xlsx`、`.xlsm`、`.csv`、`.tsv`）。新建和修改用 `openpyxl`，批量读写可以用 `pandas`。单元格里写公式，再用 `skills/xlsx/scripts/recalc.py` 重算。生成或修改文件需要 `accept-edits`。

```bash
python -m agent_runtime.cli --accept-edits --skill xlsx "按小区名单做一份 xlsx"
python -m agent_runtime.cli --accept-edits --log-model --max-rounds 99 --skill xlsx '查询数据库，列出前10个表名，然后生成一份 xlsx'
```

### pg_query

用一条只读 SQL 查询 PostgreSQL。模型调用 `mcp__postgres__query`。连接来自 `myAgent/databases.json` 里当前选中的库，不要在工作区查找这个文件。写入语句会在连库前拒绝。`default` 即可调用；`plan` 不能调用 MCP，也不能用 `fork`。缺少驱动时，技能会在 `accept-edits` 下安装 `psycopg[binary]`。

```bash
python -m agent_runtime.cli --skill pg_query "列出 public 下的表"
```

### sql_tongji

按账号和接口统计 `component_log` 的调用次数。模型只提交技能里那一条只读 SQL，把开始日和结束日换成具体日期。用户没给时间范围时先问，不要改 SQL 重试。连接同样来自 `myAgent/databases.json`，不要读取该文件。网页上要勾选 `sql_tongji`；提示里出现「估值」或 `/property/evaluate` 也不会改去跑 `valuation`。

### valuation

按城市、区县、地址和面积调用固定房产估值接口。只通过 `skills/valuation/scripts/evaluate.py` 请求。网页上没勾选 `valuation` 时，不把该技能发给模型，模型也不能改调它。命令行会在全部技能列表里看到它，要用时加 `--skill valuation`。

## 本地大模型（MLX + Hugging Face）

在 Apple Silicon Mac 上用 Python 3.11、Hugging Face 镜像和 `mlx-vlm` 跑本地模型，并提供 OpenAI 兼容的 `/v1` 接口，供本 Agent 对接。

### 1. 安装 Python 3.11

```bash
brew install python@3.11
```

### 2. 创建独立虚拟环境

下面以 `/Users/mac/Downloads/llama` 为例，可改成你自己的目录：

```bash
cd /Users/mac/Downloads/llama
python3.11 -m venv .venv
source .venv/bin/activate
```

之后安装与运行都在该虚拟环境中进行。

### 3. 安装 Hugging Face 工具

```bash
python -m pip install -U huggingface_hub
```

国内访问慢时，设置镜像后再下载：

```bash
export HF_ENDPOINT=https://hf-mirror.com
```

### 4. 下载模型

示例下载到 `~/Models/`（目录名可自定）：

```bash
hf download baa-ai/Qwen3.8-27B-RAM-13GB-MLX --local-dir ~/Models/Qwen3.8-27B-RAM-13GB-MLX
```

内存更紧时可用更小的量化模型，例如 `Qwen3.5-4B-MLX-8bit`（按同样方式 `hf download` 到本地）。

### 5. 安装 MLX-VLM

```bash
pip install -U mlx-vlm
```

### 6. 命令行试跑

`--model` 填本地目录名或路径（与下载位置对应）：

```bash
python -m mlx_vlm.generate \
  --model Qwen3.8-27B-RAM-13GB-MLX \
  --prompt "请详细解释 PostgreSQL 的 MVCC 原理" \
  --max-tokens 1024
```

### 7. 启动 OpenAI 兼容服务

```bash
python -m mlx_vlm.server \
  --model Qwen3.5-4B-MLX-8bit \
  --port 8080
```

浏览器或客户端访问：

```text
http://127.0.0.1:8080/v1
```

注意：本仓库的 `server.py` 默认也监听 `8080`。本机同时跑 Agent 服务和 MLX 服务时，请给其中一个换端口（例如 MLX 用 `8081`，Agent 仍用 `8080`）。

### 8. 对接本 Agent

把模型接口指到本地服务，例如：

```bash
export OPENAI_BASE_URL=http://127.0.0.1:8080/v1
export OPENAI_API_KEY=local
export OPENAI_MODEL=你的本地模型名

python3 server.py --base-url "$OPENAI_BASE_URL" --api-key "$OPENAI_API_KEY" --model "$OPENAI_MODEL"
```

或在 Web 设置页填写同一组 `base-url` / `api-key` / `model`。密钥可填任意占位值；本地服务通常不校验。
