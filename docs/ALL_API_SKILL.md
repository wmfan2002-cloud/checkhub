# New API Manager — Agent API

这份文件是精简操作指南，不重复维护所有路由和字段。**完整、当前有效的 API 清单和参数以服务返回的 capabilities 与 OpenAPI 为准**；新增接口不需要继续扩写本文。

## 连接与认证

| 项目 | 值 |
|---|---|
| 公网地址 | `https://your-checkin-domain.example`（部署后替换为自己的域名） |
| 同机地址 | `http://127.0.0.1:8003` |
| 推荐认证 | HTTP Basic，使用管理后台用户名和密码 |
| Bearer 认证 | `POST /api/login` 登录后取得 |
| 请求头 | `User-Agent: Mozilla/5.0`；JSON 请求另加 `Content-Type: application/json` |

管理员密码应通过安全的环境变量或密钥管理传给 agent，不能写入本文、命令历史或日志。

```bash
export NEWAPI_API_URL="https://your-checkin-domain.example"
export NEWAPI_ADMIN_USERNAME="管理员用户名"
export NEWAPI_ADMIN_PASSWORD="管理员密码"

curl -fsS -A 'Mozilla/5.0' \
  -u "$NEWAPI_ADMIN_USERNAME:$NEWAPI_ADMIN_PASSWORD" \
  "$NEWAPI_API_URL/api/admin/capabilities"
```

## 动态 API 目录

调用前先查 `GET /api/admin/capabilities`，按返回的 `action`、`method`、`path` 和 `request_body` 选择接口。字段不清楚时读取 `GET /api/admin/schema`。这两项是全量接口目录的唯一维护来源。

所有业务 action 也可通过 `POST /api/admin/execute` 调用。参数分开放入 `path_params`、`query`、`body`：

```bash
curl -fsS -A 'Mozilla/5.0' \
  -u "$NEWAPI_ADMIN_USERNAME:$NEWAPI_ADMIN_PASSWORD" \
  -H 'Content-Type: application/json' \
  "$NEWAPI_API_URL/api/admin/execute" \
  --data '{"action":"sites.checkin.start","path_params":{"site_id":"linxi"}}'
```

统一入口的基本形状为：

```json
{
  "action": "accounts.list",
  "path_params": {},
  "query": {},
  "body": null
}
```

查看账号时默认不返回凭据。需要账号 `ref` 时使用 `accounts.list`；只有明确获准的凭据管理任务才请求 `include_secrets=true`。

## 常用 action

| 用途 | Action |
|---|---|
| 总览、接口目录、参数 schema | `overview.get`、`GET /api/admin/capabilities`、`GET /api/admin/schema` |
| 账号增删改查、导入导出、去重 | `accounts.list/add/update/delete/import/export/dedupe` |
| 余额查询和最新余额 | `balances.query`、`balances.latest` |
| 站点和站点账号 | `sites.list/save/probe`、`sites.accounts.list/save` |
| 站点余额与签到 | `sites.balances.query`、`sites.checkin.start/status/info/sync` |
| 全局签到与设置 | `checkin.start/status`、`checkin.settings.get/save` |
| 抽奖 | `lottery.settings.get/save`、`lottery.status/start/stop/history` |
| API 密钥 | `keys.list/create/delete` |
| 用量、余额监控 | `usage.today/history/report/snapshot`、`monitor.start/status/stop` |
| 通知、代理、防护、打码 | `notify.get/save/test`、`proxy.info`、`protection.test`、`solver.get/save/test/balance` |

以上只是常用索引；以 capabilities 的实时返回为准。REST 路由可直接调用，参数定义见 OpenAPI。

## 操作约定

- HTTP 200 不代表业务成功；检查 `success`，批量请求还要检查各账号/来源的结果。
- 启动签到、抽奖或监控只表示任务已启动；继续查状态，直到 `running=false` 再汇报结果。
- 写入前先读取当前状态。`sites.save`、`sites.accounts.save` 和账号全量导入会替换整个列表；只做局部修改时使用相应的 add/update/delete action。
- `ref` 如 `site:linxi:0` 会随列表增删而改变。每次写操作前重新读取 `accounts.list`，并用 `expected_name` / `expected_names` 防止改错账号。
- 超时后先查任务状态、抽奖历史或账号列表，确认上次操作结果后再重试，避免重复签到、重复抽奖或重复建密钥。
- `401` 检查认证；`422` 按 OpenAPI 修正字段；`409` 重新读取 ref 或任务状态。统一入口还应检查响应中的 `result.success`。

## 账号与站点要点

常用站点 ID：`mengmaai`、`runtk`（`https://runtk.pro`）、`linxi`、`gogogo`、`100xlabs`、`chatflows`、`superapi`、`freegg`。运行时以 `sites.list` 为准。

