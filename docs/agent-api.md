# New API Manager 完整 API 与 agent 操作参考

把本文件全文发给 agent 即可使用。服务地址、认证方法、全部 API、字段模型、调用示例和操作规则都在本文中，调用示例可直接执行。
按用户明确请求或既定自动化规则执行操作；查询任务使用查询接口，变更/启动任务使用对应操作接口。

## 服务与认证

| 项目 | 值 |
|---|---|
| 公网HTTPS | `https://your-checkin-domain.example`（部署后替换为自己的域名） |
| 同机地址 | `http://127.0.0.1:8003` |
| 推荐认证 | HTTP Basic，使用现有管理员用户名和密码 |
| 兼容认证 | `POST /api/login` 换 Bearer token，30天有效；服务重启后重新登录 |
| 请求头 | `Content-Type: application/json`、`User-Agent: Mozilla/5.0` |
| 凭据环境变量 | `NEWAPI_ADMIN_USERNAME`、`NEWAPI_ADMIN_PASSWORD` |
| 可选地址环境变量 | `NEWAPI_API_URL` |

管理员凭据使用本项目 Web UI 的管理员用户名和密码，由使用者提供给 agent。
执行以下命令前，把用户名和密码示例替换为当前值；也可以由 agent 的环境变量配置提供。

```bash
export NEWAPI_API_URL="https://your-checkin-domain.example"
export NEWAPI_ADMIN_USERNAME="填入本项目管理员用户名"
export NEWAPI_ADMIN_PASSWORD="填入本项目管理员密码"
curl -A 'Mozilla/5.0' \
  -u "$NEWAPI_ADMIN_USERNAME:$NEWAPI_ADMIN_PASSWORD" \
  "$NEWAPI_API_URL/api/admin/capabilities"
```

## 两种调用方式

可以直接按后面的 REST 方法/路径调用，也可以统一调用 `POST /api/admin/execute`：

```json
{
  "action": "lottery.status",
  "path_params": {"site_id":"linxi"},
  "query": {"live":true},
  "body": null
}
```

```bash
curl -A 'Mozilla/5.0' \
  -u "$NEWAPI_ADMIN_USERNAME:$NEWAPI_ADMIN_PASSWORD" \
  -H 'Content-Type: application/json' \
  "$NEWAPI_API_URL/api/admin/execute" \
  --data '{"action":"lottery.status","path_params":{"site_id":"linxi"},"query":{"live":true}}'
```

统一入口的字段：`action` 必填；`path_params`、`query` 默认 `{}`；`body` 默认为 `null`。
路径变量和业务请求体分开传，例如 `site_id` 放在 `path_params`，账号列表放在 `body.accounts`。
本文件各业务 action 下的 JSON 示例都是统一入口的完整请求体，也可将其中 body 单独发给对应 REST 路径。
示例里的账号、ref、Token、密钥ID、SMTP和通知地址需换成当前任务的数据。全量写接口先读取当前完整配置/列表再修改。

## 返回值和完成判定

- 普通业务通常返回 `{success,...}`；统一入口返回 `{success,action,http_status,result}`，`result` 为原业务响应。
- HTTP 200 仍可能 `success:false`；批量响应还要逐项检查 `results/accounts/providers` 的成功状态。
- `monitor.status`、`/api/check-auth`、OpenAPI schema 不带普通 success 外层，字段缺省不代表失败。
- 启动后台任务只表示已启动。查询状态直到 `running=false` 后再报告已完成，保留成功、已完成跳过、失败等不同结果。
- 401 检查管理员凭据；403或非JSON先检查地址和User-Agent；422按schema修正参数；409重新获取ref或等待当前任务结束。
- 对新建密钥、抽奖等写操作，响应超时先检查状态/列表，避免因未收到响应就发起新的重复操作。

## 已知账号类型与操作规则

`ref` 使用 `token:0`、`cookie:0`、`login:0`、`site:linxi:0`。下标会随增删改变，写操作前读取 `accounts.list`；更新/删除可用 `expected_name/expected_names` 检查目标。

| 类型 | 凭据字段 | provider |
|---|---|---|
| AnyRouter Token | name/access_token/user_id（`nap_` 权限令牌的 `user_id` 可省略） | anyrouter |
| AnyRouter Cookie | name/cookies.session/api_user | anyrouter |
| AgentRouter账密 | name/username/password | agentrouter |
| 通用站点 | name/access_token/user_id | 站点ID |
| Sub2API站点 | access_token/refresh_token；可填username/password作refresh失效后的恢复登录 | 站点ID |
| ChatflowsAI | access_token/refresh_token；可填username/password作refresh失效后的恢复登录 | chatflows |
| SuperAPI | name/access_token可留空，refresh_token填new_api_refresh Cookie的值 | superapi |
| FreeGG | name/access_token可留空，refresh_token填new_api_refresh Cookie的值 | freegg |
| RunToken（焕新版） | New API API Key 需填写 user_id；支持 `/api/user/login` + `X-Auth-Session` SID续期 | runtk |

常用站点：`runtk` = `https://runtk.pro`；`linxi` = `https://k40.shengqainbang.cn`；`100xlabs` = `https://sub.100xlabs.space`；`chatflows` = `https://ai.chatflowsai.com`；`superapi` = `https://superapi.buzz`；`freegg` = `https://freegg.app`。
实际注册项以 `sites.list` 为准。Sub2API 的 access_token 取目标站浏览器存储 `auth_token`；刷新凭据取 `refresh_token`。账号密码可在账号管理 Web 表格每一行的编辑按钮中修改；refresh token 被拒后，系统会尝试 `/api/v1/auth/login` 并保存轮换后的 token。

RunToken 的 `/api/status` 有效但不返回 `version`，探测按已核实的域名识别。该站公告明确表示会调查并封禁脚本批量签到账号，因此 `runtk` 的自动签到默认关闭；手动签到仍可用，打开自动签到前请先确认站点当前规则。

余额口径：`quota` 是剩余余额，`used` 是累计API已用量；余额直接使用 quota。
今日API用量是 `max(used-used0,0)`。Sub2API 总余额为付费余额+免费余额，抽奖live状态中可分别读取 balance/free_balance。

用户既定的抽奖策略是赠券优先，之后使用免费额度，默认每天最多10次、保留免费额度0，每天12点后执行；原站上限和余额不足会让任务停止/跳过。
只查询状态时调用 `lottery.status`；修改规则或启动任务时才调用配置/启动action。中奖额度由原站随机返回，使用实际获奖数记录结果。
抽奖 `uncertain` 表示结果未确认：先查本地state和上游history；跨周期待确认请求需核对后再 clear，不用新请求标识直接替代它。

## 全部 API 索引

以下清单是逐项列出的完整接口，表内 query 表示URL查询参数，path表示路径变量。

校验时间：`2026-11-24T01:27:16+08:00`。共 **86个API方法/路径组合**：78个业务action，另有8个认证、管理和预检入口。

### 认证和管理入口

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/login` | — | LoginRequest | 管理员用户名密码换 Bearer；返回 success/token/expires_in |
| POST | `/api/logout` | — | 无 | 注销当前请求中的 Bearer token；Basic密码仍由管理员配置决定 |
| GET | `/api/check-auth` | — | 无 | Basic/Bearer认证检查，返回 authenticated |
| GET | `/api/admin/capabilities` | — | 无 | 完整 action 清单、参数与 schema 地址 |
| POST | `/api/admin/execute` | — | ExecuteRequest | 统一调用；返回 success/action/http_status/result |
| GET | `/api/admin/schema` | — | 无 | 完整 OpenAPI，返回原生 schema JSON |
| GET | `/api/admin/guide` | — | 无 | 返回 success/markdown，完整操作文档 |
| OPTIONS | `/api/collect` | — | 无 | 采集接口 CORS 预检，返回 HTTP 204 |

### 运行概览

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/admin/overview` | `overview.get` | 无 | 读取全站运行概览和最近快照 |

### 统一账号管理

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/admin/accounts/add` | `accounts.add` | body:AccountAddRequest | 新增一个账号 |
| POST | `/api/collect` | `accounts.collect` | body:CollectRequest | 验证并导入目标站的登录凭据 |
| GET | `/api/collect/key` | `accounts.collect_key` | 无 | 读取书签采集口令 |
| POST | `/api/admin/accounts/dedupe` | `accounts.dedupe` | body:DedupeRequest | 预览或应用账号 ID 去重 |
| POST | `/api/admin/accounts/delete` | `accounts.delete` | body:AccountDeleteRequest | 批量删除指定 ref 的账号 |
| GET | `/api/admin/accounts/export` | `accounts.export` | 无 | 导出全部账号，含凭据 |
| POST | `/api/admin/accounts/import` | `accounts.import` | body:AccountImportRequest | 跨四类账号导入 JSON |
| GET | `/api/admin/accounts` | `accounts.list` | query:include_secrets；query:provider；query:search | 聚合列出账号及 ref |
| POST | `/api/admin/accounts/update` | `accounts.update` | body:AccountUpdateRequest | 局部更新一个账号 |

### 余额与缓存

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/balances/forget` | `balances.forget` | body:自定义JSON（详见该action） | 删除指定最新余额缓存项 |
| GET | `/api/balances/latest` | `balances.latest` | 无 | 读取最后一次成功查询的余额缓存 |
| POST | `/api/admin/balances/query` | `balances.query` | body:BalanceQueryRequest | 按 ref 查询全部或选中账号余额 |

