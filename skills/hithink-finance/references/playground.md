# 在线调试与自选股取数

适用于验证连接、定位接口变更、组合行情与消息源。先确定用户要验证的是网页可达、认证可用，还是指定接口的数据覆盖。三者分别记录，不根据某一项成功推断其他项。

## 从调试页复现一个请求

1. 打开[官方 Playground](https://fuyao.aicubes.cn/playground/)，按名称或路径选接口。网页能打开只说明前端可达。默认示例可能依赖已过期的文章标识，首次认证宜改选「标的检索」。
2. 已有本机凭据时直接用 HTTPS 调同一路径。只有用户要在网页操作时才由本人在官方页面填写密钥。调试页凭据属于页面会话，刷新后可能需要重新输入。服务端复用[统一凭据来源](api-key-onboarding.md)，只把密钥放在发往 `https://fuyao.aicubes.cn` 的 `X-api-key` 请求头。禁止跟随带认证头的跳转、打印请求头或保存含密钥的截图。
3. 最小验证用 [GET /api/meta/tickers/search](api/meta/tickers-search.md)，填 `q=600519`、`asset_type=a-share`、`limit=1`。核验 HTTP 200、业务码 0 和 `data.item` 中确有 `600519.SH`。模糊检索不能默认选第一项。只汇报核验结论、请求标识、条数或异常阶段。
4. 业务接口仍失败时，用原有权限对照网页和代码的路径、参数名、空参数、时间单位与资产类别。一个检索成功仅证明该接口可用。按[通用错误处理](api.md)区分参数、授权和限额。日限额停止当日自动请求，秒限额退避，内容不存在时核对来源标识。

## 用少量请求完成自选股分析

| 任务 | 调用和核验方法 |
| --- | --- |
| 个股相对板块表现 | 先按下节说明反查行业，缓存板块代码。分别批量取[股票](api/a-share/prices.md#prices-snapshot)和[指数](api/index/a-share-index.md#prices-snapshot)快照，用 `thscodes` 传非空代码集合。核对实际返回的每个代码和采样时间，相同时间窗口的涨跌幅相减，单位为百分点。不要把批次最新时间当成每股成交时间。 |
| 多股趋势 | 用[批量历史行情](api/a-share/prices.md#prices-historical-batch)，按同一窗口、周期和复权方式分组，每次最多 10 个原始代码。检查缺组和空组，盘中计算日线指标排除未收盘日。计算 20 日涨跌需要 21 个有效收盘价。 |
| 海外及行业快讯 | [快讯](api/news/news-flash.md)按栏目共享一次抓取。首屏 `seq=0`，增量刷新取同一条最新记录的 `seq` 与 `create_time_ms`。抓取中断后用列表向前补页并按 ID 去重。需要[文章详情](api/news/article-detail.md)时，只从 `encoded_url` 最后一个路径段去掉 `.shtml` 取得 `encoded_seq`，配合 `client_type=WEB`。不可把快讯 ID、分页序号或整条链接当文章标识。 |
| 对照公司原始披露 | [分时新闻](api/news/stock-timeline-list.md)从 `offset=first` 开始，原样回传下一页游标。[公告](api/news/news-notice.md)单独从 `ctime=0` 起查，续页用 `next_ctime`，详情用该公告的 `seq`。保留原发布方和原文链接。区分报道、公告解读和原文，关键词命中只作为待核线索。 |

## 本地快照与线上接口不一致时

先查[官方入门教程](https://fuyao.aicubes.cn/ai-quickstart.md)和[目录](https://fuyao.aicubes.cn/llms.txt)，再对照[OpenAPI](https://fuyao.aicubes.cn/openapi/financial-api.openapi.json)中的目标路径、参数、`externalDocs` 与接口正文。只读取所需部分，避免在仓库保存整站副本。下面两项是 2026-12-20 对照仓库快照 `ebf0d04` 的线上核验结果。后续使用以当前接口正文为准，不能假定旧 SDK 或本地应用已支持这些参数。

- [从个股反查行业或板块](https://fuyao.aicubes.cn/docs/api-reference/a-share-index/#stock-sector-memberships)。使用 `GET /api/a-share-index/constituents/ths-index-list-by-stock?thscode=600519.SH&type=industry`。这里是单数 `thscode`，批量时也沿用单数。按 `data.item[].thscode` 匹配 `index_list`，允许为空。当前归属不能直接回填到历史回测，也不能证明公司间业务关系。
- [指定交易日区间](https://fuyao.aicubes.cn/docs/api-reference/calendar/)。使用 `GET /api/a-share/calendar/trading-days?start_date=20261214&end_date=20261218`。两个日期同时传入，按上海自然日核对闭区间。均省略时仍可查截至当天的默认窗口。检查返回日期实际覆盖，避免用自然日数量代替交易日数量。

需要交付结果时，行情数据注明「同花顺金融数据 API」和实际时间，计算指标说明口径，明确哪些步骤只核对过文档、哪些步骤已在本次任务在线核验。
