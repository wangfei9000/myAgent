---
name: valuation
description: 按城市、区县、地址和面积调用固定房产估值接口。用户明确要求出报告时，再用 communityExternalId 下载评估报告。口语、粘贴表格和 CSV 都会整理成参数后逐条请求。
when-to-use: 用户要给住宅估值、估价、查单价或总价，或给出一套或多套房屋的地址和面积，包括口头描述、粘贴的表格和 CSV。用户明确要求出评估报告或下载报告时也使用。
---

只通过本技能的 `scripts/evaluate.py` 调用估值接口。脚本按行循环请求。不要自己拼 curl，也不要换地址。

接口是 `POST https://dpi.yunfangdata.com/dpi/execute?code=CMBZPEKD4YPB8UHG`，正文为 JSON。下面三项每次都用这些值，写在脚本里。用户另给了别的值也不替换：

- accountExternalId：`358f5eb811074b81998b10561af618b2`
- houseType：`住宅`
- mode：`自动`

每条只变四项：`cityName`、`districtName`、`address`、`area`。四项都要有。脚本会按表头别名认列，城市或区县为空时，从地址开头拆出「市」和「区/县/旗」。

## 把人的输入配成参数

先整理成一行一套房。能确定的直接填，不要先追问已经写明的项。

| 用户说法 | 字段 |
|---|---|
| 城市、市、city | cityName。写成带「市」，北京写成北京市 |
| 区、县、行政区 | districtName。保留完整后缀：西城区、浦东新区、海淀区。只写了海淀时写成海淀区。浦东要写成浦东新区 |
| 地址、坐落、小区、楼栋门牌 | address。保留用户给出的完整位置，市和区留在地址里 |
| 面积、建筑面积、建面、平、㎡、平方米 | area。只留数字。100平、100㎡、100平方米都是 100 |

「估北京市西城区车公庄大街9号院，100平」配成：cityName=北京市，districtName=西城区，address=北京市西城区车公庄大街9号院，area=100。

同一条消息里有多套房（换行、分号、编号、表格多行）时，拆成多条，放进同一次输入。

某一条仍缺城市、区县、地址或面积，并且地址里拆不出来：这条不要请求。只有少数行缺字段时，其余照常估，缺的行在结果里写明缺什么。每一行都缺必填项时，先问用户，不要调用脚本。

CSV、TSV 和用 `|` 画的表格可以直接作为 `--input`。表头用中文或英文都行，脚本认城市、区县、地址、面积的常见叫法，多出来的列忽略。用户给了 CSV 或 TSV 文件路径就用该路径，不要把内容再抄一份，也不要改原文件。粘贴出来的表格，原样写进本次目录的 `valuation-input.md`。口语和已经整理好的参数写 JSON 数组。用户粘贴的是 CSV 文本时，原样写进本次目录的 `valuation-input.csv` 再作为 `--input`。

xlsx 不读。让用户另存为 csv，或把表粘贴出来。

## 调用

写任何输入文件之前，先执行一次，记下打印出的纯数字：

```
python3 -c "import time; print(int(time.time()))"
```

本次任务只用这一次。输入和结果都放在这个数字目录下。数字是 `1765786260` 时，路径就是 `1765786260/valuation-input.json`、粘贴表格时的 `1765786260/valuation-input.md`、CSV 时的 `1765786260/valuation-input.csv`、结果 `1765786260/valuation-result.csv`。把示例数字换成上面打印的那一串。不要把这些文件写到工作区根目录。续跑沿用同一个目录，不要重新取时间，也不要改输入文件。结果 CSV 和 `.progress.jsonl` 照旧保留。

输入是 CSV 或 TSV 时，脚本另外生成 `<原文件名>.priced.csv`：原列不动，最后两列是接口返回的单价、总价。没返回价格的格子留空。每次实际请求都会把请求参数和返回值打印出来，并追加到结果目录的 `valuation.log`。回复时带上 `priced=` 和 `log=` 的路径。

用户当前这句话里没有「报告」两个字时，命令不要带 `--report`。估值脚本出现 `ask_report=yes` 后，本轮禁止再调用任何工具，包括 `run_shell`。先回复估值表，最后一行只写：是否需要出评估报告？然后结束，等用户下一条消息。

只有用户最新一条消息里含有「报告」时，才沿用同一个输入、输出和目录，在原来的命令末尾加上 `--report` 再执行。不要重新取时间。`ask_report=yes` 不是用户同意。`--report` 时，估值返回 `status=OK` 且有 `communityExternalId` 的行才请求报告。`estateId` 用这个 `communityExternalId`。报告接口是 `POST https://dpi.yunfangdata.com/dpi/execute?code=9WRUL5AS6MSO7QVT`。下面三项固定：

- accountExternalId：`358f5eb811074b81998b10561af618b2`
- reportTemplate：`standard-R`
- attachmentType：`评估报告`

PDF 保存到本次结果目录的 `reports/`。估值失败或没有 `communityExternalId` 的行不请求报告。报告请求、返回的 `fileUrl` 和保存路径也写入 `valuation.log`。回复时带上 `reports=` 的路径。

工作区是项目根目录时，脚本是 `skills/valuation/scripts/evaluate.py`。工作区是 `exports` 时，脚本是 `../skills/valuation/scripts/evaluate.py`。两条都不存在就停下来说明。

`run_shell` 跑估值时只使用这一条。路径按工作区替换，目录名用刚取到的数字。这条命令不要加 `--report`。

```
python3 skills/valuation/scripts/evaluate.py --input 1765786260/valuation-input.json --output 1765786260/valuation-result.csv
```

需要 accept-edits。工具返回不能执行 Shell 时，告诉用户改用 accept-edits。不要编价格。

stdout 最后一行是 `complete=yes` 时，这批结束。出现 `next_start=数字`，或工具返回「命令超时」时，用 `--start 该数字` 再执行同一对输入和输出。超时且没有打印 `next_start` 时，读 progress 文件最后一条的 index，`--start` 用 index+1。`--start` 必须和上一次不同。退出码不是 0，或 stdout 以「失败」开头时，把原文告诉用户，不要改参数重试。

不要用 `skill` 的 fork。fork 不能跑命令。

## 回复

先读 `--output` 的 CSV，再回复。`total` 大于 30，或工具结果被截断时，以 CSV 为准，不要只摘 stdout。

用表格列出：地址、面积、状态、单价、总价、小区、建成年、说明。`status` 为 `OK` 时状态写成功，单价用 `price`，总价用 `totalPrice`。其他状态写失败，说明用 CSV 的「说明」或返回的 `text`。`SKIPPED` 写跳过。没有返回的价格留空。用户没说报告时，表格不要加报告列，回复最后一行是：是否需要出评估报告？用户说了报告并且 PDF 已下载时，再加报告列并写路径。