### 全站签到和设置

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/checkin/settings` | `checkin.settings.get` | 无 | 读取自动签到开关和 AgentRouter 间隔 |
| POST | `/api/checkin/settings` | `checkin.settings.save` | body:自定义JSON（详见该action） | 修改自动签到开关和间隔 |
| POST | `/api/admin/checkin/start` | `checkin.start` | body:CheckinStartRequest | 按来源启动签到 |
| GET | `/api/admin/checkin/status` | `checkin.status` | 无 | 读取所有来源的签到进度和下次自动时间 |

### 站点管理与站点账号

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/sites` | `sites.list` | query:with_counts | 读取站点清单，可带账号数 |
| POST | `/api/sites` | `sites.save` | body:自定义JSON（详见该action） | 完整替换站点注册表 |
| POST | `/api/sites/probe` | `sites.probe` | body:自定义JSON（详见该action） | 识别 new-api、Sub2API 或 ChatflowsAI 站点 |
| POST | `/api/admin/sites/patrol` | `sites.patrol` | 无 | 立即执行站点健康巡检 |
| GET | `/api/site/{site_id}/accounts` | `sites.accounts.list` | path:site_id | 读取站点账号，含登录凭据 |
| POST | `/api/site/{site_id}/accounts` | `sites.accounts.save` | path:site_id；body:自定义JSON（详见该action） | 完整替换某站账号桶 |

### 站点余额和签到

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/site/{site_id}/query` | `sites.balances.query` | path:site_id；query:names | 查询某站全部或指定名字的余额 |
| POST | `/api/site/{site_id}/checkin/start` | `sites.checkin.start` | path:site_id | 启动某站服务器端签到 |
| GET | `/api/site/{site_id}/checkin/status` | `sites.checkin.status` | path:site_id | 读取某站签到任务状态 |
| GET | `/api/site/{site_id}/checkin/info` | `sites.checkin.info` | path:site_id | 读取各账号上游签到状态和奖励信息 |
| POST | `/api/site/{site_id}/checkin/sync` | `sites.checkin.sync` | path:site_id | 核对上游签到状态并更新余额和本地进度 |
| POST | `/api/site/{site_id}/checkin/script` | `sites.checkin.script` | path:site_id；body:SiteScriptRequest / null；请求体可省略 | 生成浏览器签到脚本，默认剔除今日已签账号 |
| GET | `/api/site/{site_id}/turnstile` | `site_turnstile` | path:site_id | 读取某站 Turnstile 要求与 sitekey |

### Sub2API抽奖

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/site/{site_id}/lottery/history` | `lottery.history` | path:site_id；query:page；query:page_size | 读取各账号上游抽奖历史 |
| POST | `/api/site/{site_id}/lottery/pending/clear` | `lottery.pending.clear` | path:site_id；body:PendingClearRequest | 清理指定账号的待确认抽奖请求 |
| GET | `/api/site/{site_id}/lottery/settings` | `lottery.settings.get` | path:site_id | 读取某站自动抽奖配置 |
| POST | `/api/site/{site_id}/lottery/settings` | `lottery.settings.save` | path:site_id；body:LotterySettingsRequest | 更新某站自动抽奖配置 |
| POST | `/api/site/{site_id}/lottery/start` | `lottery.start` | path:site_id | 启动某站抽奖任务 |
| GET | `/api/site/{site_id}/lottery/status` | `lottery.status` | path:site_id；query:live | 读取本地抽奖进度，可额外读取上游状态 |
| POST | `/api/site/{site_id}/lottery/stop` | `lottery.stop` | path:site_id | 在当前请求结束后停止抽奖 |

### AnyRouter Cookie

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/query` | `cookie.balances.query` | body:QueryRequest | 查询请求体里的 Cookie 账号余额 |
| POST | `/api/checkin` | `cookie.checkin` | body:QueryRequest | 同步签到请求体里的 Cookie 账号 |
| POST | `/api/anyrouter/checkin/start` | `cookie.checkin.start` | 无 | 启动已保存 Cookie 账号的后台签到 |
| GET | `/api/anyrouter/checkin/status` | `cookie.checkin.status` | 无 | 读取 Cookie 签到进度 |
| POST | `/api/anyrouter/renew` | `cookie.renew` | body:自定义JSON（详见该action） | 续期全部或指定 Cookie 账号并写回新 session |
| GET | `/api/anyrouter/cookie-status` | `cookie.status` | 无 | 读取 Cookie 有效期 |

### AnyRouter Token

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/token/accounts` | `token.accounts.list` | 无 | 读取 AnyRouter Token 账号，含 Token |
| POST | `/api/token/accounts` | `token.accounts.save` | body:自定义JSON（详见该action） | 完整替换 AnyRouter Token 账号桶 |
| POST | `/api/token/query` | `token.balances.query` | body:TokenQueryRequest / null；请求体可省略 | 查询保存的或指定 Token 账号余额 |
| POST | `/api/token/checkin` | `token.checkin` | body:TokenQueryRequest / null；请求体可省略 | 同步签到保存的或指定 Token 账号 |

### AgentRouter账密账号

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/login-accounts/accounts` | `login.accounts.list` | 无 | 读取 AgentRouter 账密账号，含密码 |
| POST | `/api/login-accounts/accounts` | `login.accounts.save` | body:自定义JSON（详见该action） | 完整替换 AgentRouter 账号桶 |
| POST | `/api/login-accounts/query` | `login.balances.legacy` | 无 | 旧版顺序查询 AgentRouter 余额 |
| GET | `/api/login-accounts/balances` | `login.balances.query` | query:live；query:names | 查询 AgentRouter 余额，可筛选账号或强制重登 |
| POST | `/api/login-accounts/checkin/fast` | `login.checkin.fast` | 无 | AgentRouter 一键全签，跳过今日已签账号 |
| POST | `/api/login-accounts/checkin/start` | `login.checkin.start` | 无 | 启动 AgentRouter 缓慢签到 |
| GET | `/api/login-accounts/checkin/status` | `login.checkin.status` | 无 | 读取 AgentRouter 签到进度 |
| POST | `/api/login-accounts/checkin/stop` | `login.checkin.stop` | 无 | 停止 AgentRouter 缓慢签到 |

### API密钥

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/keys/create` | `keys.create` | body:自定义JSON（详见该action） | 为指定 ref 新建 API 密钥 |
| POST | `/api/keys/delete` | `keys.delete` | body:自定义JSON（详见该action） | 删除指定 ref 下的密钥 |
| POST | `/api/keys/list` | `keys.list` | body:自定义JSON（详见该action） | 列出指定 refs 的密钥并补取完整值 |

### 用量统计

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/usage/history` | `usage.history` | 无 | 读取最近 30 天原始用量历史 |
| GET | `/api/admin/usage/report` | `usage.report` | query:days | 读取 1~90 天余额、API 消耗和净入账汇总 |
| POST | `/api/usage/snapshot` | `usage.snapshot` | 无 | 立即执行一次上游余额快照 |
| GET | `/api/usage/today` | `usage.today` | 无 | 读取今日首次记录的已用量基线 |

### 余额监控

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/monitor/start` | `monitor.start` | body:MonitorStartRequest | 启动余额监控与告警 |
| GET | `/api/monitor/status` | `monitor.status` | 无 | 读取监控进度和日志 |
| POST | `/api/monitor/stop` | `monitor.stop` | 无 | 停止余额监控 |