`sites.probe` 对 New API 会组合检查公开 `/api/status` 和同源前端脚本，以发现密码登录开关、JWT 长期续期路由以及 Cookie/会话头凭据。`info.auth_capabilities` 附证据来源；静态发现不等于账号级认证验证。短期 `access_token` 是否可签到需通过该账号验证；没有检测到 refresh 协议时，过期后需要更新 Token，或在站点允许时用账号密码重登。

New API `nap_` 个人访问令牌的 API 密钥权限分为 `api_key:read`（列表）、`api_key:reveal`（查看完整密钥）和 `api_key:write`（创建/删除）。本项目密钥页会自动取全量值；若仍脱敏，检查令牌是否具备前两项。授权界面可选择的权限有限时，读取完整密钥只需授予 `api_key:read` 与 `api_key:reveal`；不要为此额外授予写权限。

| 账号类型 | 主要凭据 |
|---|---|
| AnyRouter Token / Cookie | `access_token` / `cookies.session` |
| AgentRouter | 账号密码 |
| Sub2API（林夕、轻享AI、100x Labs 等） | 网页 Token/refresh token；可保存邮箱和密码作 refresh 失效后的恢复登录 |
| ChatflowsAI | 网页 Token/refresh token；可保存邮箱和密码作 refresh 失效后的恢复登录 |
| SuperAPI | `new_api_refresh` Cookie；也支持账号密码模式 |
| FreeGG | `new_api_refresh` Cookie；`access_token` 可留空 |

SuperAPI / FreeGG 的 HttpOnly Cookie 无法由普通书签脚本读取。登录目标站后，在浏览器开发者工具的 Application → Cookies 中复制 `new_api_refresh` 的 Value。Cookie 续期只能延长有效会话，不能修复 GitHub OAuth 或恢复被撤销的登录。

账号管理表格每行都有编辑按钮，可修改该账号的登录 Token、refresh token、邮箱和密码；同一界面也可修改 AnyRouter Cookie、Token 与 AgentRouter 账号。

添加账号时先按网站选择 `AnyRouter`、`AgentRouter` 或具体接入站点；AnyRouter 再选择访问令牌（Token）或 Session Cookie。不要只凭 Token/Cookie 类型猜账号属于哪个网站。

AnyRouter 新版签到使用 NewAPI 内置接口；可在 Token 账号中填写 `nap_` 个人访问令牌，`user_id` 留空，令牌授予 `wallet:write`。已保存的 Token 账号会随 AnyRouter 每日自动签到开关执行；余额查询另需 `profile:read`。

余额中的 `quota` 是当前剩余额度，`used` 是累计已用量。Sub2API 的余额合计包含免费与付费额度；额度池明细读取抽奖 live 状态。

## 签到与抽奖

- 所有账号可在账号管理编辑窗设置 `checkin_time`（`HH:MM`，北京时间）；留空沿用默认时间，普通账号默认 `00:00`，ChatflowsAI 站点账号默认 `12:00`。自动任务每 15 秒检查，站点账号的自定义时间早于站点重置时刻时，会排在该周期次日执行。
- AnyRouter 与通用站点的自动签到按最多 5 个账号一批错开启动（账号间至少 5 秒，批次间 20 秒）；AgentRouter 保留其配置的账号间隔。重启或新增账号后只补执行当前周期内时间已到且尚未完成的账号。
- Sub2API 签到按账号登录状态处理 Turnstile；缺少求解器时使用状态接口提供的浏览器流程。
- MengMa AI 使用 Sub2API 登录/余额认证，签到为 `POST /api/v1/checkin/checkin`，盲盒为 `POST /api/v1/checkin/draw`。盲盒只消耗签到发放的机会，不扣余额；自动盲盒每分钟检查可用次数。超时请求保持待确认，不会重发无幂等键的抽奖请求。
- RunToken（`runtk`）是缺少公开 `version` 字段的 New API 二开站；探测会按已核实的域名和状态结构识别。支持普通 New API API Key/访问令牌及账号密码，刷新会话使用 `X-Auth-Session`。站点公告警告批量脚本签到可能导致封禁，因此自动签到默认关闭。
- 轻享AI (`gogogo`) 使用与林夕相同的 Sub2API 邮箱密码登录、refresh token 续期与每日签到流程；该站未接入抽奖。
- FreeGG 当前适配进入 `/profile` 前后对比余额：余额上升才判成功，未变化时再查月度状态确认是否已签；不发送签到 POST，也不预求 Turnstile。状态和余额均不能确认时保留失败/未确认。该站当前设置接口曾返回 `Check-in feature is not enabled`，下一轮自动任务会再次验证。
- 自动抽奖采用已配置的赠券优先、免费额度其次策略。启动前后查 `lottery.status`；`uncertain` 请求先查上游 history，不要直接换新请求标识。

FreeGG 的操作说明和当前流程见 [docs/freegg.md](freegg.md)。如需获取完整接口列表，不要在本文件复制粘贴路由表，直接调用 `/api/admin/capabilities` 和 `/api/admin/schema`。
