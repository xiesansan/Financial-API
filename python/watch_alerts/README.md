# 自选股与持仓预警服务 · 首版

在本机运行的个人后端，支持沪深 A 股、一个人民币普通现金账户和一位飞书单聊接收人，也可切换到钉钉。所有外部连接默认关闭。服务不会下单，不会自动读取个人券商持仓。账户数据来自你确认的记录，自选名单在本机维护。

## 从 Portal 启动

在 Windows PowerShell 中进入仓库根目录，使用 Python 3.10 或更高版本。

```powershell
Set-Location D:\code\mine\Financial-API
py start.py
```

浏览器自动打开本机工作台，保持启动窗口运行。Windows 上默认浏览器 5 秒内没有加载工作台时，会尝试新开 Edge 窗口。也可直接从启动窗口复制以 `http://127.0.0.1:8765/#` 开头的完整链接到浏览器。必须保留 `#` 后的内容，链接含本机管理权限，请勿分享。仅手动打开时可运行 `py start.py --no-browser`。关闭浏览器仍会继续监控，按启动窗口中的 `Ctrl+C` 停止。

在同一个 Windows 桌面关闭了浏览器后，重新执行 `py start.py` 可以让已运行的服务再次打开页面，沿用当前会话。同一端口只允许一个服务。若提示端口被占用，请检查旧版启动窗口，按 Ctrl+C 停止旧版后再启动。使用 `--no-browser` 的服务请通过它的启动窗口获取完整链接。

1. 打开“服务配置”，输入同花顺 API Key，打开对应开关。DeepSeek 和飞书都可稍后单独开启。检查每日调用数上限、每月模型预算及消息接收人后，点击“保存并应用”。服务会自动重载。开启开关只代表允许访问，授权结果要看实际采集状态。
2. 打开“自选监控”添加股票，设置名称、行业、关键词及可选价位。使用“走势分析”选择标的和分析重点。使用模型可能产生费用。
3. 打开“持仓管理”录入现金与完整持仓或导入 CSV，核实预览后确认，按需设置仓位限制。在“预警记录”查看本机记录与飞书受理状态。

Portal 自动生成本机请求令牌，无需手动配置环境变量。Windows 下配置保存在 `%LOCALAPPDATA%\watch-alerts\settings.sqlite3`，通过当前用户的 Windows DPAPI 加密。其他系统使用用户配置目录下的权限受限文件，未加密。Portal 设置优先于进程环境中的同名变量，已有密钥不回显，留空保留旧值。仅在当前服务进程内注入环境变量。账本另存于仓库下 `python/data/watch-alerts.sqlite3`，沿用既有数据。更换账本可用 `--db` 指定绝对路径，Portal 配置仍由本机用户共享。

## 接入飞书自建应用机器人