### 通知

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/notify` | `notify.get` | 无 | 读取通知配置状态，URL 脱敏 |
| POST | `/api/notify` | `notify.save` | body:NotifyRequest | 更新通知配置 |
| POST | `/api/notify/test` | `notify.test` | 无 | 发送一条真实测试通知 |

### 打码、防护和代理

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| POST | `/api/protection/test` | `protection.test` | query:site_id | 探测并验证站点防护层 |
| GET | `/api/system/proxy-info` | `proxy.info` | query:probe | 读取代理配置，可探测代理端口 |
| POST | `/api/turnstile/solver/balance` | `solver.balance` | 无 | 读取打码平台账户余额 |
| GET | `/api/turnstile/solver` | `solver.get` | 无 | 读取打码和 FlareSolverr 配置状态 |
| POST | `/api/turnstile/solver` | `solver.save` | body:TurnstileSolverRequest | 更新打码和 FlareSolverr 配置 |
| GET | `/api/turnstile/solver/stats` | `solver.stats` | 无 | 读取今日打码成功/失败次数 |
| POST | `/api/turnstile/solver/test` | `solver.test` | query:site_id | 消耗一次打码请求验证配置 |
| GET | `/api/waf/warmup` | `waf.warmup` | 无 | 预热 AnyRouter WAF Cookie |

### 共享原始配置

| 方法 | REST路径 | action | 参数/请求体 | 用途 |
|---|---|---|---|---|
| GET | `/api/config` | `config.get` | 无 | 读取共享配置，可能含凭据 |
| POST | `/api/config` | `config.save` | body:自定义JSON（详见该action） | 完整替换共享配置 |

### 辅助文档页面

这三个是框架的文档入口，不计入上面的86个 `/api/` 接口：`GET /docs`（Swagger）、`GET /redoc`、`GET /openapi.json`。
agent 获取完整schema推荐用带管理员认证的 `GET /api/admin/schema`。

## 请求模型字段

下面包含所有请求模型，以及字典接口引用的账号和站点模型。`null` 为JSON空值，`false/true` 为JSON布尔值。
模型标有 additionalProperties=false 时，额外拼错的字段会被拒绝。

### 模型：AccountAddRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `kind` | string | 是 | 无 | token/cookie/login/site |
| `site_id` | string | 否 |  | 已注册站点 ID，站点账号时使用 |
| `account` | object | 是 | 无 | 见四种账号模型；update 中是局部补丁 |

### 模型：AccountDeleteRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `refs` | string[] | 是 | 无 | 账号 ref 数组 |
| `expected_names` | object[string -> string] | 否 | {} | ref -> 预期账号名称映射 |

### 模型：AccountImportRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | object[] | 是 | 无 | 账号数组；格式按来源/模型 |
| `mode` | string | 否 | append | append/replace |

### 模型：AccountItem

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | 无 | 账号显示名 |
| `cookies` | object | 是 | 无 | 通常包含session字段 |
| `api_user` | string | 是 | 无 | 字符串形式的用户ID请求头值 |
| `checkin_time` | string | 否 | 空字符串 | 账号自动签到时间 `HH:MM`（北京时间）；留空使用默认值 |

### 模型：AccountUpdateRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `ref` | string | 是 | 无 | 最新 accounts.list 的 ref |
| `account` | object | 是 | 无 | 见四种账号模型；update 中是局部补丁 |
| `expected_name` | string / null | 否 | 未传则缺省 | 变更前的预期账号名称 |

### 模型：BalanceQueryRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `refs` | string[] / null | 否 | null | 账号 ref 数组 |

### 模型：CheckinStartRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `providers` | string[] / null | 否 | null | cookie/token/agentrouter/站点ID |
| `login_mode` | string | 否 | slow | slow/fast |

### 模型：CollectRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `site_url` | string | 是 | 无 | 目标站 origin |
| `access_token` | string | 是 | 无 | 目标站登录凭据；Sub2API取 auth_token |
| `refresh_token` | string | 否 |  | Sub2API刷新Token；SuperAPI/FreeGG保存 new_api_refresh Cookie的值 |
| `auth_mode` | string | 否 | cookie | SuperAPI登录方式；FreeGG仅支持cookie续期。SuperAPI cookie用refresh_token，password用username/password |
| `username` | string | 否 |  | 对应登录场景的用户名 |
| `password` | string | 否 |  | 对应登录场景的密码 |
| `user_id` | string | 否 |  | 字符串形式的上游用户ID；Sub2API与SuperAPI可省略 |
| `name` | string | 否 |  | 账号显示名 |
| `key` | string | 否 |  | 无管理员认证时的COLLECT_KEY |

### 模型：DedupeRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `apply` | boolean | 否 | false | false预览，true应用去重 |

### 模型：EmailConfig

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `smtp_server` | string | 是 | 无 | SMTP主机 |
| `smtp_port` | integer | 否 | 465 | SMTP SSL端口 |
| `email_user` | string | 是 | 无 | 发信邮箱账号 |
| `email_pass` | string | 是 | 无 | SMTP密码或授权码 |
| `email_to` | string | 是 | 无 | 收件邮箱 |

### 模型：ExecuteRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `action` | string | 是 | 无 | 功能清单中的精确 action 名 |
| `path_params` | object[string -> string] | 否 | {} | 路径变量映射，如site_id |
| `query` | object | 否 | {} | 查询参数对象 |
| `body` | object / null | 否 | 未传则缺省 | 原业务接口的JSON请求体 |

### 模型：LoginRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `username` | string | 是 | 无 | 对应登录场景的用户名 |
| `password` | string | 是 | 无 | 对应登录场景的密码 |

### 模型：LotterySettingsRequest

额外字段：拒绝。

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `enabled` | boolean / null | 否 | 未传则缺省 | 开启/关闭自动抽奖 |
| `max_daily_draws` | integer / null | 否 | 未传则缺省 | 整数；仍受原站剩余次数限制；最小 1.0；最大 100.0 |
| `free_reserve` | number / null | 否 | 未传则缺省 | 免费额度保留量，必须是有限非负数；最小 0.0 |
| `schedule_hour` | integer / null | 否 | 未传则缺省 | 服务器本地小时，0~23；最小 0.0；最大 23.0 |

### 模型：MonitorStartRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | object[] | 否 | [] | 账号数组；格式按来源/模型 |
| `email` | EmailConfig | 是 | 无 |  |
| `interval_hours` | number | 否 | 6 | 检查间隔小时 |
| `threshold` | number | 否 | 10.0 | 低余额告警阈值 |

### 模型：NotifyRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `type` | string | 是 | 无 | 通知渠道或站点协议，按模型解释 |
| `url` | string | 否 |  | 通知地址；空值保留旧地址 |
| `chat_id` | string | 否 |  | Telegram聊天ID |
| `on_alert` | boolean | 否 | true | 监控低余额时通知 |
| `on_checkin_failed` | boolean | 否 | false | 签到失败时通知 |

### 模型：PendingClearRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `names` | string[] | 是 | 无 | 账号名称数组 |

### 模型：QueryRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | AccountItem[] | 是 | 无 | 账号数组；格式按来源/模型 |

### 模型：SiteScriptRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `names` | string[] / null | 否 | 未传则缺省 | 账号名称数组 |
| `pending_only` | boolean | 否 | true | 默认剔除今日已签到账号 |

### 模型：TokenAccountItem

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | 无 | 账号显示名 |
| `access_token` | string | 按来源 | 空字符串 | AnyRouter Token 账号必填；NewAPI `nap_` 个人访问令牌也可直接用于内置签到 |
| `user_id` | string | 否 | 空字符串 | 传统 AnyRouter API key 需用户ID；NewAPI `nap_` 个人访问令牌由站点绑定用户，可省略 |
| `checkin_time` | string | 否 | 空字符串 | 账号自动签到时间 `HH:MM`（北京时间）；留空使用 00:00 |

### 模型：TokenQueryRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | TokenAccountItem[] | 是 | 无 | 账号数组；格式按来源/模型 |

### 模型：TurnstileSolverRequest

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `provider` | string | 是 | 无 | 2captcha/yescaptcha/capsolver/custom |
| `api_key` | string | 否 |  | 打码密钥；空值保留旧密钥 |
| `base_url` | string | 否 |  | 打码API基址 |
| `flaresolverr_url` | string | 否 |  | FlareSolverr地址；空值清除 |

### 模型：NewapiSite

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `id` | string | 是 | 无 | 唯一站点ID，创建后保持稳定 |
| `label` | string | 是 | 无 | 站点显示名称 |
| `domain` | string | 是 | 无 | 带协议的站点origin |
| `type` | string | 否 | newapi | 通知渠道或站点协议，按模型解释；取值 newapi, sub2api, chatflows |
| `accent` | string | 否 | orange | 兼容旧前端的主题字段 |
| `user_info_path` | string | 否 | /api/user/self | 上游账号信息接口 |
| `sign_in_path` | string | 否 | /api/user/checkin | 上游签到接口 |
| `checkin_status_path` | string | 否 | 空 | 独立签到状态接口；为空时按站点协议生成 |
| `status_path` | string | 否 | /api/status | 上游公开状态/设置接口 |
| `api_user_key` | string | 否 | new-api-user | new-api用户ID请求头名 |
| `quota_per_unit` | integer | 否 | 500000 | 上游配额/美元换算 |
| `concurrency` | integer | 否 | 10 | 本站并发数 |
| `request_impersonate` | string | 否 | chrome131 | 请求指纹；SuperAPI/FreeGG使用当前Chrome，其他站点默认chrome131；取值 chrome131, chrome |
| `auth_login_path` | string | 否 |  | 用户名密码登录接口；空值表示不支持账号密码自动登录 |
| `auth_refresh_path` | string | 否 |  | 网页登录长期会话续期接口；空值表示不使用此协议 |
| `auth_refresh_cookie` | string | 否 |  | 续期Cookie名称；凭据的值保存在账号refresh_token中 |
| `auth_refresh_header` | string | 否 |  | 续期请求使用的专用会话请求头名称，如 `X-Auth-Session`；值同样保存在账号refresh_token中 |
| `auto_checkin` | boolean | 否 | true | 每日自动签到开关 |
| `auto_lottery` | boolean | 否 | false | 自动抽奖开关，Sub2API使用 |
| `checkin_hour` | integer | 否 | 0 | 北京时间每日签到小时，整数 0~23；ChatflowsAI 默认 12；最小 0；最大 23 |
| `checkin_page_path` | string | 否 | /login | 相对签到页面路径，供浏览器脚本与验证码求解；FreeGG为/profile |
| `lottery_max_draws` | integer | 否 | 10 | 自动抽奖每天最多次数；最小 1；最大 100 |
| `lottery_free_reserve` | number | 否 | 0 | 自动抽奖保留免费额度；最小 0 |
| `lottery_hour` | integer | 否 | 12 | 抽奖调度小时；最小 0；最大 23 |
| `accounts_file` | string | 否 |  | 兼容旧账号文件名；空值用站点ID默认 |
| `state_file` | string | 否 |  | 兼容旧签到文件名；空值用站点ID默认 |

上表路径/配额默认值是 newapi 协议。新建 `type="sub2api"` 且未显式填路径/单位时，自动改为 user_info_path=/api/v1/auth/me、sign_in_path=/api/v1/check-in、status_path=/api/v1/settings/public、api_user_key为空、quota_per_unit=1、concurrency=3、checkin_page_path=/check-in。MengMa AI (`mengmaai.pro`) 使用 Sub2API 登录/余额接口，但签到状态、签到和盲盒走独立接口。新建 `type="chatflows"` 复用 Sub2API 登录/余额默认值，签到改为 sign_in_path=/api/checkin、checkin_page_path=/checkin/、checkin_hour=12。SuperAPI使用type=newapi，域名为https://superapi.buzz时自动设置request_impersonate=chrome、api_user_key为空、auth_login_path=/api/user/login、auth_refresh_path=/api/user/auth/refresh、auth_refresh_cookie=new_api_refresh。FreeGG使用type=newapi，域名为https://freegg.app时自动设置request_impersonate=chrome、api_user_key为空、auth_login_path为空（仅Cookie续期）、auth_refresh_path=/api/user/auth/refresh、auth_refresh_cookie=new_api_refresh、checkin_page_path=/profile、auto_checkin=true。已有站点改协议时保留/调整完整配置。

### 模型：NewapiAccountItem

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | 无 | 账号显示名 |
| `access_token` | string | 否 | 空字符串 | 目标站登录凭据；通用 New API 支持普通 Token 与 `nap_` 个人访问令牌；Sub2API取 auth_token；密码登录时可留空 |
| `user_id` | string | 否 |  | 字符串形式的上游用户ID；`nap_` 令牌自带用户身份，不发送此字段；Sub2API、SuperAPI与FreeGG可省略 |
| `refresh_token` | string | 否 |  | Sub2API刷新Token；SuperAPI/FreeGG保存 new_api_refresh Cookie的值 |
| `auth_mode` | string | 否 | 自动推断 | token（网页登录 Token，不尝试切换认证）、personal_token（New API nap_个人访问令牌）、cookie（refresh_token 保存 Cookie/SID）、password（账号密码重新登录）；旧账号未指定时按可用凭据兼容处理 |
| `username` | string | 否 |  | Sub2API/ChatflowsAI登录邮箱；New API 自定义账号密码模式用户名 |
| `password` | string | 否 |  | Sub2API/ChatflowsAI或New API自定义密码登录的恢复密码 |
| `checkin_time` | string | 否 | 空字符串 | 账号自动签到时间 `HH:MM`（北京时间）；留空使用站点 `checkin_hour` |

### 模型：LoginAccountItem

| 字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `name` | string | 是 | 无 | 账号显示名 |
| `username` | string | 是 | 无 | 对应登录场景的用户名 |
| `password` | string | 是 | 无 | 对应登录场景的密码 |
| `checkin_time` | string | 否 | 空字符串 | 账号自动签到时间 `HH:MM`（北京时间）；留空使用 00:00 |

## 78个业务 action 的参数、结果与完整示例

### 01. accounts.add

**POST `/api/admin/accounts/add`** — 新增一个账号。

请求体：AccountAddRequest，字段见前面的同名模型。

主要返回：success、ref、name。

- kind 为 token/cookie/login/site；kind=site 时提供有效 site_id。同来源同名账号返回 409。

```json
{
  "action": "accounts.add",
  "body": {
    "kind": "site",
    "site_id": "linxi",
    "account": {
      "name": "示例账号",
      "access_token": "填入目标站登录Token",
      "refresh_token": "填入目标站刷新Token",
      "user_id": ""
    }
  }
}
```

### 02. accounts.collect

**POST `/api/collect`** — 验证并导入目标站的登录凭据。

请求体：CollectRequest，字段见前面的同名模型。

主要返回：success、message / error。

- 管理员 Basic/Bearer 认证下无需 key。书签免管理员登录方式需要服务器启用 COLLECT_KEY 且 body.key 正确。site_url 是站点 origin，不含 /check-in。

```json
{
  "action": "accounts.collect",
  "body": {
    "site_url": "https://k40.shengqainbang.cn",
    "access_token": "填入目标站登录Token",
    "refresh_token": "填入目标站刷新Token",
    "name": "示例账号"
  }
}
```

### 03. accounts.collect_key

**GET `/api/collect/key`** — 读取书签采集口令。

请求体：无。

主要返回：success、key。

- 这是当前 COLLECT_KEY；未启用返回空字符串。管理员直接调用 accounts.collect 不需要先开启它。

```json
{
  "action": "accounts.collect_key"
}
```

### 04. accounts.dedupe

**POST `/api/admin/accounts/dedupe`** — 预览或应用账号 ID 去重。

请求体：DedupeRequest，字段见前面的同名模型。

主要返回：success、applied、removals、removed。

- apply=false 只预览，true 才应用。token/cookie 共享 anyrouter:user_id 身份；优先保留有效期最长的 Cookie。Sub2API 缺 user_id 时按站点和名称区分。

```json
{
  "action": "accounts.dedupe",
  "body": {
    "apply": false
  }
}
```

### 05. accounts.delete

**POST `/api/admin/accounts/delete`** — 批量删除指定 ref 的账号。

请求体：AccountDeleteRequest，字段见前面的同名模型。

主要返回：success、removed。

- refs 必须来自最新账号列表；expected_names 对每个 ref 校验名称。删除同时清理已不存在账号的最新余额项。

```json
{
  "action": "accounts.delete",
  "body": {
    "refs": [
      "site:linxi:0"
    ],
    "expected_names": {
      "site:linxi:0": "从最新列表确认的账号名"
    }
  }
}
```

### 06. accounts.export

**GET `/api/admin/accounts/export`** — 导出全部账号，含凭据。

请求体：无。

主要返回：success、accounts。

- 返回完整凭据；只有用户请求导出、迁移或具体凭据管理时读取。

```json
{
  "action": "accounts.export"
}
```

### 07. accounts.import

**POST `/api/admin/accounts/import`** — 跨四类账号导入 JSON。

请求体：AccountImportRequest，字段见前面的同名模型。

主要返回：success、imported、total。

- mode=append 默认追加；mode=replace 完整替换四类账号桶。导出 accounts 数组可直接导入。先验证全部输入，再写入。

```json
{
  "action": "accounts.import",
  "body": {
    "mode": "append",
    "accounts": [
      {
        "name": "示例账号",
        "access_token": "填入目标站登录Token",
        "refresh_token": "填入目标站刷新Token",
        "user_id": "",
        "kind": "site",
        "provider": "linxi"
      }
    ]
  }
}
```

### 08. accounts.list

**GET `/api/admin/accounts`** — 聚合列出账号及 ref。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `include_secrets` | boolean | 否 | 默认 false |
| query | `provider` | string | 否 | 默认 "" |
| query | `search` | string | 否 | 默认 "" |

请求体：无。

主要返回：success、accounts、total。

- include_secrets=false 默认省略 access_token、refresh_token、password、cookies。provider 可按 anyrouter、agentrouter、站点 ID，或 token/cookie/login/site 类型筛选。

```json
{
  "action": "accounts.list",
  "query": {
    "include_secrets": false,
    "provider": "",
    "search": ""
  }
}
```

### 09. accounts.update

**POST `/api/admin/accounts/update`** — 局部更新一个账号。

请求体：AccountUpdateRequest，字段见前面的同名模型。

主要返回：success、ref、name。

- account 是局部补丁，未提供字段保留。expected_name 可检查 ref 仍指向预期账号。

```json
{
  "action": "accounts.update",
  "body": {
    "ref": "site:linxi:0",
    "expected_name": "从最新列表确认的账号名",
    "account": {
      "name": "更新后的显示名称"
    }
  }
}
```

### 10. balances.forget

**POST `/api/balances/forget`** — 删除指定最新余额缓存项。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `keys` | string[] | 否 | [] | provider:name 缓存键数组 |

主要返回：success、removed。

- keys 是 provider:name，如 linxi:账号名；不是 account ref。只删展示缓存，不删账号。

```json
{
  "action": "balances.forget",
  "body": {
    "keys": [
      "linxi:账号名称"
    ]
  }
}
```

### 11. balances.latest

**GET `/api/balances/latest`** — 读取最后一次成功查询的余额缓存。

请求体：无。

主要返回：success、saved_at、balances。

- 这是最后一次成功的缓存，不触发上游查询；saved_at 毫秒时间戳，条目按 provider:name 定位。

```json
{
  "action": "balances.latest"
}
```

### 12. balances.query

**POST `/api/admin/balances/query`** — 按 ref 查询全部或选中账号余额。

请求体：BalanceQueryRequest，字段见前面的同名模型。

主要返回：success、results、summary。

- refs 缺省/null 查询全部来源，refs=[] 返回空结果。每项同时返回 ref 和 provider，成功值写入今日用量与最新余额。

```json
{
  "action": "balances.query",
  "body": {
    "refs": [
      "site:linxi:0",
      "site:100xlabs:0"
    ]
  }
}
```

### 13. checkin.settings.get

**GET `/api/checkin/settings`** — 读取自动签到开关和 AgentRouter 间隔。

请求体：无。

主要返回：success、settings。

```json
{
  "action": "checkin.settings.get"
}
```

### 14. checkin.settings.save

**POST `/api/checkin/settings`** — 修改自动签到开关和间隔。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `anyrouter_auto` | boolean | 否 | 保留 | Cookie 自动签到 |
| `agentrouter_auto` | boolean | 否 | 保留 | AgentRouter 自动签到 |
| `agentrouter_gap_min` | integer | 否 | 保留 | 最小间隔分钟，1~1440 |
| `agentrouter_gap_max` | integer | 否 | 保留 | 最大间隔分钟，1~1440 |
| `站点ID_auto` | boolean | 否 | 保留 | 如 linxi_auto / 100xlabs_auto |

主要返回：success、settings。

- 只更新传入字段；布尔开关必须是真正 JSON boolean。AgentRouter 间隔为整数分钟，夹到 1~1440，填反会对调。

```json
{
  "action": "checkin.settings.save",
  "body": {
    "linxi_auto": true,
    "100xlabs_auto": true
  }
}
```

### 15. checkin.start

**POST `/api/admin/checkin/start`** — 按来源启动签到。

请求体：CheckinStartRequest，字段见前面的同名模型。

主要返回：success、providers（每个来源各自的结果）。

- providers 缺省为 cookie、agentrouter 和开启自动签到的站点；不默认包含 token。要求全部认证类型时明确加入 token。login_mode 可为 slow/fast。

```json
{
  "action": "checkin.start",
  "body": {
    "providers": [
      "linxi",
      "100xlabs"
    ],
    "login_mode": "slow"
  }
}
```

### 16. checkin.status

**GET `/api/admin/checkin/status`** — 读取所有来源的签到进度和下次自动时间。

请求体：无。

主要返回：success、settings、next_auto_at、cookie、agentrouter、sites。

```json
{
  "action": "checkin.status"
}
```

### 17. config.get

**GET `/api/config`** — 读取共享配置，可能含凭据。

请求体：无。

主要返回：success、data。

```json
{
  "action": "config.get"
}
```

### 18. config.save

**POST `/api/config`** — 完整替换共享配置。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `完整配置对象` | object | 是 | 无 | accounts/email/monitor/turnstile_solver/notify 等段；整体替换 |

主要返回：success。

- 完整替换 saved_config.json。先 config.get，保留 accounts、email、monitor、turnstile_solver、notify 等其他段，仅修改目标内容。

```json
{
  "action": "config.save",
  "body": {
    "accounts": [
      {
        "name": "示例Cookie账号",
        "cookies": {
          "session": "填入目标站session"
        },
        "api_user": "12345"
      }
    ],
    "email": {
      "smtp_server": "smtp.example.com",
      "smtp_port": 465,
      "email_user": "mail@example.com",
      "email_pass": "SMTP授权码",
      "email_to": "owner@example.com"
    },
    "monitor": {
      "interval": 6,
      "threshold": 10
    }
  }
}
```

### 19. cookie.balances.query

**POST `/api/query`** — 查询请求体里的 Cookie 账号余额。

请求体：QueryRequest，字段见前面的同名模型。

主要返回：success、results、summary。

- 必须提供 accounts。账号由请求体给出；传空数组查询零个账号。

```json
{
  "action": "cookie.balances.query",
  "body": {
    "accounts": [
      {
        "name": "示例Cookie账号",
        "cookies": {
          "session": "填入目标站session"
        },
        "api_user": "12345"
      }
    ]
  }
}
```

### 20. cookie.checkin

**POST `/api/checkin`** — 同步签到请求体里的 Cookie 账号。

请求体：QueryRequest，字段见前面的同名模型。

主要返回：success、results、summary（新签/成功/总数）。

- 旧版同步 Cookie 签到，不维护后台进度；管理已保存账号通常用 cookie.checkin.start。

```json
{
  "action": "cookie.checkin",
  "body": {
    "accounts": [
      {
        "name": "示例Cookie账号",
        "cookies": {
          "session": "填入目标站session"
        },
        "api_user": "12345"
      }
    ]
  }
}
```

### 21. cookie.checkin.start

**POST `/api/anyrouter/checkin/start`** — 启动已保存 Cookie 账号的后台签到。

请求体：无。

主要返回：success、message、status。

```json
{
  "action": "cookie.checkin.start"
}
```

### 22. cookie.checkin.status

**GET `/api/anyrouter/checkin/status`** — 读取 Cookie 签到进度。

请求体：无。

主要返回：success、status。

```json
{
  "action": "cookie.checkin.status"
}
```

### 23. cookie.renew

**POST `/api/anyrouter/renew`** — 续期全部或指定 Cookie 账号并写回新 session。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `names` | string[] | 否 | 全部Cookie账号 | 按已保存账号名称筛选 |

主要返回：success、results、summary、notice?。

- body 缺省续期全部已保存 Cookie；names 可筛选。新 session 自动写回且不会回显 new_session。遇按 IP 限流会提前终止。

```json
{
  "action": "cookie.renew",
  "body": {
    "names": [
      "从账号列表确认的名称"
    ]
  }
}
```

### 24. cookie.status

**GET `/api/anyrouter/cookie-status`** — 读取 Cookie 有效期。

请求体：无。

主要返回：success、accounts。

```json
{
  "action": "cookie.status"
}
```

### 25. keys.create

**POST `/api/keys/create`** — 为指定 ref 新建 API 密钥。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `ref` | string | 是 | 无 | 账号 ref |
| `name` | string | 是 | 无 | 非空，最多50字符 |
| `unlimited_quota` | boolean | 否 | true | 是否无限额度 |
| `remain_quota` | number | 否 | 0 | 美元额度；有限额度时使用 |
| `expired_time` | integer | 否 | -1 | Unix秒；-1永不过期 |
| `group` | string | 否 | 空字符串 | 上游分组 |

主要返回：success、account（创建后重新查询的密钥列表）。

- name 去首尾空格后非空且最多 50 字符。remain_quota 是美元额度；仅 unlimited_quota=false 时使用。expired_time 为 Unix 秒，-1 永不过期。

```json
{
  "action": "keys.create",
  "body": {
    "ref": "login:0",
    "name": "agent-managed-key",
    "unlimited_quota": false,
    "remain_quota": 10,
    "expired_time": -1,
    "group": ""
  }
}
```

### 26. keys.delete

**POST `/api/keys/delete`** — 删除指定 ref 下的密钥。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `ref` | string | 是 | 无 | 账号 ref |
| `id` | integer | 是 | 无 | keys.list 中的上游密钥ID |

主要返回：success、account。

- id 是 keys.list 返回的上游密钥 ID，ref 是对应账号；先确认当前 ref 和 key ID 的归属。

```json
{
  "action": "keys.delete",
  "body": {
    "ref": "login:0",
    "id": 123
  }
}
```

### 27. keys.list

**POST `/api/keys/list`** — 列出指定 refs 的密钥并补取完整值。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `refs` | string[] | 是 | 无 | 非空账号 ref 数组 |
| `refresh` | boolean | 否 | false | 强制重新查询上游 |

主要返回：success、accounts（每项含 ref、success、keys 等）。

- refs 必须是非空数组。refresh=false 默认使用缓存；必要时自动补取完整密钥。Sub2API 站点账号不支持本项目密钥管理。
- 使用 New API `nap_` 个人访问令牌时，列出密钥需要 `api_key:read`，取回完整密钥需要另授 `api_key:reveal`；在本项目创建或删除密钥需要 `api_key:write`。只读取/复制完整密钥时前两项即可。普通网页登录 Token/Cookie 使用原站会话认证。

```json
{
  "action": "keys.list",
  "body": {
    "refs": [
      "login:0"
    ],
    "refresh": false
  }
}
```

### 28. login.accounts.list

**GET `/api/login-accounts/accounts`** — 读取 AgentRouter 账密账号，含密码。

请求体：无。

主要返回：success、accounts。

```json
{
  "action": "login.accounts.list"
}
```

### 29. login.accounts.save

**POST `/api/login-accounts/accounts`** — 完整替换 AgentRouter 账号桶。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | LoginAccountItem[] | 否 | [] | 完整替换账密桶 |

主要返回：success。

- 完整替换 AgentRouter 账密桶；accounts=[] 会清空该桶。

```json
{
  "action": "login.accounts.save",
  "body": {
    "accounts": [
      {
        "name": "示例账密账号",
        "username": "目标站登录用户名",
        "password": "目标站登录密码"
      }
    ]
  }
}
```

### 30. login.balances.legacy

**POST `/api/login-accounts/query`** — 旧版顺序查询 AgentRouter 余额。

请求体：无。

主要返回：success、results、summary。

- 兼容入口；常规查询优先 login.balances.query 或 balances.query。

```json
{
  "action": "login.balances.legacy"
}
```

### 31. login.balances.query

**GET `/api/login-accounts/balances`** — 查询 AgentRouter 余额，可筛选账号或强制重登。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `live` | boolean | 否 | 默认 false |
| query | `names` | string | 否 | 默认 "" |

请求体：无。

主要返回：success、results、summary。

- live=false 优先复用 session，仍查询上游余额；session 不存在时会登录，而 AgentRouter 登录即签到。live=true 强制重登。names 为英文逗号分隔。一轮会轮换出口，正在运行时不叠加第二轮。

```json
{
  "action": "login.balances.query",
  "query": {
    "live": false,
    "names": "从当前账号列表取名称"
  }
}
```

### 32. login.checkin.fast

**POST `/api/login-accounts/checkin/fast`** — AgentRouter 一键全签，跳过今日已签账号。

请求体：无。

主要返回：success、summary、status。

- 与缓慢签到互斥；返回时可检查 summary 和 status。

```json
{
  "action": "login.checkin.fast"
}
```

### 33. login.checkin.start

**POST `/api/login-accounts/checkin/start`** — 启动 AgentRouter 缓慢签到。

请求体：无。

主要返回：success、message、status。

- 后台缓慢签到，账号间隔按 checkin.settings；启动响应不代表全部完成，继续查询 login.checkin.status。

```json
{
  "action": "login.checkin.start"
}
```

### 34. login.checkin.status

**GET `/api/login-accounts/checkin/status`** — 读取 AgentRouter 签到进度。

请求体：无。

主要返回：success、status。

```json
{
  "action": "login.checkin.status"
}
```

### 35. login.checkin.stop

**POST `/api/login-accounts/checkin/stop`** — 停止 AgentRouter 缓慢签到。

请求体：无。

主要返回：success、message。

```json
{
  "action": "login.checkin.stop"
}
```

### 36. lottery.history

**GET `/api/site/{site_id}/lottery/history`** — 读取各账号上游抽奖历史。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |
| query | `page` | integer | 否 | 默认 1；至少1 |
| query | `page_size` | integer | 否 | 默认 20；1~100 |

请求体：无。

主要返回：success、accounts（每项含 history 或 error）。

- page >= 1，page_size 为 1~100。每个账号独立返回历史或错误。

```json
{
  "action": "lottery.history",
  "path_params": {
    "site_id": "linxi"
  },
  "query": {
    "page": 1,
    "page_size": 20
  }
}
```

### 37. lottery.pending.clear

**POST `/api/site/{site_id}/lottery/pending/clear`** — 清理指定账号的待确认抽奖请求。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：PendingClearRequest，字段见前面的同名模型。

主要返回：success、cleared。

- 先核对 lottery.history 中的结果。正在运行时返回 409；清理本地待确认标识本身不发起抽奖。

```json
{
  "action": "lottery.pending.clear",
  "path_params": {
    "site_id": "linxi"
  },
  "body": {
    "names": [
      "核对历史后的账号名称"
    ]
  }
}
```

### 38. lottery.settings.get

**GET `/api/site/{site_id}/lottery/settings`** — 读取某站自动抽奖配置。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、settings。

```json
{
  "action": "lottery.settings.get",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 39. lottery.settings.save

**POST `/api/site/{site_id}/lottery/settings`** — 更新某站自动抽奖配置。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：LotterySettingsRequest，字段见前面的同名模型。

主要返回：success、settings。

- 只更新非 null 字段。enabled 是 JSON boolean；max_daily_draws 为 1~100 整数；free_reserve 为非负有限数；schedule_hour 为 0~23。策略固定赠券优先再免费额度，boost=false。

```json
{
  "action": "lottery.settings.save",
  "path_params": {
    "site_id": "linxi"
  },
  "body": {
    "enabled": true,
    "max_daily_draws": 10,
    "free_reserve": 0,
    "schedule_hour": 12
  }
}
```

### 40. lottery.start

**POST `/api/site/{site_id}/lottery/start`** — 启动某站抽奖任务。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、message、state。

- 后台启动，正在运行时返回 success=false。每抽前核对剩余次数和免费余额，默认每日最多 10。读到今日上限时跳过，不越过原站上限。

```json
{
  "action": "lottery.start",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 41. lottery.status

**GET `/api/site/{site_id}/lottery/status`** — 读取本地抽奖进度，可额外读取上游状态。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |
| query | `live` | boolean | 否 | 默认 false |

请求体：无。

主要返回：success、settings、state、next_run_at、upstream_accounts?（live=true）。

- live=false 默认只读本地状态；live=true 查询上游各账号。upstream_accounts[].status.balance 是付费余额，free_balance 是免费余额。读取上游可能续期并写回登录 Token。

```json
{
  "action": "lottery.status",
  "path_params": {
    "site_id": "linxi"
  },
  "query": {
    "live": false
  }
}
```

### 42. lottery.stop

**POST `/api/site/{site_id}/lottery/stop`** — 在当前请求结束后停止抽奖。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、message、state。

- 设置停止标记，当前上游请求结束后生效。

```json
{
  "action": "lottery.stop",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 43. monitor.start

**POST `/api/monitor/start`** — 启动余额监控与告警。

请求体：MonitorStartRequest，字段见前面的同名模型。

主要返回：success、message。

- email 必填；accounts=[] 时动态监控全部可收集的 token/site/cookie 账号，不含 AgentRouter login 桶。显式传 accounts 时固定使用这份列表。

```json
{
  "action": "monitor.start",
  "body": {
    "accounts": [],
    "email": {
      "smtp_server": "smtp.example.com",
      "smtp_port": 465,
      "email_user": "mail@example.com",
      "email_pass": "SMTP授权码",
      "email_to": "owner@example.com"
    },
    "interval_hours": 6,
    "threshold": 10
  }
}
```

### 44. monitor.status

**GET `/api/monitor/status`** — 读取监控进度和日志。

请求体：无。

主要返回：running、config、last_check、next_check、alerted_accounts、logs；不带 success。

- 原接口不带 success；客户端不可把 success 缺省当成失败。

```json
{
  "action": "monitor.status"
}
```

### 45. monitor.stop

**POST `/api/monitor/stop`** — 停止余额监控。

请求体：无。

主要返回：success、message。

```json
{
  "action": "monitor.stop"
}
```

### 46. notify.get

**GET `/api/notify`** — 读取通知配置状态，URL 脱敏。

请求体：无。

主要返回：success、notify。

```json
{
  "action": "notify.get"
}
```

### 47. notify.save

**POST `/api/notify`** — 更新通知配置。

请求体：NotifyRequest，字段见前面的同名模型。

主要返回：success、message。

- type 只接受 telegram/serverchan/bark/generic。URL 留空保留旧值；更换渠道必须提供该渠道新 URL。

```json
{
  "action": "notify.save",
  "body": {
    "type": "bark",
    "url": "https://api.day.app/填写Bark设备Key",
    "chat_id": "",
    "on_alert": true,
    "on_checkin_failed": false
  }
}
```

### 48. notify.test

**POST `/api/notify/test`** — 发送一条真实测试通知。

请求体：无。

主要返回：success、message / error。

- 会发送真实通知；仅在用户要求测试通知通道时调用。

```json
{
  "action": "notify.test"
}
```

### 49. overview.get

**GET `/api/admin/overview`** — 读取全站运行概览和最近快照。

请求体：无。

主要返回：success、time、account_count、account_counts、sites、balances、checkin、lottery、monitor。

- 不触发上游余额查询；总余额只计当前仍存在的账号。返回下次签到/抽奖时间及已有状态。

```json
{
  "action": "overview.get"
}
```

### 50. protection.test

**POST `/api/protection/test`** — 探测并验证站点防护层。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `site_id` | string | 否 | 默认 "" |

请求体：无。

主要返回：success、site、domain、page_http_status、protections、solved、flaresolverr_configured。

```json
{
  "action": "protection.test",
  "query": {
    "site_id": "linxi"
  }
}
```

### 51. proxy.info

**GET `/api/system/proxy-info`** — 读取代理配置，可探测代理端口。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `probe` | boolean | 否 | 默认 false |

请求体：无。

主要返回：success、proxy、agentrouter_proxy、mihomo。

- proxy 配置只读。probe=true 实连代理 TCP 端口；环境变量配置不能经此接口修改。

```json
{
  "action": "proxy.info",
  "query": {
    "probe": false
  }
}
```

### 52. site_turnstile

**GET `/api/site/{site_id}/turnstile`** — 读取某站 Turnstile 要求与 sitekey。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、turnstile。

- 线上 action 名是 site_turnstile，使用功能清单里的这个名称。返回 turnstile.enabled/site_key/probed。

```json
{
  "action": "site_turnstile",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 53. sites.accounts.list

**GET `/api/site/{site_id}/accounts`** — 读取站点账号，含登录凭据。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、accounts。

```json
{
  "action": "sites.accounts.list",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 54. sites.accounts.save

**POST `/api/site/{site_id}/accounts`** — 完整替换某站账号桶。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | NewapiAccountItem[] | 否 | [] | 完整替换本站账号桶 |

主要返回：success。

- 完整替换某站账号数组，account 格式为 NewapiAccountItem。

```json
{
  "action": "sites.accounts.save",
  "path_params": {
    "site_id": "linxi"
  },
  "body": {
    "accounts": [
      {
        "name": "示例账号",
        "access_token": "填入目标站登录Token",
        "refresh_token": "填入目标站刷新Token",
        "user_id": ""
      }
    ]
  }
}
```

### 55. sites.balances.query

**POST `/api/site/{site_id}/query`** — 查询某站全部或指定名字的余额。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |
| query | `names` | string | 否 | 默认 "" |

请求体：无。

主要返回：success、results、summary。

- names 缺省或空字符串查询全站；英文逗号分隔筛选账号；成功结果写入今日和最新快照。

```json
{
  "action": "sites.balances.query",
  "path_params": {
    "site_id": "linxi"
  },
  "query": {
    "names": "从当前账号列表取名称"
  }
}
```

### 56. sites.checkin.info

**GET `/api/site/{site_id}/checkin/info`** — 读取各账号上游签到状态和奖励信息。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、accounts。

- ChatflowsAI 账号额外返回 period_key、next_reset_at、checked_in_at；checked_in_today 表示当前中午重置周期已签。状态查询可能续期 Token，但不会提交签到。

```json
{
  "action": "sites.checkin.info",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 57. sites.checkin.script

**POST `/api/site/{site_id}/checkin/script`** — 生成浏览器签到脚本，默认剔除今日已签账号。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：SiteScriptRequest / null；请求体可省略，字段见前面的同名模型。

主要返回：success、script、pending、total、page_url。

- 生成的 script 包含所选账号登录 Token。pending_only=true 默认剔除本轮已签，并使用核对状态时续期后的 Token。生成时该站不能正在服务器端签到。ChatflowsAI 脚本无需 Turnstile，直接在返回的 page_url 执行。

```json
{
  "action": "sites.checkin.script",
  "path_params": {
    "site_id": "linxi"
  },
  "body": {
    "pending_only": true
  }
}
```

### 58. sites.checkin.start

**POST `/api/site/{site_id}/checkin/start`** — 启动某站服务器端签到。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、message、status。

- 后台签到；用 sites.checkin.status 查询结束结果。今日已签返回 already/成功跳过。

```json
{
  "action": "sites.checkin.start",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 59. sites.checkin.status

**GET `/api/site/{site_id}/checkin/status`** — 读取某站签到任务状态。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、status。

- status.checkin_hour 是北京时间的自动签到小时；status.period 是当前周期起始日期；status.next_auto_at 是下一次计划时间，自动关闭时为 null。ChatflowsAI 默认中午 12 点重置，跨午夜仍属于同一轮。

```json
{
  "action": "sites.checkin.status",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 60. sites.checkin.sync

**POST `/api/site/{site_id}/checkin/sync`** — 核对上游签到状态并更新余额和本地进度。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| path | `site_id` | string | 是 | — |

请求体：无。

主要返回：success、results、checked_in、total、status。

- 核对上游 GET 签到状态，并写回本地进度与余额，可能续期 Token。

```json
{
  "action": "sites.checkin.sync",
  "path_params": {
    "site_id": "linxi"
  }
}
```

### 61. sites.list

**GET `/api/sites`** — 读取站点清单，可带账号数。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `with_counts` | boolean | 否 | 默认 false |

请求体：无。

主要返回：success、sites、collect_key_ready、counts?。

- with_counts=true 额外返回 counts（site_id -> 账号数）。

```json
{
  "action": "sites.list",
  "query": {
    "with_counts": true
  }
}
```

### 62. sites.patrol

**POST `/api/admin/sites/patrol`** — 立即执行站点健康巡检。

请求体：无。

主要返回：success、sites。

- 会访问上游，并可能在连续失败后关闭该站自动签到和发送已配置通知。

```json
{
  "action": "sites.patrol"
}
```

### 63. sites.probe

**POST `/api/sites/probe`** — 识别 new-api、Sub2API、ChatflowsAI 与已支持站点的协议配置。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `domain` | string | 是 | 无 | http(s)://站点域名，不带业务页面路径 |

主要返回：success、info。

- domain 带 http(s)://，只填 origin。Sub2API / ChatflowsAI 探测的 checkin_enabled=null 表示需要导入账号后再确认。ChatflowsAI 自动识别为 type=chatflows，返回 checkin_hour=12、checkin_page_path=/checkin/。
- New API 探测还会读 `/api/status` 的密码登录开关，并有限度扫描同源前端 JS，尝试识别长期续期路径及其 Cookie/会话头。`info.auth_capabilities` 会分别回报 access_token、password_login、persistent_refresh 及证据来源。静态线索不证明某账号凭据有效；访问令牌的过期时间与签到权限仍需用导入账号验证。未识别到长期续期时，可选择 token（过期后手动更新）或站点开放时使用 password；探测不登录、不提交签到。

```json
{
  "action": "sites.probe",
  "body": {
    "domain": "https://sub.100xlabs.space"
  }
}
```

### 64. sites.save

**POST `/api/sites`** — 完整替换站点注册表。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `sites` | NewapiSite[] | 否 | [] | 完整站点注册表；空数组移除所有注册项 |

主要返回：success、sites。

- 完整替换站点注册表。先 sites.list 保留完整列表，仅改目标站点后提交全部。删除注册项保留账号和签到文件。

```json
{
  "action": "sites.save",
  "body": {
    "sites": [
      {
        "id": "linxi",
        "label": "林夕公益站",
        "domain": "https://k40.shengqainbang.cn",
        "type": "sub2api"
      }
    ]
  }
}
```

### 65. solver.balance

**POST `/api/turnstile/solver/balance`** — 读取打码平台账户余额。

请求体：无。

主要返回：success、balance / error。

```json
{
  "action": "solver.balance"
}
```

### 66. solver.get

**GET `/api/turnstile/solver`** — 读取打码和 FlareSolverr 配置状态。

请求体：无。

主要返回：success、solver。

```json
{
  "action": "solver.get"
}
```

### 67. solver.save

**POST `/api/turnstile/solver`** — 更新打码和 FlareSolverr 配置。

请求体：TurnstileSolverRequest，字段见前面的同名模型。

主要返回：success、message。

- provider 为 2captcha/yescaptcha/capsolver/custom。api_key 空字符串保留旧密钥；flaresolverr_url 空字符串会清除该配置。

```json
{
  "action": "solver.save",
  "body": {
    "provider": "yescaptcha",
    "api_key": "填入打码平台APIKey",
    "base_url": "",
    "flaresolverr_url": ""
  }
}
```

### 68. solver.stats

**GET `/api/turnstile/solver/stats`** — 读取今日打码成功/失败次数。

请求体：无。

主要返回：success、stats。

```json
{
  "action": "solver.stats"
}
```

### 69. solver.test

**POST `/api/turnstile/solver/test`** — 消耗一次打码请求验证配置。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `site_id` | string | 否 | 默认 "" |

请求体：无。

主要返回：success、tested、site?、elapsed?、token_preview?、message? / error。

- 实际解一个 Token，消耗打码费用；不是免费状态查询。返回 tested=false 时未执行求解。

```json
{
  "action": "solver.test",
  "query": {
    "site_id": "linxi"
  }
}
```

### 70. token.accounts.list

**GET `/api/token/accounts`** — 读取 AnyRouter Token 账号，含 Token。

请求体：无。

主要返回：success、accounts。

```json
{
  "action": "token.accounts.list"
}
```

### 71. token.accounts.save

**POST `/api/token/accounts`** — 完整替换 AnyRouter Token 账号桶。

| body字段 | 类型 | 必填 | 默认 | 说明 |
|---|---|---|---|---|
| `accounts` | TokenAccountItem[] | 否 | [] | 完整替换Token桶 |

主要返回：success。

- 完整替换 AnyRouter Token 桶；accounts=[] 会清空该桶。

```json
{
  "action": "token.accounts.save",
  "body": {
    "accounts": [
      {
        "name": "示例Token账号",
        "access_token": "填入目标站access_token",
        "user_id": "12345"
      }
    ]
  }
}
```

### 72. token.balances.query

**POST `/api/token/query`** — 查询保存的或指定 Token 账号余额。

请求体：TokenQueryRequest / null；请求体可省略，字段见前面的同名模型。

主要返回：success、results、summary。

- body 可省略/null，读取已保存账号。即使传 accounts=[] 也会退回已保存全量；需要明确空选择时用 balances.query 的 refs=[]。

```json
{
  "action": "token.balances.query",
  "body": {
    "accounts": [
      {
        "name": "示例Token账号",
        "access_token": "填入目标站access_token",
        "user_id": "12345"
      }
    ]
  }
}
```

### 73. token.checkin

**POST `/api/token/checkin`** — 同步签到保存的或指定 Token 账号。

请求体：TokenQueryRequest / null；请求体可省略，字段见前面的同名模型。

主要返回：success、results、summary（新签/成功/总数）。

- body 可省略/null；accounts=[] 也会退回保存的全量。此端点是同步手动入口；已保存的 Token 账号也会随 AnyRouter 开关参加每日自动签到。
- AnyRouter 新版接受 NewAPI 个人访问令牌（`nap_` 前缀）：仅需填写 `name` 与 `access_token`，`user_id` 可留空；令牌至少需要 `wallet:write` 权限。余额查询 `/api/token/query` 另需 `profile:read`。

```json
{
  "action": "token.checkin",
  "body": {
    "accounts": [
      {
        "name": "示例Token账号",
        "access_token": "nap_填入NewAPI个人访问令牌",
        "user_id": ""
      }
    ]
  }
}
```

### 74. usage.history

**GET `/api/usage/history`** — 读取最近 30 天原始用量历史。

请求体：无。

主要返回：success、history。

```json
{
  "action": "usage.history"
}
```

### 75. usage.report

**GET `/api/admin/usage/report`** — 读取 1~90 天余额、API 消耗和净入账汇总。

| 位置 | 参数 | 类型 | 必填 | 默认/限制 |
|---|---|---|---|---|
| query | `days` | integer | 否 | 默认 30；最小 1；最大 90 |

请求体：无。

主要返回：success、days、total_spend、total_net_credits。

- days 为 1~90，默认 30。spend 是实际 API 消耗，net_credits 是相邻日余额和累计消耗差推算的净入账。

```json
{
  "action": "usage.report",
  "query": {
    "days": 30
  }
}
```

### 76. usage.snapshot

**POST `/api/usage/snapshot`** — 立即执行一次上游余额快照。

请求体：无。

主要返回：success、message。

- 真实查询上游并写入今日数据，不是读取旧快照。

```json
{
  "action": "usage.snapshot"
}
```

### 77. usage.today

**GET `/api/usage/today`** — 读取今日首次记录的已用量基线。

请求体：无。

主要返回：success、date、baseline。

- baseline 是今日第一次记录的 used0；今日 API 消耗=max(当前 used-used0,0)。没有基线时保留未知状态。

```json
{
  "action": "usage.today"
}
```

### 78. waf.warmup

**GET `/api/waf/warmup`** — 预热 AnyRouter WAF Cookie。

请求体：无。

主要返回：success、message。

```json
{
  "action": "waf.warmup"
}
```

## 执行流程示例

### 查询付费余额和抽奖情况

调用 `lottery.status`，path_params填site_id，query填live=true。读取
`result.upstream_accounts[].status.balance`（付费余额）、free_balance、bonus_draws、today_remaining。
本地 `result.state.accounts` 记录本周期抽奖次数、赠券消耗、免费额度消耗、paid_won/free_won和pending。

### 启动指定站点签到

先读取 `checkin.status`。调用 `checkin.start`，body.providers填目标站点ID；后台状态转为非running后，逐账号核对signed/already/failed。
今日已签的 already 是正常跳过。需要浏览器验证时，使用 `sites.checkin.script` 获取脚本，执行后用 `sites.checkin.sync` 核对。

### 修改一个账号

先 `accounts.list` 取得ref和名称；`accounts.update` 传ref、expected_name与局部account补丁。
删除用 `accounts.delete` 的refs及expected_names。其他类型内的下标可能在删除后改变，后续写操作重新获取。

### 增加/删除一个站点

先 `sites.list` 读取完整sites数组，在当前数组上只增加/删除目标项，再将完整数组传给 `sites.save`。
新增Sub2API时只给id/label/domain/type即可使用协议默认路径。新站点账号用 `accounts.add` 或 `sites.accounts.save`。

### Sub2API / ChatflowsAI 凭据恢复

林夕公益站、100x Labs 和 ChatflowsAI 账号可同时保存网页登录 `access_token`、`refresh_token` 与账号密码。
请求遇到401时先尝试refresh；若refresh token已失效，则用保存的邮箱/密码请求 `/api/v1/auth/login`，并将新access/refresh token写回账号文件后重试原请求。若站点登录启用Turnstile，需配置打码平台；二次验证登录无法由后台完成。
账号管理表格每行的编辑按钮可修改账号名称、Token、refresh token、邮箱和密码；可只保留账号密码，将access_token与refresh_token留空以便首次请求走密码登录。

### ChatflowsAI 签到

现有站点 ID 为 `chatflows`，origin 为 `https://ai.chatflowsai.com`，type 为 `chatflows`。
它使用 auth_token / refresh_token，实际签到入口是 `/checkin/`，上游 API 为 GET `/api/checkin/status` 与空体 POST `/api/checkin`。
自动签到默认每天北京时间 12 点后执行；加入新账号或服务重启会补签当前周期。当前独立签到服务没有 Turnstile。
原站页面显示每次领取 50 额度；实际金额来自 `data.amount`，不推断额度池。409 会再次核对状态，超时不重复提交 POST。
`checked_in_today` 表示当前中午重置周期已签；跨午夜仍属于同一轮。`sites.checkin.status` 返回 period/checkin_hour/next_auto_at。

```json
{
  "action": "sites.checkin.start",
  "path_params": {"site_id": "chatflows"}
}
```

账号管理、余额查询、签到状态、同步、浏览器脚本均使用现有 action，把 site_id 填为 chatflows。
ChatflowsAI 独立签到服务不接入 Sub2API 抽奖接口；既定赠券/免费额度抽奖策略用于 linxi 和 100xlabs。

### SuperAPI 签到

站点 ID 为 `superapi`，origin 为 `https://superapi.buzz`，type 为 `newapi`。
2026-11-23 公开配置确认 checkin_enabled=true、turnstile_check=false，每天北京时间0点后自动签到。
上游接口为 GET `/api/user/checkin` 读取今日状态、POST `/api/user/checkin` 空体签到。

这个站的网页登录JWT存在浏览器内存中，后台使用续期 Cookie 自动获取和轮换JWT。
登录原站后，在浏览器 F12 → Application → Cookies → https://superapi.buzz 中复制 `new_api_refresh` 的 Value。
添加账号时选择一种登录方式：Cookie 模式填写该值并设置 `auth_mode="cookie"`；账号密码模式填写 `username` 和 `password` 并设置 `auth_mode="password"`。两种方式的 `access_token` 与 `user_id` 均可留空。
Cookie 为 HttpOnly，浏览器采集书签无法读取，需从开发者工具复制。密码模式可自动登录并保存服务器返回的 JWT 和续期 Cookie；启用了二次验证的账号需使用 Cookie 模式。

```json
{
  "action": "accounts.add",
  "body": {
    "kind": "site",
    "site_id": "superapi",
    "account": {
      "name": "SuperAPI账号",
      "access_token": "",
      "user_id": "",
      "auth_mode": "cookie",
      "refresh_token": "填入原站new_api_refresh Cookie的Value"
    }
  }
}
```

JWT过期后通过 POST `/api/user/auth/refresh` 和上述Cookie续期，新JWT和轮换Cookie先保存再重试。
密码模式通过 POST `/api/user/login?turnstile=` 获取 JWT 与 HttpOnly Cookie，并在 JWT 过期后重新登录续期。
签到先核对今日状态，已签跳过；网络超时不重复提交签到POST。Cookie失效时需要重新登录原站更新。
该站使用当前Chrome指纹，已验证公开状态和签到接口可访问；其他站点的默认请求指纹为chrome131。
管理员API的签到、余额、账号管理和状态查询仍使用已有action，将site_id填写为superapi即可。

密码登录方式的完整账号管理请求如下：

```json
{
  "action": "accounts.add",
  "body": {
    "kind": "site",
    "site_id": "superapi",
    "account": {
      "name": "SuperAPI账号",
      "access_token": "",
      "user_id": "",
      "auth_mode": "password",
      "username": "SuperAPI用户名或邮箱",
      "password": "SuperAPI密码"
    }
  }
}
```

## 可直接执行的调用示例

agent 可以使用自己的 HTTP 工具，或复制下面的命令执行。认证使用前文的三个环境变量。
将下方 JSON 换成本文件任一 action 的完整 JSON 示例，即可调用相应功能。

```bash
curl --silent --show-error --max-time 300 -A 'Mozilla/5.0' \
  -u "$NEWAPI_ADMIN_USERNAME:$NEWAPI_ADMIN_PASSWORD" \
  -H 'Content-Type: application/json' \
  "$NEWAPI_API_URL/api/admin/execute" \
  --data-binary @- <<'JSON'
{
  "action": "overview.get"
}
JSON
```

也可以直接执行下面的 Python 3 示例，代码仅使用标准库。替换 `payload` 即可调用其他 action，
路径参数、查询参数和业务请求体仍分别放入 `path_params`、`query` 和 `body`。

```bash
python3 - <<'PY'
import base64
import json
import os
import urllib.error
import urllib.request

origin = os.environ.get("NEWAPI_API_URL", "http://127.0.0.1:8003").rstrip("/")
username = os.environ["NEWAPI_ADMIN_USERNAME"]
password = os.environ["NEWAPI_ADMIN_PASSWORD"]
authorization = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
payload = {"action": "overview.get"}

request = urllib.request.Request(
    origin + "/api/admin/execute",
    data=json.dumps(payload, ensure_ascii=False).encode(),
    headers={
        "Authorization": authorization,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
    },
    method="POST",
)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
try:
    response = opener.open(request, timeout=300)
except urllib.error.HTTPError as error:
    response = error
with response:
    result = json.loads(response.read())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if response.status >= 400 or result.get("success") is False:
        raise SystemExit(1)
PY
```

上述示例会输出完整响应。批量结果仍须逐项检查，后台任务仍须通过对应状态 action 确认完成。
`OPTIONS /api/collect` 返回 HTTP 204 空响应，用 HTTP 工具按状态判断，无需 JSON 解析。

## 更新接口信息

本文件是生成时的完整快照。运行中的清单为 `GET /api/admin/capabilities`，schema为 `GET /api/admin/schema`。
新增接口或字段与本文不同，以这两个实时入口为准。调用已有明确授权的操作不重复请求确认；缺少必要参数时先查询可查询的信息，再向使用者补齐关键输入。
