# Sub2API 每日签到

支持林夕公益站 `https://k40.shengqainbang.cn`、100x Labs `https://sub.100xlabs.space`，
以及使用同一套签到接口的 Sub2API 站点。另支持 ChatflowsAI 的独立签到服务。

| 站点 | 配置类型 | 签到页面 | 默认自动签到时间（北京时间） |
|---|---|---|---|
| MengMa AI | `sub2api` | `/checkin` | 每天 0 点后 |
| 林夕公益站 / 100x Labs | `sub2api` | `/check-in` | 每天 0 点后 |
| ChatflowsAI | `chatflows` | `https://ai.chatflowsai.com/checkin/` | 每天 12 点后 |

在「站点管理」使用快速填入按钮，或填写域名并选择 **Sub2API / ChatflowsAI**。探测会自动识别协议。
在「账号管理」添加「站点账号」，选择相应站点，填写网页登录 Token。也可通过采集书签导入。

MengMa AI 仍使用 Sub2API 网页登录与余额接口，但签到和盲盒使用独立路由；接入时使用站点管理的
「MengMa AI」快速填入。项目自动检查 `/api/v1/checkin/status`，签到调用空体 POST
`/api/v1/checkin/checkin`，盲盒调用空体 POST `/api/v1/checkin/draw`。

## 导入账号

Sub2API 签到使用网页登录 JWT，API 调用密钥无法代替它。登录目标站后，在浏览器开发者工具的
Application / Local Storage 中读取以下字段，填写到账号表单：

| 浏览器存储 | 账号字段 | 用途 |
|---|---|---|
| `auth_token` | `access_token` | 网页接口鉴权 |
| `refresh_token` | `refresh_token` | 登录 Token 过期时自动续期，推荐填写 |
| `auth_user` 中的 `id` | `user_id` | 可选；采集书签会自动读取 |

也可以在账号管理表单中填写登录邮箱/用户名和密码，作为 refresh token 失效时的恢复凭据。
建议保留 access token/refresh token 和账号密码：正常情况先轮换 refresh token；上游明确拒绝
refresh token 时再用账号密码登录，并将新的一对 token 保存回站点账号文件。ChatflowsAI 和林夕目前
公开设置未启用 Turnstile；100x Labs 登录可能要求 Turnstile，需在设置页配置打码平台才能服务器登录。

在「站点管理 → 采集 Token」复制书签脚本，保存为浏览器书签。登录目标站后点击书签，
可导入 access token/refresh token。采集服务需配置 `COLLECT_KEY`，并能从目标站的 HTTPS 页面访问。
手动填写和 JSON 导入无需启用采集服务。登录密码只保存在已被 Git 忽略的站点账号文件中。
账号表格每一行的编辑按钮可单独更新该账号的 Token、refresh token、邮箱和密码。

## 签到与验证

「签到中心」展示每个站点的独立状态。每个账号可在「账号管理」编辑弹窗设置 `HH:MM` 北京时间；
留空沿用默认值：普通站点为 00:00，ChatflowsAI 为 12:00。站点账号若设置的时间早于站点重置时刻，
会安排在该重置周期开始后的次日执行。自动调度每 15 秒检查一次，站点签到在计划时间后预留 10 秒。
AnyRouter 与普通站点的自动任务最多每批启动 5 个账号，相邻账号至少错开 5 秒，批次之间等待 20 秒；
AgentRouter 继续沿用其账号间隔设置。新增账号和服务重启时，会补执行当前周期内计划时间已到的账号。
同周期已经完成的账号不会重复启动。
签到前读取 `/api/v1/check-in/status`，已签账号直接跳过，不消费验证码。

MengMa AI 签到本身会向余额发放随机奖励与盲盒次数。签到中心的盲盒自动开关默认关闭；开启后
每分钟检查一次可用的签到赠送次数，开盒只消耗次数，不扣余额。单次请求超时会记为待确认并停止该账号的自动重试，避免不支持幂等键的盲盒接口重复扣次数。

