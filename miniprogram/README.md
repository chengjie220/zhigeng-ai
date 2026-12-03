# 知更AI · 校园机会雷达（微信小程序）

把网站版（`../zhigeng-ai`）的校园通知做成手机上的小程序：搜、筛、按期看、加待办、问一句话，外加农历与节日。

## 为什么是云数据库，不是直连网站接口

网站后端挂在 `zhigeng-ai.app.workbuddy.host`，前面有访问码网关：不带 `?sharecode=` 直接请求
`/api/v1/stats` 会返回 **403**。小程序无法携带这个访问凭证，所以通知数据单独存放在本小程序自己的
云数据库里，由同步脚本写入、小程序端只读。

## 数据

云数据库表 `notices`（PostgreSQL），开启了 RLS：

| 操作 | 角色 | 说明 |
|---|---|---|
| SELECT | anon, authenticated | 小程序读通知；策略 `notices_read_all` 允许全部 |
| INSERT | anon, authenticated | 只给同步脚本用；策略 `notices_sync_insert`，按 `notice_no` 唯一约束防重 |
| UPDATE / DELETE | — | **没有授予**，任何客户端都改不了、删不了已有通知 |

字段：`notice_no`（源站 id，唯一）、`title`、`category`、`source_name`、`published_at`、
`deadline_date`、`deadline_time`、`summary`、`body_text`（**通知全文**）、`audience`（text[]）、
`original_url`。

当前数据量：90 条，正文合计约 8.1 万字（最长一条 3656 字）。

## 目录

```
app.js / app.json / app.wxss     入口、页面注册、全局样式
pages/index/                     机会：搜索、动态分类条、类别关注、最新/快截止、已截止沉底、分页
pages/detail/                    详情：截止状态、适合人群、全文、收藏、加入待办、复制原文
pages/calendar/                  本周日历：周一到周日 + 农历/节日/节气 + 我的待办
pages/ask/                       问知更：检索云库后交给模型回答，带引用卡片
pages/todo/                      待办编辑：标题、日期、时间、提醒档位、备注
pages/about/                     我的：统计、待办、收藏、数据说明、边界
utils/cloud.js                   云客户端（endpoint + publishableKey，只初始化一次）
utils/notice-repo.js             所有通知查询，页面不直接碰 cloud.database
utils/todos.js                   待办读写、提醒时刻计算、写入手机日历
utils/ask.js                     问答的检索与提示词组装
utils/festivals.js               农历与二十四节气（lunar-javascript）
utils/format.js                  日期切分与截止状态
utils/category-prefs.js          类别分组与「我关注的」本地偏好
utils/favorites.js               收藏（仅本机存储）
scripts/import-fulltext.js       把全文写回云库（一次性的数据修复工具）
scripts/sync-notices.js          从线上接口同步新通知（只新增，不覆盖）
scripts/process-source-requests.js 处理小程序里提交的「添加其他网站」申请
scripts/make-icon.py             生成小程序头像（几何绘制 + 4 倍超采样，无外部依赖）
assets/logo/app-icon-*.png       头像产物：1024 / 512 / 192 / 144，浅底版带 -light
```

## 小程序头像

`assets/logo/` 下的图由 `python scripts/make-icon.py` 生成，不依赖绘图模型：
主题绿 `#2e7d60` 打底，三圈同心环 + 右上扫描扇形 + 外环上一颗琥珀色机会点。

- 上传用 `app-icon-144.png`（微信建议 144×144，12 KB）
- 需要更清晰时用 `app-icon-1024.png`
- `app-icon-light-*.png` 是白底绿图案的备用版

改颜色或环数改脚本里的常量重跑即可，不要手动 PS，避免几份图不一致。

## 类别：分类条由数据推导，关注的类别可自选

原先分类条写死 6 类，而库里后来出现了「讲座」（12 条）和「其他通知」（10 条），这两类在小程序里根本筛不到——这是写死类别直接导致的漏。

现在改成：

- **分类条由云端数据推导**：`fetchCategories()` 扫一遍 `category` 去重计数，按网站的十四类顺序排（组内按条数降序），未识别的新类别落到最后。新增来源后分类条自动变长，不用改代码
- **「我关注的」视图**：分类条右侧固定一个「关注 N/M」按钮，点开是贴着按钮的小浮层（不是半屏抽屉，`createSelectorQuery` 量按钮位置后定位），行按「成长机会 → 学业事务 → 公告信息 → 新发现」的顺序平铺，每类带条数；勾选即保存并切到「我关注的」视图，用 PostgREST 的 `in.(a,b)` 一次取回
- **不选 = 全部**：一个都不勾就是看全部；勾满也等于全部（不做无意义的 `in` 查询）
- 偏好存在本机 `zhigeng_focus_cats`，只存类别名，所以网站那边改名/新增类别不会把配置搞坏；读的时候会过滤掉已经不存在的类别
- 「全部」chip 永远在，是临时看所有类别的出口

边界：`fetchCategories` 用 `range(0, 999)` 扫全表，条数上千后要换成专门的聚合接口。

## 列表顺序：已截止沉底，一周后收起

首页默认「最新发布」不是简单按发布时间倒序——库里长期积着大量已过期的通知，直接倒序会让首屏看起来全是过期的。所以拆成两段查询、拼成一条列表：

