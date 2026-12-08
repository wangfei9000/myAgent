# OEM3 Layout 创建参考

脚本语言是 Groovy。把示例里的 FlexObject id、layoutCode、业务条件换成当前任务确认过的值。

## Pane Type 可选列表

- InnerGrid
- SearchInnerGrid（带搜索的表格）
- DataViewPanel
- DataCreatePanel
- DataEditPanel
- LightGalleryPanel
- AttachmentsUploadPanel
- AttachmentsUploadLocalPanel
- UploadOversizedFilesPanel
- UploadOversizedVideoPanel
- MapPositioningPanel
- BaiduGeolocationPanel
- ChartPanel
- SearchChartPanel
- ExcelPanel
- YunFangMapPanel
- AdvancedCommunityMapPanel
- AdvancedSearchCommunityMapPanel
- MapDataViewPanel
- MapMultipleDataPanel
- HeatMapPanel
- MultiChooseSearchInnerGridPanel
- UploadIdentityCardPanel
- ThreeCascadeEditPanel
- UploadCollateralOwnershipPanel
- WordPanel
- AdvancedExcelPanel

## Field Component

`layoutCode` 是点击列表每行后跳转到目标 Layout 的 Code。`318468` 仅作占位，必须换成当前 FlexObject id。

```groovy
{ parameters, user ->
    return _with_entity_readonly(318468) {
        return gridColumns([// === 核心链接与路由配置 ===
            showUrl   : "/flexObject/show/", // 点击表格行时的详情跳转 URL 前缀 (前端会自动拼接实体 id)
            layoutCode: "3F9007B339E14EC79E35EE0D09E41D27", // 跳转详情时携带的视图模板编号

            // === 跳转与路由进阶控制 (按需解开注释) ===
            // layoutName  : "DetailIndex", // 替代 layoutCode 的模板名称跳转方式
            // controller  : "flexObject", // 自定义跳转控制器 (默认就是 flexObject)
            // objectType  : "Entity", // 当前对象的类型元数据传递给前端
            // newPage     : true, // true 表示点击行在新窗口(Tab)中打开，默认是在当前窗口跳转
            // isAllParams : true, // 是否在点击行跳转时，将当前所有查询条件(URL Params)作为上下文拼接传递过去

            // === 表格渲染与交互控制 (按需解开注释) ===
            // columns     : [[header: "Name", field: "name"], [header: "Age", field: "age"]], // 【高阶】如果不想使用默认基于 FlexObject 的自动渲染，可传入自定义的列结构覆盖
            // buttonFields: ["status", "action"], // 指定哪些字段列渲染为 button 样式而不是普通文本
            // rowHeight   : 30, // 自定义表格每一行的高度 (默认 30px)
            // col         : 12, // 前端 Grid 的外层容器列宽样式

            // === 轮询刷新控制 (按需解开注释) ===
            // reload      : true, // 是否开启表格数据定时轮询刷新
            // reloadTime  : 5000 // 定时刷新的时间间隔 (单位: 毫秒)，如 5000 代表 5 秒
        ])
    }
}
```

## Data Component

`318468` 是 FlexObject id，必须替换。

```groovy
{ parameters, user ->
    return _with_entity_readonly(318468) {
        def dc = delegateClass()
        int page = parameters.page ? parameters.page as int : 1
        def options = [
                aliasPrefix: "object",
                fixedQuery : [userId: user.id as Long],
                max        : page > 1 ? 200 : 201,
                orderBy    : "id",
                orderDir   : "desc"
        ]
        return gridData(dc, parameters, options)
    }
}
```

按任务调整 `fixedQuery`、`orderBy`、`orderDir`。不需要按用户过滤时，去掉或改写 `fixedQuery`。

## Search Field Component

`318468` 是 FlexObject id，必须替换。

```groovy
{ parameters, user ->
    return _with_entity_readonly(318468) {
        return gridSearchSchema([// === 核心交互控制 ===
            searchButtonTitle: "Search", // 搜索按钮显示的文本 (默认为 "Search")
            searchFieldCss   : "col-lg-3", // 搜索表单每个字段外层容器的 Bootstrap 栅格类 (col-lg-3 代表一排四个框)

            // === 过滤白名单定制 (按需解开注释) ===
            // searchFields     : ["name", "status"],  // 过滤白名单：若指定，则无视元数据的 onFilter 配置，仅强制为这几个字段生成搜索输入框

            // === 默认值注入 (按需解开注释) ===
            // defaults         : [status:"Active",type:"Internal"] // 强制给搜索框填入默认值 (格式：[字段code: 默认值])
        ])
    }
}
```

## Panel Button：Condition

返回 true 显示按钮，false 隐藏。

例子 1：

```groovy
/* Example, remove this comment when using, if not used do not modify */
{ id, user ->
    def opportunity = com.next.Opportunity.findById(id)
    def status = opportunity.status.name
    if (status != '已选中' && status != '已完成' && status != '未选中')
    {
        return true
    }
    return false
}
```

例子 2：

```groovy
{ id, user ->
    if (user.username == 'admin')
    {
      return true
    }
    return false
}
```

注意：比较用户名用 `==`，不要写成单等号赋值。

## Panel Button：Component

语言是 Groovy。骨架：

```groovy
{ parameters, user ->
    def result = [message: "未执行"]
    // 这里写你的逻辑代码
    return result
}
```