是否需要 Turnstile 以账号的 `turnstile_required` 为准。需要验证时可以在设置页配置现有
打码平台，让服务器自动签到；也可以生成浏览器脚本，在目标站 `/check-in` 页完成验证，
然后回项目同步状态。浏览器脚本的 Token 会在生成前从服务端重新读取，以使用最新的续期结果。

2026-11-23 的公开设置中，林夕站关闭 Turnstile，100x 站开启 Turnstile。公开设置不能证明
某个账号的签到已开启或已经完成，实际执行以登录后的签到状态为准。

## 协议与统计

| 方法 | 默认路径 | 用途 |
|---|---|---|
| GET | `/api/v1/settings/public` | 公开设置与站点识别 |
| GET | `/api/v1/auth/me` | 账号资料与余额 |
| POST | `/api/v1/auth/refresh` | 登录 Token 续期 |
| GET | `/api/v1/check-in/status` | 当日签到状态 |
| POST | `/api/v1/check-in` | 签到，JSON 体为 `{turnstile_token: "..."}` |
| GET | `/api/v1/usage/dashboard/stats` | 累计实际消耗 |

响应采用 `{code: 0, message, data}`，鉴权使用 `Authorization: Bearer <网页登录 Token>`。
签到成功与已签通过 `data.already_checked_in` 区分。奖励信息保留免费/付费额度池。

余额按 `balance + free_balance` 合计；累计已用取 `total_actual_cost`，金额已是美元，
无需除以 new-api 的配额单位。余额结果复用今日用量和最新余额快照。API 密钥管理仍在原站进行。

续期和密码登录按账号加锁，避免并发消费同一个刷新 Token。新 access/refresh Token 写回账号文件后
才重试原请求。网络超时和验证码失败不会自动重复提交签到 POST。

## ChatflowsAI 独立签到

站点 origin 是 `https://ai.chatflowsai.com`，本项目站点 ID 为 `chatflows`。
2026-11-23 核对的站点菜单 ID 是 `daily-checkin`，外层页面为 `/custom/daily-checkin`，
实际嵌入 `/checkin/`。该页显示每天北京时间 12 点重置、每次免费领取 50 额度；
实际奖励金额以签到响应的 `data.amount` 为准，不推断它属于免费或付费额度池。

它使用相同的 `auth_token` / `refresh_token`，但签到接口不同：

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/api/checkin/status` | `can_checkin`、`period_key`、`next_reset_at`、`checked_in_at` |
| POST | `/api/checkin` | 无请求体签到；成功读取 `data.amount` |

`can_checkin=false` 表示本轮已领，直接跳过。POST 返回 409 时重新读取状态确认已签，
网络超时不重复提交 POST。该独立服务当前没有 Turnstile，登录页面的验证配置不用于签到。
中午周期跨午夜仍有效；本项目状态接口的 `period` 和 `next_auto_at` 会标明当前周期和下次计划时间。

自动执行、同步状态、余额查询、账号采集及浏览器脚本均可通过现有管理员 API 调用：
把对应 action 的 `path_params.site_id` 填为 `chatflows`。账号尚未导入时不会发起签到。

## 自动抽奖

签到中心提供自动抽奖开关、启动/停止、每日次数上限及日志。策略为先使用 `bonus` 赠券，
赠券用完后使用 `free` 免费额度，每次都重新检查上游剩余次数、费用和余额。
默认每天 12 点之后执行、每日最多 10 次、免费余额保留 0；中奖获得的付费额度记录在结果中。

两站 2026-11-23 的次数重置时间均为 12 点，林夕每次扣 88 免费额度，100x 每次扣 200。
以原站接口当时返回的费用和上限为准。原站随机决定奖励，自动任务负责按策略提交请求。

运行前持久化请求标识，超时后同周期复用同一标识核对结果。停止请求在当前请求结束后生效。
管理 API 和 agent 调用方法见 [完整操作 Markdown](ALL_API_SKILL.md)。