1. 在[飞书开发者后台](https://open.feishu.cn/app)为自建应用添加机器人，开通[以应用的身份发消息](https://open.feishu.cn/document/server-docs/im-v1/message/create)权限 `im:message:send_as_bot`。确认可用范围包含自己，创建版本并发布，按组织要求完成审批。
2. 在本机 Portal 的“服务配置 → 飞书自建应用”中，粘贴 App ID 或应用事件页链接。从“凭证与基础信息”复制 App Secret，仅填到本机。按[获取 Open ID](https://open.feishu.cn/document/faq/trouble-shooting/how-to-obtain-openid)选择同一个应用，填写自己以 `ou_` 开头的 Open ID。先核对接收人，启用后新预警会发到该账号。
3. 打开飞书推送并点“保存并应用”。重载后可点“发送测试消息”，确认后只排队一条不含股票或持仓数据的连接提示。在“预警记录”核对状态。已受理表示飞书返回了消息 ID，实际送达请在飞书单聊中确认。失败时可检查运行状态中的错误码、应用权限、发布范围和 Open ID。
4. 仅收预警、简报和持仓提醒无需事件订阅或额外安装包。若要向机器人发指令，用启动服务的 Python 运行 `py -m pip install lark-oapi` 后重启，在 Portal 勾选接收单聊指令并保存。保持服务在线，在飞书后台“事件与回调”选择[长连接](https://open.feishu.cn/document/ukTMukTMukTM/uYDNxYjL2QTM24iN0EjN/event-subscription-configure-)，订阅“接收消息”事件 `im.message.receive_v1`，开通 `im:message.p2p_msg:readonly` 权限后重新发布。给机器人单聊发送“状态”验证。仅处理配置用户发给本应用的文本单聊。

飞书与钉钉只能启用一个。切换平台、应用或接收人时，旧目标的待发消息及未处理指令会过期。升级前无法确认接收人的历史队列也不会转发。钉钉入口保留在“其他接收方式”，仅接收钉钉指令需另装 `dingtalk-stream`。

下面的命令行模式供单独调试，与 Portal 任选一种启动。直接运行 `python -m watch_alerts` 不读取 Portal 保存的独立配置。

## 命令行试用

从仓库根进入 `python/`。本模块可在 Python 3.10 及以上从源码运行，复用本仓库 `marketdb.credentials`，无需安装完整研究环境。下列示例为 Windows PowerShell，其他环境可把 `py` 换成 Python 解释器路径。

```powershell
Set-Location python
py -X utf8 -m watch_alerts demo
py -X utf8 -m unittest discover -s tests -p "test_watch*.py"
```

`demo` 在内存中使用虚构数据，展示持仓变化、机会、风险和新闻四类消息。不会写入正式账本，也不会联络外部服务。

本机常驻服务使用回环地址和 Bearer 认证。PowerShell 窗口 A 生成临时随机令牌，启动服务。打开第二个继承同一环境的 PowerShell 窗口作为客户端。也可以自行把同一随机令牌通过本机密钥管理工具注入两个终端。勿将令牌写入脚本或发送给他人。

```powershell
$env:WATCH_TOKEN = py -c "import secrets; print(secrets.token_urlsafe(32))"
Start-Process powershell.exe -WorkingDirectory (Get-Location).Path
py -X utf8 -m watch_alerts serve
```

窗口 B 在 `python/` 下执行下列示例，所有请求发往本机。若要试录虚构持仓，请在窗口 A 启动时加 `--db data/practice.sqlite3`，与正式账本隔离。

```powershell
function Invoke-WatchCommand([hashtable]$Request) {
    $json = ConvertTo-Json -InputObject $Request -Depth 8 -Compress
    Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/command' -Headers @{
        Authorization = "Bearer $env:WATCH_TOKEN"
    } -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($json))
}
Invoke-WatchCommand @{action='status'}
Invoke-WatchCommand @{action='watch'; symbol='600519.SH'; name='贵州茅台'; sector='白酒'; keywords=@('白酒行业','消费税')}
Invoke-WatchCommand @{action='list'}
Invoke-WatchCommand @{action='analyze'; symbol='600519.SH'; focus='风险'}
Invoke-WatchCommand @{action='alerts'}
```

`Ctrl+C` 停止服务。默认数据库为启动目录下的 `data/watch-alerts.sqlite3`。只运行一个调度实例。保管好整个数据目录，它包含未加密的持仓、消息、流水和 SQLite 辅助文件。不要提交、同步或分享。切换接收人时使用独立数据库，避免发送旧队列。

## 记账与风险设置

以下是假设数字，适用于练习库。金额输入以元为单位，最多两位小数。数量以股为单位。**JSON 返回的价格、余额、市值和成本总额为整数分**，`average_cost_yuan` 为元，`weight_pct` 为百分数。限制比例输入 20 表示 20%，存储及返回的 `limits` 比例按基点计，2000 表示 20%。每次预览核对 `before` 和 `after` 后再单独执行确认。

```powershell
Invoke-WatchCommand @{action='limits'; stock_pct=20; sector_pct=35; cash_pct=10; max_add=3000}
$preview = Invoke-WatchCommand @{
    action='preview'; ref='opening-01'; kind='snapshot'; complete=$true; cash=82000
    positions=@(@{symbol='600519.SH'; shares=10; cost=1800})
}
$preview | ConvertTo-Json -Depth 8
```

```powershell
Invoke-WatchCommand @{action='confirm'; token=$preview.token}
Invoke-WatchCommand @{action='portfolio'; symbol='600519.SH'}
```

- 预览编号有效期 5 分钟，账本版本变化即失效，`ref` 使用唯一成交编号或对账编号。纯试算只做预览。快照为完整余额，重置快照后累计已实现损益。缺少原有持仓时须核实清仓并显式传 `allow_closed=true`。不要将同一成交用不同编号反复录入。
- 导入 CSV 时将 `positions` 替换为 `csv=(Get-Content -Raw -Encoding UTF8 .\data\positions.csv)`，表头严格为 `symbol,shares,cost`，例行数据为 `600519.SH,10,1800.00`。成本可空。仅支持全部现金均可用、不含融资或其他资产的账户。
- 成交流水使用 `action='preview'; kind='buy'` 或 `'sell'`，另传 `ref,symbol,shares,price,fee`。记录实际成交，不记录待成交委托。出入金用 `deposit` 或 `withdraw`，另传 `ref,amount`。通过 `ledger` 查询最近 50 条流水。
- 每天在本机核对实际余额与股数。一致时预览 `kind='reconcile'; verified=$true` 并确认；有差异时补记或重新导入快照。系统不会发现未录入的外部成交。成本按移动加权法计算，费用计入成本或卖出净收入，除权分红后需人工对账。
- 每只股票调用 `watch` 设置行业、关联词及可选的 `risk` 风险价、`target` 观察价。省略字段保留旧值，价格传 null 可清除。移除自选用 `remove=$true`，同时清除对应自选配置，未清仓仍监控行情。持仓过期、报价不全或未设置限制时暂停精确额度估算。
- 也支持从标准输入执行单条 JSON 命令，例如 `'{"action":"status"}' | py -X utf8 -m watch_alerts command`。此入口适用于本机离线维护，提醒标为 `local`，不会外发。常驻时优先使用 HTTP。

## 分别启用外部接入

在启动服务的终端设置下列开关，重启后生效。请通过服务账户的安全环境注入凭据。启用前核实接收目标、数据处理权限和计费规则。所有测试使用模拟响应。

| 环境变量 | 用途与发送范围 |
| --- | --- |
| `WATCH_LIVE=1` | 向 `fuyao.aicubes.cn` 查询监控代码、日期和资讯，复用 `HITHINK_FINANCE_API_KEY` 或用户级凭据文件。CLI OAuth 登录态不直接用于本服务 |
| `WATCH_DAILY_CALLS` | 本服务每日同花顺请求上限，默认 10000，可设 1～10000，保留已保存的较低值。上海自然日计数，包含发出后失败的请求 |
| `WATCH_QPS` | 同花顺滚动 1 秒请求上限，默认 5，可设 1～5。等待时不占用数据库事务 |
| `WATCH_AI=1`、`DEEPSEEK_API_KEY` | 显式 `analyze` 且 `ai=true` 或单聊「解读」才将公开标的、指标、资讯标题和分析重点发给 `api.deepseek.com` 的 `deepseek-flash`。不发送个人持仓、成本、股数和自定义价位 |
| `WATCH_AI_BRIEF=1` | 另外开启盘前盘后自动模型解读，需已开启取数和 AI。一次合并至多 10 只股票的公开信息，模型可从中推断关注名单 |
| `WATCH_MONTHLY_YUAN` | 默认 10 元，按输入 2 元、输出 8 元每百万 token 估算和预占，异常时可能保留预占。以[供应商账单与实际定价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)为准 |
| `WATCH_FEISHU=1` | 启用飞书主动单聊。配置 `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_OPEN_ID`。通过 `open.feishu.cn` 发送价格、预警、仓位风险、简报和指令回复 |
| `WATCH_FEISHU_STREAM=1` | 需同时启用飞书推送、安装 `lark-oapi` 并按上文配置长连接和事件订阅 |
| `WATCH_DING=1` | 启用钉钉企业内部应用机器人主动单聊。另配 `DING_APP_KEY`、`DING_APP_SECRET`、`DING_ROBOT_CODE`、`DING_USER_ID`。向 `api.dingtalk.com` 指定用户发送价格、提醒、仓位风险、简报和回复。离线历史不补发 |
| `WATCH_STREAM=1` | 还需 `WATCH_DING=1` 和 `DING_CORP_ID`，应用启用 [Stream 接收](https://opensource.dingtalk.com/developerpedia/docs/learn/bot/appbot/receive/)。仅接收指定组织、机器人和用户的文本单聊。使用同一解释器安装可选依赖 `py -m pip install dingtalk-stream` |

## 飞书和钉钉单聊指令

| 用途 | 发给机器人的消息 |
| --- | --- |
| 加入自选，可选填风险价 | `关注贵州茅台`、`关注 贵州茅台 1300` |
| 临时查询，不加入自选 | `分析 宁德时代`、`解读 比亚迪 海外` |
| 预览成交记账，依次填写股数、成交价和可选手续费 | `已买 贵州茅台 100 1000 5`、`已卖 贵州茅台 100 1100 5` |
| 核对账本和确认预览 | `持仓`、`对账`、`确认 编号` |
| 查看运行情况 | `状态`、`费用`、`帮助` |

股票名和指令之间可以不加空格，其他参数用空格分隔。完整代码如 `600519.SH` 仍然可用。优先匹配本地自选和持仓中已记录的名称。开启同花顺取数后，未命中的名称会通过[同花顺标的检索](../../docs/api/meta/tickers-search.md)查询沪深 A 股，计入请求额度，同一查询按 15 分钟窗口缓存。只将股票名作为检索关键词，不提交成交数量、价格或费用。

关注、分析和解读支持唯一匹配的简称。若 `分析 平安` 返回多个候选，请改发 `分析 中国平安` 或 `分析 平安银行`。分析重点可选综合、趋势、风险或海外。直接发送 `分析 宁德时代` 即可查看当天，也可写成 `分析 宁德时代 当天`。

单聊、工作台和本机 `analyze` 按上海时间展示当天的行情和资讯。开启取数后，临时查询会按需获取个股、指数快照以及个股新闻和公告首页，不会加入自选或触发预警。回复标明快照时间，按可用字段展示涨跌幅、今开、日内高低、振幅、成交量额和同分钟相对上证指数的表现。快照时间是上游批次时间，不代表逐笔成交时间。

盘前和休市日不借用昨天的价格。盘中超过 3 分钟的快照会标明延迟，收盘后若只有盘中数据会明确提示。新闻按发布时间、公告按公告日期筛选，日期缺失或不属于当日的内容不用于当日分析、简报和新消息预警。日线仍用于计算预警参考价。当天没有有效行情和资讯时跳过模型解读。

记账请用完整股票名称或代码。开启取数时，按名称记账会再用同花顺检索结果核对本地名称。核对预览中的名称、代码和成交明细后，在 5 分钟内回复 `确认 编号`。输入成交即向当前消息平台提供相应明细，如需保密请用本机接口。

## 限流与缓存

在 Portal 的「服务配置」调整每秒和每日上限。这里的 5 次/秒和 10,000 次/日是应用保护上限，账户权益以同花顺后台为准。定时采集与临时分析使用同一账本的 SQLite 计数，应用重启不清零。其他客户端、脚本或不同账本无法共享计数，若共用账号请预留余量。收到秒限流暂停 30 秒，日限流或本地日额度用尽时停止新请求，上海时间次日恢复。已有缓存仍可读。

相同凭据、路径、查询参数和时间段的并发请求合并，失败不缓存。个股与指数快照按分钟切换，快讯与公告 5 分钟，个股新闻 10 分钟，批量历史 15 分钟，日历 30 分钟。到下一个时间段会重新取数。轮询间隔独立于缓存时长。日线另按交易日与收盘前后阶段保存在本机，重叠批次只请求缺少的股票。

相同分析重点、市场证据和模型的成功解读复用 10 分钟。个人仓位建议每次本地重算。Portal 右侧展示本次进程的内存缓存命中与并发合并次数，未计入直接读账本的次数。保存配置后重载会清空内存缓存，账本、历史采集记录和调用计数保留。

## 运行边界

- 按交易日历在连续竞价时段每分钟各取一批个股和指数。盘中公告、A 股快讯每 5 分钟，个股新闻每 10 分钟，港美股快讯每 30 分钟。盘外个股资讯每 2 小时，快讯每 30 分钟。08:45 与 15:30 生成简报，系统需保持运行。新闻首轮建库静默，仅检查最新一页，密集发布或断线可能漏报。
- 风险线首次有效命中即提醒，反弹超过 0.5% 后重新布防。机会观察需连续两个分钟采样达到观察价且有成交推进，未设时尝试使用前 20 日最高价上浮 0.5%，需前复权参考价对齐。快照无法还原分钟内波动。模型输出只检查结构和引用序号，事实须核对原文。
- `status` 查看每个来源的最近检查状态，`alerts` 查看最近 50 条提醒及平台受理结果。日限额后当天停止请求。消息超时记为 `unknown`，不盲目重发。受理不保证手机送达。
- 当前按公司名称和用户关键词匹配快讯，可覆盖部分社会、政策和海外事件，关键词命中不证明真实关联。尚未接入独立社会新闻源、海外实时价格或自动券商同步。完整规划见[系统设计](../../docs/watchlist-alerts-design.md)。
