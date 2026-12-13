---
name: oem3_layout
description: 在 OEM3 从零新建 Layout、Panel、Component 和 Panel Button。用浏览器按固定流程创建搜索列表类页面配置。
when-to-use: 用户要求新建 OEM3 Layout、创建 Panel、配置 Field/Data/Search 组件脚本，或给 Panel 加 Create 等按钮时。查看已有页面用 oem3_page。
---

站点是 https://oem3.yunfangdata.com。只使用以 `mcp__playwright__` 开头的浏览器工具。每次点击或输入前先 `browser_snapshot`，只用快照里的 ref。页面地址变化时，运行时会先等页面和其中的框架加载完，再截图，并把加载完成后的快照放进工具结果。用这份快照里的 ref 继续，不要为了留档再调用截图。

`plan` 模式不能调用这些工具。创建配置用 `default` 权限。

标识要分清，不能混用：

- 业务页靠 `layoutCode` 加载配置；同一 Code 就是同一 Layout。
- `/layout/show/{数字ID}` 的数字 ID 不是 layoutCode。`layoutType` 决定它是 Layout、Panel、Component 还是 Button。
- 组件脚本里的 `_with_entity_readonly(数字)` 里的数字是 FlexObject id，不是 Layout id。
- Field Component 里的 `layoutCode` 是点击表格行后跳转目标 Layout 的 Code，不是当前 Layout 自己的 Code。

用户没有明确说「确认创建」时，不点任何保存。先输出待创建清单，等确认后再动手。

## 登录

1. 打开 https://oem3.yunfangdata.com。先确定登录账号：任务原文里写了用户名和密码，`browser_type` 的 `text` 必须原样使用任务里的那两个字符串。任务没写时，用户名用 `OEM3开发`（紧连在一起共 6 个字符，`OEM3` 和 `开发` 之间绝对不要加空格，禁止写成 `OEM3 开发`），密码用 `Qwe123!@`。Territory 是房价网。
2. 页面上有 User Name、Password 和 Login 时，先 `browser_snapshot`。看到表单后必须发出工具调用，`text` 就用第 1 步确定的用户名和密码，不要改成 admin 或 admin123456。`browser_type` 和 `browser_click` 的元素参数名是 `target`，值用快照里的 ref。顺序是：向 User Name 输入用户名，向 Password 输入密码，再点 Login。登录后页头应能看到该用户名和房价网。页头不一致就停止。已经登录且页头正确时，不要重复登录。

## 创建前确认清单

用简体中文列出并等待确认，至少包含：

- Layout：Name、Title、Type、Product、Description
- 每个 Panel：Name、Pane Type、Product、Display Order
- 关联 FlexObject id（写入 Data / Search / Field 脚本）
- 行跳转目标 layoutCode（写入 Field 的 `layoutCode`，若需要）
- 需要的 Button：文字、跳转方式（本流程默认 `Component`）、TemplateName、Condition、Component 逻辑摘要

确认后按下面顺序创建。保存后立即从详情页读回新的数字 ID 和 Code，再往下一步填。

## 1. 新建 Layout

1. 打开 https://oem3.yunfangdata.com/layout/index?layoutType=Layout
2. 点 Create，进入 `/layout/create?layoutType=Layout&id=&targetId=`
3. 填写 Name、Title、Type、Product、Description，保存
4. 从详情页记下 Layout 数字 ID 和生成的 layoutCode

## 2. 在 Layout 下新建 Panel

1. 在刚建好的 Layout 详情页新建 Panel
2. 填写 Name、Type、Product、Display Order；选 Pane Type
3. 常用搜索列表选 `SearchInnerGrid`；纯表格选 `InnerGrid`。完整 Pane Type 列表见 [reference.md](reference.md)
4. 保存后记下 Panel 数字 ID

搜索列表 Panel 通常配三个组件槽位：

| 槽位 | 作用 | 关键参数 |
|------|------|----------|
| Field Component | 列渲染、行跳转 | `showUrl`、`layoutCode` |
| Data Component | 表格数据查询 | FlexObject id、`fixedQuery`、分页 |
| Search Field Component | 搜索表单 | `searchButtonTitle`、`searchFieldCss` |

Groovy 模板见 [reference.md](reference.md)。把用户确认的 FlexObject id、目标 layoutCode、过滤条件替换进模板后再粘贴保存。不要复用示例里的 ID 或 Code。

## 3. 新建 Panel Button

1. 打开创建页，地址形如 `/layout/create?layoutType=CreateLayoutPanelButton&id={PanelId}&targetId={PanelId}`，其中数字是当前 Panel ID
2. 三个选项 `Layout Code` / `Internal Link` / `Component` 选 `Component`
3. TemplateName 填按钮模板名（如 Create）；Product 不填；其余默认
4. Condition：Groovy，返回 true/false，决定是否显示。例子见 [reference.md](reference.md)
5. Component：Groovy，返回结果 map，写按钮点击逻辑。骨架见 [reference.md](reference.md)
6. 保存后记下 Button 数字 ID

## 完成后输出

用简体中文输出创建结果清单：

- Layout：Name、Title、数字 ID、layoutCode
- 每个 Panel：Name、Pane Type、数字 ID、Display Order
- 每个 Component：槽位、数字 ID、脚本要点（FlexObject id、layoutCode、fixedQuery）
- 每个 Button：文字、类型、TemplateName、数字 ID、Condition 摘要
- 建议业务访问地址：搜索列表用 `/flexObject/index?layoutCode=新Code`

不要点业务页上的保存、批量新增、价格补充、识别或生成报告。不要修改未点名的已有 Layout。查看或仿照已有页面时先用 `oem3_page` 只读，再回到本技能创建。
