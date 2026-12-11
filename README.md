# New API Balance Manager

批量管理 [new-api](https://github.com/QuantumNous/new-api) 系站点的账号：余额查询、每日签到、用量记录、API 密钥管理，自带 Web UI。

按业务域拆分的 FastAPI 后端 + React / Vite 前端，离线测试全假数据驱动；未构建时可使用旧版单页界面。

项目仓库：[wmfan2002-cloud/checkhub](https://github.com/wmfan2002-cloud/checkhub)。

## 功能

- **余额查询**：批量并发查询各站点账号余额与已用量，Chrome TLS 指纹（curl_cffi）访问；账号页可按单个账号 / 选中账号单独查询，不必每次重查全部
- **每日签到**：定时快照、自动签到、签到状态面板；开启 Turnstile 的站点可配打码平台在服务器端全自动签到（详见 [docs/protection.md](docs/protection.md)）
- **自动抽奖**：Sub2API 站点每日定时抽奖，赠券优先，再使用免费额度；次数与保留额度可配置，记录已获付费额度和运行日志
- **管理员 API**：所有业务接口支持管理员账号密码（HTTP Basic）或 Bearer；提供统一 action 入口、完整功能清单、账号导入导出/去重及标准库客户端（[Agent 操作文档](docs/ALL_API_SKILL.md)）
- **防护突破**：Turnstile 打码（2Captcha/YesCaptcha/CapSolver 兼容）、CF 边缘质询（FlareSolverr）、阿里云 WAF 挑战求解；请求撞防护自动过验重试
- **用量记录**：每日 0 点快照写入 `daily_usage.json`，保留 90 天，前端展示今日用量与历史
- **API 密钥管理**：列出 / 新建 / 删除各账号的 API Key（new-api「令牌」），完整密钥展示与批量复制，结果落缓存
- **监控告警**：可配置间隔检查余额，低于阈值 SMTP 邮件 / Telegram / Server酱 / Bark webhook 告警（去重），签到失败可推送
- **站点管理**：跑 new-api 的站点在 Web UI 填域名探测后接入；探测公开密码登录设置与前端长期会话续期协议，账号可选短期 Token、长期会话凭据或密码登录；定期巡检并在连续失联时暂停签到

RunToken（焕新版，`runtk.pro`）是 `/api/status` 不公布 version 的 New API 二开站，已提供快速接入；探测会使用站点域名和状态结构识别，并配置 `X-Auth-Session` 长期会话续期。其自动签到默认关闭。

### 支持的账号类型

| 类型 | 认证方式 | 说明 |
|---|---|---|
| AnyRouter | access_token / `nap_` 权限令牌 / session cookie | 传统查询账号与 NewAPI 权限访问令牌均可用于签到；账号凭据由本地配置文件保存 |
| 通用 new-api 站点 | 短期 access_token / 站点长期会话凭据 / 账号密码 | 填域名探测后按站点公布的能力选择；Token 签到权限仍需账号级验证 |
| AgentRouter | 用户名 + 密码 | 仅支持账密登录的站点；登录即签到 |
| Sub2API（MengMa AI / 林夕公益站 / 轻享AI / 100x Labs 等） | 网页登录 Token + refresh_token 或账号密码 | 独立签到与盲盒、Token 自动续期、免费/付费余额合计，见 [docs/sub2api.md](docs/sub2api.md) |
| ChatflowsAI | 网页登录 Token + refresh_token | 独立签到服务，每天北京时间 12 点后自动领取，见 [docs/sub2api.md](docs/sub2api.md#chatflowsai-独立签到) |
| SuperAPI | `new_api_refresh` Cookie，或账号密码 | JWT 自动获取/续期、每日 0 点签到，见 [完整操作说明](docs/ALL_API_SKILL.md#superapi-签到) |
| FreeGG | `new_api_refresh` Cookie | 自动访问 `/profile`，以签到前后余额增长确认成功，无需打码平台；Cookie 自动续期，见 [FreeGG 接入说明](docs/freegg.md) |
| 带阿里云 WAF 的站点 | access_token / session cookie | 自动求解 `acw_sc__v2` 挑战（需本地代理） |

## 快速开始

```bash
git clone https://github.com/wmfan2002-cloud/checkhub.git
cd checkhub

# 依赖
uv sync

# 配置（可选：不配置则首次启动自动生成随机密码并写入 .env）
cp .env.example .env

# 启动
python balance_server.py
# 或
uvicorn balance_server:app --host 0.0.0.0 --port 8003
```

打开 `http://127.0.0.1:8003`，用 `.env` 里的账号登录，在「账号管理」里添加账号即可。

## 配置（.env / 环境变量）

| 变量 | 默认 | 说明 |
|---|---|---|
| `AUTH_USERNAME` | `admin` | Web UI 登录用户名 |
| `AUTH_PASSWORD` | 自动生成 | Web UI 登录密码；未设置时首次启动生成随机密码写回 `.env` 并打印 |
| `UPSTREAM_PROXY` | `http://127.0.0.1:7890` | 访问 anyrouter 与各 new-api 站点的出口。**显式设为空值（`UPSTREAM_PROXY=`）表示全程直连** —— 服务器出口在墙外时用这个，因为浏览器指纹（curl_cffi impersonate）叠加代理在部分节点上会 TLS 握手失败 |
| `AGENTROUTER_PROXY` | `http://127.0.0.1:7890` | agentrouter.org 专用出口，**不跟随 `UPSTREAM_PROXY`**：它前面是阿里云 WAF，机房 IP 直连只会拿到 challenge 页（余额查询报「登录响应不是 JSON」），必须走代理 |
| `AGENTROUTER_DOMAINS` | `https://agentrouter.org,https://ps.air-outer.com` | AgentRouter 登录/签到的域名池，逗号分隔、第一个是主域。主域不可达 / 被 WAF 拦 / 5xx 时自动按顺序切到备用域（两者是同一套后端）；某个域名成功后，后续请求优先用它 |
| `HTTPS_PROXY` / `HTTP_PROXY` | 同 `UPSTREAM_PROXY` | 兼容写法，`UPSTREAM_PROXY` 未设置时回落读这两个 |
| `MIHOMO_GROUP` | 空 | mihomo 代理分组名，设置后启用出口轮换（避开按出口 IP 的限流） |
| `MIHOMO_CONFIG` | `~/mihomo/config.yaml` | mihomo 配置路径（读 controller 地址与 secret） |

环境变量优先于 `.env`。

## 运行时数据（都在本地，不入库）

| 文件 | 内容 |
|---|---|
| `new_accounts_config.json` | 账号列表（access_token 方式） |
| `saved_config.json` | 账号列表（cookie 方式）+ 邮箱 + 监控配置 |
| `<站点>_accounts.json` | 各 new-api 站点账号 |
| `agentrouter_sessions.json` | 登录 session 缓存 |
| `daily_usage.json` | 每日用量快照（90 天） |
| `latest_balances.json` | 每个账号最后一次成功查到的余额（只留最新一条，不存历史） |
| `keys_cache.json` | API 密钥列表缓存 |
| `newapi_sites.json` / `checkin_settings.json` / `*_checkin_state.json` | 站点清单 / 签到设置 / 签到状态 |
| `*_lottery_state.json` | 各站点抽奖状态、结果及待确认请求标识 |

## 测试

```bash
python -m pytest tests/ -q --ignore=tests/test_waf.py   # 后端，全假数据驱动，不发上游请求
node tests/test_site_frontend.mjs                        # 旧版单页前端的离线测试
node tests/test_usage_stats.mjs                          # 新前端纯计算层（余额 / 消耗 / 入账口径）
node tests/test_site_domain.mjs                          # 站点域名规范化（协议头补全 / 末尾斜杠）
node tests/test_query_keys.mjs                           # react-query 的 queryKey ↔ queryFn 一致性
node tests/test_latest_balances.mjs                      # 最新余额快照的铺底/合并（已删账号、跨天）
node tests/test_sub2api_frontend.mjs                     # Sub2API 浏览器签到、Token 采集与 JSON 往返
node tests/test_server_script.mjs                        # new-api / Sub2API / ChatflowsAI 的服务器生成脚本
```

## 开发

```bash
pnpm --dir frontend install && pnpm --dir frontend build   # 前端（Vite + React 19），产物由 FastAPI 托管
```

服务端按业务域拆分在 `server/` 包（config/common 基础设施 + keys/usage/monitor/
protection/turnstile/notify/sites/sub2api/chatflows/newapi_jwt/lottery/admin/mihomo/agentrouter/cookies 各域），`balance_server.py`
是应用装配壳（app、鉴权中间件、lifespan、路由挂载）。新增功能按域落位：
纯逻辑进 `server/<域>.py`，端点用该域的 router 注册，跨域引用经 `bs.<名字>` 晚绑定
（见 docs/refactor-plan.md 的过渡约定）。人机校验与防护见 docs/protection.md。

## 说明

- 接口行为参考 [docs/API_REFERENCE.md](docs/API_REFERENCE.md)（基于 new-api `quota-currency-unit` 分支整理）
- 本项目与上述任何站点无关，仅供个人学习研究。请遵守目标站点的服务条款，滥用（批量注册、绕过风控牟利等）产生的后果由使用者自负

## License

[MIT](LICENSE)
