---
name: sql_tongji
description: 按账号和接口统计 component_log 的调用次数。
when-to-use: 用户要统计客户接口调用量、按月份汇总 component_log，或核对某个账号在哪些接口上调了多少次时。
---

用 `mcp__postgres__query` 执行下面这一条只读 SQL。参数名是 `sql`。

连接固定使用 `myAgent/databases.json` 里当前选中的库，由 `mcp__postgres__query` 自己读取。这个文件不在工作区。不要 `read_file`、`list_files` 或搜索 `databases.json`，不要读环境变量或 `.env`，不要写出连接串。直接提交下面这一条 SQL。

只发送这一条 `SELECT`。工具返回里出现「查询失败」「连接失败」「已拒绝」时，把原文告诉用户，不要改 SQL 重试。`plan` 模式不能查库。

统计口径：

- 清单里每个账号加每个接口保留一行，按 `seq` 排序。没有调用也保留，`cc` 为 0。
- 时间写成 `created_date >= 开始日` 且 `created_date < 结束日`，结束日当天不计入。用户说「11月」就用该月 1 日和下月 1 日。没写年份时用当前年份，不要猜成别的年份。用户没给时间范围就先问。
- 用户点名账号时，从 `target` 里只留这些 `username`。点名的账号不在清单里就停下来说明，不要编接口。
- 接口按路径结尾匹配：`/property/evaluate` 不能算进 `/property/evaluateRent`，`/property/rent` 不能算进 `/property/rentSample`。
- 同一账号、同一接口命中多条 `server_url` 时，次数相加，地址用逗号留在同一行。
- `获取Token` 不计入。
- 用户要 Excel 时，再按 xlsx 技能把结果写成文件。列用 `seq`、`username`、`uri`、`cc`、`server_url`，并写上统计的开始日和结束日。

清单里的账号和接口不要增删，除非用户明确要求。

把 SQL 里的 `开始日`、`结束日` 换成 `YYYY-MM-DD` 后再执行。

```sql
WITH target(seq, username, uri) AS (
  VALUES
    (1,  'wys01',          '/property/evaluate'),
    (2,  'wys04',          '/property/evaluate'),
    (3,  'clnsh',          '/property/evaluate'),
    (4,  'ljnsh',          '/property/evaluate'),
    (5,  'mqls',           '/property/evaluate'),
    (6,  'mhls',           '/property/evaluate'),
    (7,  'ytls',           '/property/evaluate'),
    (8,  'swnsyh',         '/property/evaluate'),
    (9,  'fzwystest',      '/property/evaluate'),
    (10, 'zzctls',         '/property/evaluate'),
    (11, 'xhw',            '/addrSvc/avgPrice'),
    (12, 'xhw',            '/address/financialRating'),
    (13, 'xhw',            '/city/avgPrice2'),
    (14, 'xhw',            '/city/districtAvgPrice'),
    (15, 'xhw',            '/district/avgPrice'),
    (16, 'xhw',            '/district/rent'),
    (17, 'xhw',            '/property/addressEvaluate'),
    (18, 'xhw',            '/property/avgPrice'),
    (19, 'xhw',            '/property/deal'),
    (20, 'xhw',            '/property/evaluate'),
    (21, 'xhw',            '/property/facilities'),
    (22, 'xhw',            '/property/house'),
    (23, 'xhw',            '/property/rank'),
    (24, 'xhw',            '/property/rent'),
    (25, 'xhw',            '/v2/property/detail'),
    (26, 'beibuwan',       '/house/around'),
    (27, 'bjs',            '/comprehensiveQuery/houseValueInformation'),
    (28, 'gzhuihe',        '/property/addressEvaluate'),
    (29, 'gzhuihe',        '/property/house'),
    (30, 'zhengxin_test',  '/shop/rentSample'),
    (31, 'zhengxin_test',  '/shop/sellSample'),
    (32, 'zhengxin_test',  '/shop/sellEvaluate'),
    (33, 'zhengxin_test',  '/office/evaluateSell'),
    (34, 'zhengxin_test',  '/property/sellSample'),
    (35, 'zhengxin_test',  '/property/addressEvaluate'),
    (36, 'zhengxin_test',  '/property/evaluateRent'),
    (37, 'zhengxin_test',  '/property/rentSample'),
    (38, 'zhengxin_test',  '/office/rentSample'),
    (39, 'zhengxin_test',  '/office/sellSample'),
    (40, 'zhengxin_test',  '/shop/rentEvaluate'),
    (41, 'zhengxin_test',  '/office/evaluateRent')
),
stats AS (
  SELECT usr.username, api.server_url, COUNT(*) AS cc
  FROM component_log log
  JOIN login_user usr ON log.user_id = usr.id
  JOIN component comp ON log.component_id = comp.id
  JOIN data_provider_interface api ON api.component_id = comp.id
  WHERE log.created_date >= DATE '开始日'
    AND log.created_date <  DATE '结束日'
    AND api.name <> '获取Token'
    AND usr.username IN (SELECT DISTINCT username FROM target)
  GROUP BY usr.username, api.server_url
)
SELECT
  t.seq,
  t.username,
  t.uri,
  COALESCE(SUM(s.cc), 0) AS cc,
  COALESCE(string_agg(DISTINCT s.server_url, ', ' ORDER BY s.server_url), '') AS server_url
FROM target t
LEFT JOIN stats s
  ON s.username = t.username
 AND (
      s.server_url LIKE '%' || t.uri
   OR s.server_url LIKE '%' || t.uri || '?%'
   OR s.server_url LIKE '%' || t.uri || '#%'
   OR s.server_url LIKE '%' || t.uri || '/%'
 )
GROUP BY t.seq, t.username, t.uri
ORDER BY t.seq;
```