| 段 | 条件 | 排序 |
|---|---|---|
| 主序列 | `deadline_date` 为空，或 `>= 今天` | 发布时间倒序 |
| 沉底区 | `deadline_date` 在 `[今天-6, 今天)`，即截止后一周内 | 截止日倒序（刚过期的在前） |
| 收起 | `deadline_date < 今天-6` | 列表不取，数据仍在库里，日历和详情照常可回看 |

- 沉底区第一条挂一条浅灰分隔带「已截止 · 超过 7 天自动收起」，让用户一眼看出分界
- 「快截止」是另一套：只取 `deadline_date >= 今天`，按截止日升序，已截止的根本不进来
- 分页时先翻完主序列，翻到底再取一次沉底区（最多 30 条），避免每页都多一次往返
- 后端 `/notices` 同规则：默认视图过滤掉截止超过一周的，`sort=published` 时把已截止的 `ORDER BY` 沉底；
  但 `deadline_status=expired` 是用户主动来找历史，这时不做隐藏

已知取舍：截止日为空的通知（如讲座、公示）归主序列按发布时间排，它们本来就没有「过期」可言。

## 提醒是怎么实现的

小程序**没有本地通知能力**，也拿不到推送通道。所以「提醒」落在手机系统日历上：

- 保存带提醒的待办时，调用 `wx.addPhoneCalendar` 写一条日程，`alarmOffset` 按档位换算
  （当天 9:00 / 提前 1 小时 / 提前 1 天）
- 日历页的「写入手机日历」可以把整周的待办与截止一次性写进去
- 到点由**系统日历**响铃，关掉微信也会响；微信自身不会推送

## 未读提示与来源订阅

微信**不允许**小程序后台主动推送：一次性订阅每授权一次只能推一条、且必须用户主动点击；长期订阅只对政务医疗等线下公共服务类目开放；推送还要在服务端用 `AppSecret` 换 `access_token`，当前环境没有 AppSecret。三条加起来，真推送这条路走不通。

所以这里做的是**本地订阅**：

- **来源默认全订**：不存「订阅了哪些」，而是存「忽略了哪些」（`zhigeng_sub_muted`，空数组即全订）。
  好处是学校以后新增来源会自动纳入，不需要用户再手动勾一遍
- **可以手动加关注词**（`zhigeng_sub_keywords`，最多 10 个）：加了词之后只统计标题或摘要命中这些词的更新，
  适合「只关心挑战杯」这类需求。因为库里只有采集到的 4 个来源，手动加一个不存在的来源名不会有内容，
  所以手动添加的对象是关键词而不是来源
- 「我的 → 订阅」里可以取消来源、增删关注词，只记在本机
- 本地存一个「上次读到的时间」，启动时用 `created_at > 上次时间` + `notIn('source_name', 忽略列表)`
  + `or(title/summary ilike 关注词)` 统计未读
- 首页顶部显示「有 N 条新通知来自你订阅的来源 / 命中你加的关注词」，同时给「机会」tab 挂角标；
  点「知道了」或下拉刷新即记为已读

边界：这不是推送，只有打开小程序时才看得到。真需要到点响铃的，用待办 + 写入手机日历。

## 数据同步

`scripts/sync-notices.js` 用 `sharecode` 换 cookie 后拉线上通知列表，按 `notice_no` 与云库比对，
只插入新的；每条新通知再取一次详情拿全文。

已配置每天 08:00 自动执行一次（WorkBuddy 定时任务，工作目录指向本目录）。

手动执行：

```bash
node scripts/sync-notices.js --dry   # 只看会新增几条
node scripts/sync-notices.js         # 真正写入
node scripts/import-fulltext.js      # 需要重灌全文时用
```

## 本地开发

```bash
npm install          # 只装 SDK 与农历库，无打包步骤
```

菜单「工具 → 构建 npm」生成 `miniprogram_npm`（已生成过；`node_modules` 变更后需重新构建）：

```bash
"D:/微信web开发者工具/cli.bat" build-npm --project "<本目录绝对路径>"
```

生成真机预览码：

```bash
"D:/微信web开发者工具/cli.bat" preview \
  --project "<本目录绝对路径>" \
  --qr-output "<本目录>/preview-qr.png" --qr-format image
```

## 发布前检查

1. **request 合法域名**：已在小程序后台添加 `https://mp-api.app.workbuddy.host`。
   `project.config.json` 里 `urlCheck: false` 只影响本地工具，真机仍然依赖后台配置。
2. **AppID**：当前为 `wxd9c10b5fe432401c`。
3. **隐私声明**：用到剪贴板与日历（仅写入），需在小程序后台的「用户隐私保护指引」里勾选对应项，
   否则这两类接口在正式版会直接失败。

## 已知边界

- 收藏与待办只存在当前手机（`wx` 本地存储），没有账号体系，换设备不同步。
- 小程序不能直接打开外站网页：「复制原文链接」把地址放进剪贴板，由用户到浏览器打开。
  （要用 `web-view` 内嵌，得把每个来源域名都配成业务域名。）
- 正文为全文，但**附件与表格**没有抽取，仍需看原文。
- 截止日期只展示原文写明的日期，没写的标「未写明截止」，不推断。
- 自动同步依赖本机定时任务，电脑长期关机期间不会更新；重新开机后下次执行会补齐。
- 分类沿用网站那套规则的结果；个别通知的分类仍以来源官网为准。
