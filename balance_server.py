"""
AnyRouter 余额查询服务
使用 FastAPI + curl_cffi（模拟 Chrome TLS 指纹 + 求解 acw_sc__v2 挑战）绕过阿里云 WAF 查询账号余额
"""

import asyncio
import contextlib
import hmac
import json
import os
import re
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel

from server.auth import is_admin_request
from server.common import (  # noqa: E402
	_atomic_write_json,
	_background_tasks,
	_get_cffi_session,
	_read_json_cached,
	_read_json_models,
	_spawn,
	_UPSTREAM_POOL,
)

# ===== 基础设施与配置（已迁至 server/config.py / server/common.py）=====
# 常量与无状态工具的唯一住所迁移至 server 包；此处重导出保持 bs.<名字> 兼容
# （测试 patch bs.X / 域模块过渡期读 bs.X 均继续有效）。config 导入即加载 .env。
from server.config import (  # noqa: E402
	_LOCAL_PROXY,
	_PROXY,
	_AGENTROUTER_PROXY,
	AGENTROUTER_DOMAINS,
	AGENTROUTER_SESSION_FILE,
	AGENTROUTER_SESSION_TTL,
	AGENTROUTER_ACCOUNTS_FILE,
	ANYROUTER_CHECKIN_STATE_FILE,
	ANYROUTER_CONCURRENCY,
	CHECKIN_MAX_DELAY,
	CHECKIN_MIN_DELAY,
	CHECKIN_STATE_FILE,
	CHECKIN_SETTINGS_FILE,
	CONFIG_FILE,
	KEYS_CACHE_FILE,
	KEYS_CACHE_MAX_AGE,
	LATEST_BALANCES_FILE,
	MIHOMO_CONFIG_FILE,
	MIHOMO_GROUP,
	MIHOMO_NODE_SKIP,
	NEW_ACCOUNTS_FILE,
	NEWAPI_CONCURRENCY,
	NEWAPI_SITES_FILE,
	USAGE_FILE,
	WAF_CACHE_TTL,
	TOKEN_LIST_PATH,
	TOKEN_PAGE_SIZE,
	USER_AGENT,
)
from server.notify import (  # noqa: E402
	NotifyRequest,
	_mask_secret,
	get_notify,
	get_notify_config,
	notify_configured,
	notify_router,
	save_notify,
	send_webhook_notify,
	test_notify,
)

# ===== 防护/打码/通知（已迁至 server/protection.py、server/turnstile.py、server/notify.py）=====
# 过渡期约定：域模块函数体内晚绑定 bs.<名字>；这里重导出保持 bs.<名字> 兼容。
from server.protection import (  # noqa: E402
	_ALIYUN_WAF_COOKIE_NAMES,
	_CF_CHALLENGE_BODY_RE,
	_ESA_DENY_RE,
	_WAF_MASK,
	_WAF_POS,
	_WAF_CHALLENGE_RE,
	_protection_locks,
	_solve_acw_sc_v2,
	detect_protection,
	ensure_protection_cookies,
	get_flaresolverr_url,
	probe_page_protection,
	protection_cache,
	protection_router,
	protection_test,
	solve_aliyun_waf,
	solve_cf_challenge,
)
from server.turnstile import (  # noqa: E402
	TURNSTILE_SOLVER_PRESETS,
	TURNSTILE_SOLVER_POLL_INTERVAL,
	TURNSTILE_SOLVER_TIMEOUT,
	_TURNSTILE_SOLVER_SEM,
	_solve_turnstile_token_raw,
	_solver_stats,
	_solver_stats_bump,
	get_turnstile_solver_config,
	solve_turnstile_token,
	solver_balance,
	solver_stats,
	TurnstileSolverRequest,
	turnstile_solver_status,
	save_turnstile_solver,
	test_turnstile_solver,
	turnstile_router,
)


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI):
	"""应用生命周期。startup 逻辑在文件尾部的 startup_event() 里（此处引用后定义的函数没问题，
	真正执行时机是事件循环启动后）。@app.on_event('startup') 已弃用，统一走 lifespan。
	"""
	await startup_event()
	yield


app = FastAPI(title='New API Balance Manager', lifespan=_lifespan)
app.include_router(protection_router)
app.include_router(turnstile_router)
app.include_router(notify_router)

# 认证配置：从环境变量或 .env 读取（.env 已被 gitignore，别提交真实密码）。
# 未设置 AUTH_PASSWORD 时自动生成随机密码写回 .env —— 开箱即用且每次部署都不同。
AUTH_USERNAME = os.environ.get('AUTH_USERNAME') or 'admin'
AUTH_PASSWORD = os.environ.get('AUTH_PASSWORD') or ''

# 书签采集密钥：/api/collect 的防滥用口令（登录后从「站点管理」复制书签脚本时内嵌）
# 未设置时采集端点禁用
COLLECT_KEY = os.environ.get('COLLECT_KEY') or ''
if not AUTH_PASSWORD:
	AUTH_PASSWORD = uuid.uuid4().hex + uuid.uuid4().hex[:8]
	try:
		with (Path(__file__).parent / '.env').open('a', encoding='utf-8') as f:
			f.write(f'\nAUTH_PASSWORD={AUTH_PASSWORD}\n')
		print(f'[AUTH] .env 未设置 AUTH_PASSWORD，已自动生成并写入 .env（密码看 .env 文件，别让它进日志）。用户名: {AUTH_USERNAME}')
	except OSError:
		print(f'[AUTH] 未设置 AUTH_PASSWORD 且 .env 不可写，本次使用随机密码（重启会变）: {AUTH_PASSWORD}')
TOKEN_EXPIRE_SECONDS = 2592000  # 30 天

active_tokens: dict = {}


class LoginRequest(BaseModel):
	username: str
	password: str


@app.post('/api/login')
async def login(req: LoginRequest):
	# hmac.compare_digest 常数时间比较，消除密码校验的时序侧信道
	if not hmac.compare_digest(req.username.encode(), AUTH_USERNAME.encode()) or not hmac.compare_digest(
		req.password.encode(), AUTH_PASSWORD.encode()
	):
		return {'success': False, 'message': '用户名或密码错误'}
	token = str(uuid.uuid4())
	active_tokens[token] = time.time() + TOKEN_EXPIRE_SECONDS
	return {'success': True, 'token': token, 'expires_in': TOKEN_EXPIRE_SECONDS}


@app.post('/api/logout')
async def logout(request: Request):
	auth_header = request.headers.get('Authorization', '')
	if auth_header.startswith('Bearer '):
		token = auth_header[7:]
		active_tokens.pop(token, None)
	return {'success': True}


@app.get('/api/check-auth')
async def check_auth(request: Request):
	return {'authenticated': is_admin_request(request)}


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
	path = request.url.path
	# /api/collect 免登录：书签脚本在站点页面上下文调用，靠 COLLECT_KEY 防滥用
	if path in ('/', '/api/login', '/api/logout', '/api/check-auth', '/api/collect') or not path.startswith('/api'):
		response = await call_next(request)
		if path.startswith('/api'):
			response.headers['Cache-Control'] = 'no-store'
		return response
	if not is_admin_request(request):
		headers = {'WWW-Authenticate': 'Basic realm="New API Manager", charset="UTF-8"'} if request.headers.get('Authorization', '').lower().startswith('basic ') else None
		return JSONResponse(status_code=401, content={'success': False, 'error': '管理员认证失败，请使用账号密码或有效 Bearer Token'}, headers={**(headers or {}), 'Cache-Control': 'no-store'})
	response = await call_next(request)
	response.headers['Cache-Control'] = 'no-store'
	return response




# ========== AgentRouter 登录域（已迁至 server/agentrouter.py） ==========
# 过渡期约定同前：域模块函数体内晚绑定 bs.<名字>；登录端点暂留主文件（块E 收口）。
# _agentrouter_session/_agentrouter_key_sessions 暂居 server/keys.py，块E 归并到本域。
from server.agentrouter import (  # noqa: E402
	_FATAL_LOGIN_MARKS,
	_login_balance_one,
	_run_with_rotation,
	_session_expiry_info,
	_sign_in_one,
	_query_login_balances,
	checkin_gap_seconds,
	LoginAccountItem,
	agentrouter_block_reason,
	agentrouter_domains,
	agentrouter_login,
	agentrouter_preferred_domain,
	agentrouter_real_balance,
	agentrouter_session_domain,
	agentrouter_router,
	add_checkin_log,
	load_checkin_state,
	load_login_accounts,
	login_accounts_balances,
	login_checkin_fast,
	login_checkin_start,
	login_checkin_status,
	login_checkin_stop,
	query_balance_login,
	query_login_accounts,
	run_login_checkin,
	save_checkin_state,
	save_login_accounts,
	sign_in_login,
	start_login_checkin,
	get_login_accounts,
)

# agentrouter / mihomo / sites 三个 router 迁出时漏了挂载，其下 19 个端点在 HTTP 层根本
# 不存在，请求全部落进文件末尾的 SPA 兜底路由、回一个「未知接口」404：AgentRouter 全部功能、
# 站点的账号/查询/签到/添加、代理诊断都不可用。测试是直接调函数的，绕过了路由，所以没发现。
# 必须在兜底路由 `/{full_path:path}` 注册之前 include —— FastAPI 按注册顺序匹配。
app.include_router(agentrouter_router)


ANYROUTER_CONFIG = {
	'domain': 'https://anyrouter.top',
	'login_path': '/login',
	'user_info_path': '/api/user/self',
	'sign_in_path': '/api/user/checkin',
	'api_user_key': 'new-api-user',
	'waf_cookie_names': ['acw_tc', 'cdn_sec_tc', 'acw_sc__v2'],
}

AGENTROUTER_ORG_CONFIG = {
	'domain': 'https://agentrouter.org',
	'login_path': '/api/user/login?turnstile=',
	'user_info_path': '/api/user/self',
	'sign_in_path': '/api/user/sign_in',
}

# ========== 通用 new-api 站点 ==========
# gorouter.app / tabitoken.com 这类站点跑的都是较新版 new-api，接口完全同构，只有域名不同，
# 所以不再为每个站点写一份代码，而是由 newapi_sites.json 驱动。与 anyrouter 的差异（均已实测）：
#   1. 签到接口是 POST /api/user/checkin（旧的 /api/user/sign_in 返回 404），奖励区间由站点配置
#   2. GET /api/user/checkin 额外返回签到配置与历史（enabled / min_quota / max_quota / stats）
#   3. 站点在 Cloudflare 后而非阿里云盾，无需 WAF cookies、无需代理、无需 TLS 指纹
#   4. AnyRouter 现在也使用 new-api 内置签到；其 nap_ 个人访问令牌需 wallet:write 权限
#   5. POST 挂了 Cloudflare Turnstile 中间件时，服务器侧要带 ?turnstile=<token> 才签得了：
#      配置了打码平台（saved_config.json 的 turnstile_solver 段）就自动代解，没配置则提示
#      走浏览器脚本；GET 没挂中间件，随时可读状态
#      （见 new-api 的 router/api-router.go：POST 带 middleware.TurnstileCheck()，GET 不带）
# AnyRouter 与 AgentRouter 不在此列：前者要过阿里云 WAF + 走代理，后者只能账号密码登录。

# 首次运行时写入 newapi_sites.json 的内容。gorouter 的数据文件名沿用历史命名，
# 这样升级到通用实现后旧账号与签到状态原地可用，不需要迁移。
NEWAPI_SEED_SITES = [
	{
		'id': 'JustDoWork',
		'label': 'JustDoWork',
		'domain': 'https://api.justwoker.icu',
		'accent': 'orange',
	},
	{
		'id': 'gorouter',
		'label': 'GoRouter',
		'domain': 'https://gorouter.app',
		'accent': 'orange',
		'accounts_file': 'gorouter_accounts.json',
		'state_file': 'gorouter_checkin_state.json',
	},
	{
		'id': 'tabitoken',
		'label': 'TaBiAI',
		'domain': 'https://tabitoken.com',
		'accent': 'sky',
	},
	{
		'id': 'linxi',
		'label': '林夕公益站',
		'domain': 'https://k40.shengqainbang.cn',
		'type': 'sub2api',
		'auto_checkin': True,
		'auto_lottery': True,
		'lottery_supported': True,
	},
	{
		'id': 'gogogo',
		'label': '轻享AI',
		'domain': 'https://gogogo.aiqingxiang.xyz',
		'type': 'sub2api',
		'auto_checkin': True,
		'lottery_supported': False,
	},
	{
		'id': '100xlabs',
		'label': '100x Labs',
		'domain': 'https://sub.100xlabs.space',
		'type': 'sub2api',
		'auto_checkin': True,
		'lottery_supported': True,
	},
	{
		'id': 'chatflows',
		'label': 'ChatflowsAI',
		'domain': 'https://ai.chatflowsai.com',
		'type': 'chatflows',
		'auto_checkin': True,
		'checkin_hour': 12,
	},
	{
		'id': 'superapi',
		'label': 'SuperAPI',
		'domain': 'https://superapi.buzz',
		'type': 'newapi',
	},
	{
		'id': 'freegg',
		'label': 'FreeGG',
		'domain': 'https://freegg.app',
		'type': 'newapi',
	},
]





# ========== mihomo 代理域（已迁至 server/mihomo.py） ==========
# 过渡期约定同前：域模块函数体内晚绑定 bs.<名字>；_exit_generation/_ar_session_key
# 因 global 原地递增的耦合关系整体随域迁移，不经 bs.（bs 无读取方）。
from server.mihomo import (  # noqa: E402
	_KeysExitRotator,
	_MihomoGroupSwitcher,
	_ar_session_key,
	_balances_query_lock,
	_mihomo_call,
	_mihomo_controller,
	_probe_exit_passes_waf,
	_query_egress_ip,
	_waf_pass_cache,
	WAF_PASS_CACHE_TTL,
	ExitRotator,
	get_proxy_info,
	mihomo_router,
)

app.include_router(mihomo_router)

# 出口代数计数器：mihomo.ExitRotator 递增、_ar_session_key 读取；测试观察/重绑，家在 bs
_exit_generation = 0

# WAF 轮换 pacing（消费方：_run_with_rotation / 登录余额流，暂留本模块，块D2 随域迁出）
WAF_BATCH_SIZE = 4  # 单个出口 IP 每轮最多查几个（实测 ~8 个触发滑块，留余量给重试）
WAF_ROUND_GAP = 4  # 换了新出口 IP 时，轮与轮之间的间隔秒数
WAF_DEGRADED_GAP = 20  # 没有轮换可用（同 IP 硬扛）时的间隔秒数
WAF_IP_BUDGET = 6  # 单个出口 IP 在整轮查询里的请求预算（实测 ~8 触发滑块）
WAF_COOLDOWN = 45  # 所有出口 IP 都花光预算时的冷却秒数（等 WAF 计数窗口滑过）
WAF_MAX_ATTEMPTS = 3  # 单个账号最多尝试次数（cookie 被滑块标记后要重登，反复被拦就放弃）
WAF_DEADLINE = 420  # 整轮查询的时长上限（秒），超时把剩余账号报错返回
WAF_ABORT_STREAK = 8  # 连续这么多个账号被拦且零成功就提前中止：再打只是给惩罚窗口续命






class TokenAccountItem(BaseModel):
	"""AnyRouter Bearer 账号：传统 API key 或 NewAPI 权限访问令牌 nap_。"""
	name: str
	access_token: str
	user_id: str = ''


class CollectRequest(BaseModel):
	"""书签脚本上报的账号信息（方案 A：登录站点后一键采集 token）"""

	site_url: str
	access_token: str
	refresh_token: str = ''
	auth_mode: Literal['cookie', 'password'] = 'cookie'
	username: str = ''
	password: str = ''
	user_id: str = ''
	name: str = ''
	key: str = ''


# ── 站点健康状态（三态：ok / invalid / unknown）────────────────────────
_SITE_STATUS_FILE = Path(__file__).parent / 'site_status.json'
_site_status: dict[str, dict] = {}


def _load_site_status() -> None:
	global _site_status
	try:
		_site_status = json.loads(_SITE_STATUS_FILE.read_text(encoding='utf-8'))
	except Exception:
		_site_status = {}


def _set_site_status(site_id: str, status: str, error: str = '') -> None:
	_site_status[site_id] = {'status': status, 'error': error, 'checked_at': int(time.time())}
	try:
		_SITE_STATUS_FILE.write_text(json.dumps(_site_status, ensure_ascii=False, indent=2), encoding='utf-8')
	except Exception:
		pass


_load_site_status()


# ========== 通用 new-api 站点域（已迁至 server/sites.py） ==========
# 过渡期约定同前：域模块函数体内晚绑定 bs.<名字>；站点端点暂留主文件（块E 收口）。
from server.sites import (  # noqa: E402
	NEWAPI_DEFAULTS,
	NewapiAccountItem,
	NewapiSite,
	_newapi_headers,
	_newapi_checkin_status_payload,
	_proxied_newapi_request,
	_site_or_error,
	add_newapi_checkin_log,
	get_newapi_site,
	load_newapi_accounts,
	load_newapi_checkin_state,
	load_newapi_sites,
	newapi_checkin_info,
	newapi_checkin_states,
	newapi_request,
	newapi_state,
	newapi_turnstile_status,
	probe_site,
	probe_auth_frontend,
	query_balance_newapi,
	query_site,
	run_newapi_checkin,
	run_scheduled_site_checkins,
	run_site_patrol,
	save_newapi_checkin_state,
	save_newapi_accounts,
	save_newapi_sites,
	save_sites,
	sign_in_newapi,
	start_newapi_checkin,
	SITE_PATROL_FAIL_LIMIT,
	SITE_PATROL_FIRST_DELAY,
	SITE_PATROL_INTERVAL,
	site_checkin_info_all,
	site_checkin_scheduler,
	site_checkin_start,
	site_checkin_status,
	site_checkin_sync,
	site_turnstile,
	get_site_accounts,
	post_site_accounts,
	site_patrol_scheduler,
	sites_router,
)

app.include_router(sites_router)

# 巡检失败计数（测试会整体重绑，故家在 bs；sites.run_site_patrol 经 bs. 读写）
site_patrol_fails: dict[str, int] = {}






# ========== 余额监控（已迁至 server/monitor.py） ==========
# 过渡期约定同 server/keys.py：模块不做模块级 import balance_server，monitor_state 与
# 跨实体引用在函数体内晚绑定 bs.<名字>。EmailConfig / MonitorStartRequest 随域迁移
# （pydantic 注解在定义期求值，必须与模型同模块）。
from server.monitor import (  # noqa: E402
	EmailConfig,
	MonitorStartRequest,
	_monitor_alert_key,
	_collect_monitor_accounts,
	add_monitor_log,
	monitor_loop,
	monitor_state,
	send_alert_email,
	monitor_router,
)

app.include_router(monitor_router)

# ========== Cookie 域（已迁至 server/cookies.py） ==========
# 过渡期约定同前：域模块函数体内晚绑定 bs.<名字>；cookie 相关端点暂留主文件（块E 收口）。
from server.cookies import (  # noqa: E402
	AccountItem,
	ANYROUTER_CONFIG,
	QueryRequest,
	TokenAccountItem,
	TokenQueryRequest,
	_api_url,
	_session_is_authenticated,
	_waf_lock,
	_get_waf_cookies_if_needed,
	_query_balance_impl,
	waf_cache,
	anyrouter_checkin_entries,
	anyrouter_block_reason,
	anyrouter_request,
	anyrouter_checkin_status,
	anyrouter_checkin_start,
	anyrouter_cookie_status,
	anyrouter_renew,
	add_anyrouter_checkin_log,
	checkin,
	cookies_router,
	get_token_accounts,
	get_waf_cookies,
	load_cookie_accounts,
	load_anyrouter_checkin_state,
	query,
	query_balance,
	query_balance_with_token,
	query_with_token,
	renew_one_cookie,
	save_renewed_sessions,
	save_anyrouter_checkin_state,
	save_token_accounts,
	sign_in,
	sign_in_with_token,
	checkin_with_token,
	start_anyrouter_checkin,
)

app.include_router(cookies_router)


# ========== 每日自动签到开关 ==========
# AgentRouter / AnyRouter Cookie 与 Token 账号是否开启每日 0 点自动签到（持久化到 checkin_settings.json）。
# 通用 new-api 站点的开关不在这里，而是各站点配置里的 auto_checkin，以免新增站点还要改这个字典。
checkin_settings: dict = {
	'agentrouter_auto': True,
	'agentrouter_gap_min': 30,  # 缓慢签到模式：账号间隔下限（分钟）
	'agentrouter_gap_max': 60,  # 缓慢签到模式：账号间隔上限（分钟）
	'anyrouter_auto': True,
}


def load_checkin_settings():
	"""从 checkin_settings.json 恢复自动签到开关；文件不存在则保持默认（都开启）。

	历史上 gorouter 的开关也存在这个文件里（键 `gorouter_auto`），改成通用站点后它归入
	newapi_sites.json 的 auto_checkin，这里做一次性迁移，避免用户之前关掉的开关被悄悄打开。
	"""
	if not CHECKIN_SETTINGS_FILE.exists():
		return
	try:
		data = json.loads(CHECKIN_SETTINGS_FILE.read_text(encoding='utf-8'))
		for k in checkin_settings:
			if isinstance(data.get(k), bool):
				checkin_settings[k] = data[k]
			elif isinstance(data.get(k), int) and not isinstance(data.get(k), bool):
				checkin_settings[k] = data[k]
		legacy = {k[: -len('_auto')]: v for k, v in data.items() if k.endswith('_auto') and k not in checkin_settings}
		if legacy:
			sites = load_newapi_sites()
			changed = False
			for s in sites:
				if s.id in legacy and isinstance(legacy[s.id], bool) and s.auto_checkin != legacy[s.id]:
					s.auto_checkin = legacy[s.id]
					changed = True
			if changed:
				save_newapi_sites(sites)
				print(f'[CHECKIN] 已把旧的自动签到开关迁移到 newapi_sites.json: {legacy}')
		# 迁移完就把旧键去掉，避免每次启动都覆盖站点里的新值
		_atomic_write_json(CHECKIN_SETTINGS_FILE, checkin_settings, indent=2)
	except Exception as e:
		print(f'[CHECKIN] 自动签到设置读取失败: {e}')


def save_checkin_settings():
	"""持久化自动签到开关"""
	try:
		_atomic_write_json(CHECKIN_SETTINGS_FILE, checkin_settings, indent=2)
	except Exception as e:
		print(f'[CHECKIN] 自动签到设置保存失败: {e}')


async def daily_checkin_scheduler():
	"""每日 0 点自动启动 AgentRouter（Login）与 AnyRouter（Cookie + Token）签到。

	通用站点由 site_checkin_scheduler 按各自的 checkin_hour 调度。
	关闭后仅跳过自动触发，手动签到不受影响。
	"""
	while True:
		try:
			wait_seconds = seconds_until_midnight()
			print(f'[CHECKIN] 下次自动签到将在 {wait_seconds:.0f} 秒后启动')
			await asyncio.sleep(wait_seconds + 10)  # 多等 10 秒确保过了 0 点
			if checkin_settings['agentrouter_auto']:
				if not checkin_state['running']:
					start_login_checkin(trigger='auto')
			else:
				print('[CHECKIN] AgentRouter 每日自动签到已关闭，跳过')
			if checkin_settings['anyrouter_auto']:
				if not anyrouter_checkin_state['running']:
					start_anyrouter_checkin(trigger='auto')
			else:
				print('[ANYROUTER] Cookie/Token 账号每日自动签到已关闭，跳过')
		except Exception as e:
			# 调度器是长生命周期任务：单轮出错只记日志，绝不能让异常杀死整个循环
			print(f'[CHECKIN] 签到调度出错（下一轮继续）: {e}')
			await asyncio.sleep(60)

# Login 账号签到调度状态（内存 + 持久化到 checkin_state.json）
checkin_state: dict = {
	'running': False,  # 是否正在执行签到流程
	'task': None,  # asyncio.Task
	'date': None,  # 本轮签到所属日期 YYYY-MM-DD
	'started_at': None,  # 本轮开始时间
	'finished_at': None,  # 本轮结束时间
	'trigger': None,  # 触发方式：manual / auto
	'mode': None,  # 本轮模式：slow（默认，逐个间隔签）/ fast（出口轮换批量签）；进骨架才能随状态文件持久化
	'total': 0,  # 账号总数
	'done': 0,  # 已处理数（含成功/失败）
	'order': [],  # 本轮随机顺序的账号名
	'current': None,  # 当前正在签到的账号名
	'next_at': None,  # 下一个账号预计签到时间
	'accounts': {},  # name -> {status: pending|signed|already|failed, message, time}
	'logs': [],  # 最近的签到日志
}

# AnyRouter（cookie + access token）签到状态，与上面的 agentrouter 签到完全独立
anyrouter_checkin_state: dict = {
	'running': False,
	'task': None,
	'date': None,
	'started_at': None,
	'finished_at': None,
	'trigger': None,
	'total': 0,
	'signed': 0,
	'already': 0,
	'failed': 0,
	'accounts': {},  # name -> {status: pending|signed|already|failed, message, time}
	'logs': [],
}



def _blank_checkin_state() -> dict:
	"""一个空的签到状态骨架（通用 new-api 站点用）"""
	return {
		'running': False,
		'task': None,
		'date': None,
		'started_at': None,
		'finished_at': None,
		'trigger': None,
		'total': 0,
		'signed': 0,
		'already': 0,
		'failed': 0,
		'accounts': {},  # name -> {status: pending|signed|already|failed, message, time}
		'logs': [],
	}


# ── 签到状态的通用操作 ──
# AgentRouter / AnyRouter / 各 new-api 站点三套签到状态机的日志、持久化、恢复逻辑完全同构，
# 差异只有「状态字典、文件路径、日志前缀」三元组，统一在这里实现，各站点的同名函数只是薄封装。


def _checkin_add_log(st: dict, tag: str, msg: str):
	"""添加签到日志到状态字典，最多保留 100 条"""
	ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
	st['logs'].append({'time': ts, 'message': msg})
	if len(st['logs']) > 100:
		st['logs'] = st['logs'][-100:]
	print(f'[{tag} {ts}] {msg}')


def _checkin_save(st: dict, path: Path, tag: str):
	"""持久化签到状态到文件（排除不可序列化的 task）"""
	try:
		data = {k: v for k, v in st.items() if k != 'task'}
		_atomic_write_json(path, data, indent=2)
	except Exception as e:
		print(f'[{tag}] 状态保存失败: {e}')


def _checkin_load(st: dict, path: Path, tag: str):
	"""服务启动时从文件恢复签到状态（仅用于前端展示历史进度），并强制复位运行标记"""
	if not path.exists():
		return
	try:
		data = json.loads(path.read_text(encoding='utf-8'))
		for k, v in data.items():
			if k in st and k != 'task':
				st[k] = v
		# 重启后不可能仍在运行，强制复位运行标记与进度指针
		st['running'] = False
		st['task'] = None
		if 'current' in st:
			st['current'] = None
		if 'next_at' in st:
			st['next_at'] = None
	except Exception as e:
		print(f'[{tag}] 状态恢复失败: {e}')




# ── 前端入口 ────────────────────────────────────────────────────────────────
# frontend/ 是 Vite + React 工程，构建产物落在 frontend/dist/。
# 有构建产物就服务它，没有就回退到 templates/index.html（旧的单文件前端），
# 这样没装 Node 的环境 clone 下来依然开箱即用。
FRONTEND_DIST = Path(__file__).parent / 'frontend' / 'dist'
LEGACY_INDEX = Path(__file__).parent / 'templates' / 'index.html'


def frontend_index() -> Path | None:
	"""当前该用哪个前端入口。构建产物优先，其次旧前端，都没有则 None。

	每次调用都重新判断（不缓存）—— 这样 `pnpm build` 完不必重启服务，
	与旧前端「改完刷新即可」的开发体验保持一致。
	"""
	dist_index = FRONTEND_DIST / 'index.html'
	if dist_index.is_file():
		return dist_index
	if LEGACY_INDEX.is_file():
		return LEGACY_INDEX
	return None


@app.get('/', response_class=HTMLResponse)
async def index():
	entry = frontend_index()
	if entry is None:
		return HTMLResponse(
			'<h1>前端资源缺失</h1><p>既没有 <code>frontend/dist/index.html</code>，'
			'也没有 <code>templates/index.html</code>。</p>'
			'<p>请在 <code>frontend/</code> 下执行 <code>pnpm install &amp;&amp; pnpm build</code>。</p>',
			status_code=503,
		)
	# no-cache：每次都向服务器确认入口有没有更新。部署换版本后浏览器立刻拿新
	# index.html，不会攥着旧产物的 hash 清单去请求已不存在的 chunk
	return HTMLResponse(entry.read_text(encoding='utf-8'), headers={'Cache-Control': 'no-cache'})


@app.get('/api/config')
async def get_config():
	"""读取保存的配置"""
	if CONFIG_FILE.exists():
		try:
			return {'success': True, 'data': _read_json_cached(CONFIG_FILE)}
		except Exception as e:
			return {'success': False, 'error': str(e)}
	return {'success': True, 'data': None}


@app.post('/api/config')
async def save_config(req: dict):
	"""保存配置"""
	try:
		_atomic_write_json(CONFIG_FILE, req, indent=2)
		return {'success': True}
	except Exception as e:
		return {'success': False, 'error': str(e)}


# ========== Access Token 方式的接口 ==========


# ========== Login 方式的接口（agentrouter.org）==========


def _checkin_status_payload() -> dict:
	"""组装签到状态返回体"""
	accounts = [
		{
			'name': name,
			'status': info.get('status', 'pending'),
			'message': info.get('message', ''),
			'time': info.get('time'),
			'quota': info.get('quota'),
			'used': info.get('used'),
		}
		for name, info in checkin_state['accounts'].items()
	]
	# 按本轮随机顺序排序，便于前端展示进度
	order_index = {n: i for i, n in enumerate(checkin_state['order'])}
	accounts.sort(key=lambda a: order_index.get(a['name'], 999))
	signed = sum(1 for a in accounts if a['status'] in ('signed', 'already'))
	failed = sum(1 for a in accounts if a['status'] == 'failed')
	# done = 已到达终态（成功/今日已签/最终失败）的账号数；pending（含待重试）不计
	done = signed + failed
	return {
		'running': checkin_state['running'],
		'date': checkin_state['date'],
		'trigger': checkin_state['trigger'],
		'mode': checkin_state.get('mode') or 'slow',
		'started_at': checkin_state['started_at'],
		'finished_at': checkin_state['finished_at'],
		'total': checkin_state['total'],
		'done': done,
		'signed': signed,
		'failed': failed,
		'current': checkin_state['current'],
		'next_at': checkin_state['next_at'],
		'accounts': accounts,
		'logs': checkin_state['logs'][-30:],
	}


def _all_checkin_settings() -> dict:
	"""把 AnyRouter/AgentRouter 的开关与各 new-api 站点的 auto_checkin 合成一份扁平设置。

	站点开关对外也叫 `<site_id>_auto`，与前两者同形，前端只需一套逻辑；
	真实存储位置不同（前两者在 checkin_settings.json，站点在 newapi_sites.json）。
	"""
	merged = dict(checkin_settings)
	for s in load_newapi_sites():
		merged[f'{s.id}_auto'] = s.auto_checkin
	return merged


@app.get('/api/checkin/settings')
async def get_checkin_settings():
	"""获取每日自动签到开关（含各 new-api 站点）"""
	return {'success': True, 'settings': _all_checkin_settings()}


@app.post('/api/checkin/settings')
async def update_checkin_settings(req: dict):
	"""更新每日自动签到开关与缓慢签到间隔（影响各来源定时触发，手动签到始终可用）"""
	changed = []
	gap_keys = ('agentrouter_gap_min', 'agentrouter_gap_max')
	for k in checkin_settings:
		if k in gap_keys:
			continue  # 这两个是数字（分钟），走下面的间隔处理，别被当布尔开关
		if isinstance(req.get(k), bool) and req[k] != checkin_settings[k]:
			checkin_settings[k] = req[k]
			changed.append(f'{k}={req[k]}')
	# 缓慢签到的间隔范围（分钟）：夹到 1~1440，填反了自动对调
	for k in gap_keys:
		v = req.get(k)
		if isinstance(v, bool) or not isinstance(v, int):
			continue
		clamped = min(1440, max(1, v))
		if clamped != checkin_settings[k]:
			checkin_settings[k] = clamped
			changed.append(f'{k}={clamped}')
	if checkin_settings['agentrouter_gap_min'] > checkin_settings['agentrouter_gap_max']:
		checkin_settings['agentrouter_gap_min'], checkin_settings['agentrouter_gap_max'] = (
			checkin_settings['agentrouter_gap_max'], checkin_settings['agentrouter_gap_min'])
		changed.append(f"间隔范围对调为 {checkin_settings['agentrouter_gap_min']}~{checkin_settings['agentrouter_gap_max']} 分钟")
	if changed:
		save_checkin_settings()
	# new-api 站点的开关落在 newapi_sites.json
	sites = load_newapi_sites()
	site_changed = False
	for s in sites:
		key = f'{s.id}_auto'
		if isinstance(req.get(key), bool) and req[key] != s.auto_checkin:
			s.auto_checkin = req[key]
			site_changed = True
			changed.append(f'{key}={req[key]}')
	if site_changed:
		save_newapi_sites(sites)
	if changed:
		print(f'[CHECKIN] 自动签到设置已更新: {", ".join(changed)}')
	return {'success': True, 'settings': _all_checkin_settings()}


# ==== AgentRouter 余额查询的出口 IP 轮换 ====
# 阿里云 WAF 对 agentrouter 的拦截（2026-08-22 实测）：同一出口 IP 连续 ~8 个 /api/user/self
# 触发滑块页；**吃过滑块页的 session cookie 换到任何 IP 依旧被拦，重登换新 cookie 立即恢复**；
# 被拦后快速重试还会升级成丢包（连接超时）。应对：ExitRotator 查询期间轮换 mihomo 出口
# （切到能过 WAF 的节点、结束后恢复原节点 —— 期间经 7890 的其它流量出口会跟着变），每轮每 IP 只查
# WAF_BATCH_SIZE 个账号，被拦的下一轮换 IP 重登再试。



# ========== AnyRouter（cookie / access token）签到与 Cookie 续期接口 ==========


# ========== 通用 new-api 站点接口 ==========
# 路径里的 {site_id} 对应 newapi_sites.json 里的 id。加站点不需要新增路由。


@app.get('/api/sites')
async def get_sites(with_counts: bool = False):
	"""返回所有通用 new-api 站点配置，附带三态健康状态

	with_counts=true 时附带各站点账号数（站点管理页用）——读盘走 mtime 缓存，
	顺带返回比前端对每个站点各发一次 /site/{id}/accounts 便宜得多。
	"""
	sites = load_newapi_sites()
	resp: dict = {
		'success': True,
		'sites': [
			{**s.model_dump(), 'status': _site_status.get(s.id, {'status': 'unknown', 'error': ''})}
			for s in sites
		],
		'collect_key_ready': bool(COLLECT_KEY),
	}
	if with_counts:
		resp['counts'] = {s.id: len(load_newapi_accounts(s)) for s in sites}
	return resp


@app.get('/api/collect/key')
async def collect_key():
	"""返回书签采集密钥（前端生成书签脚本用），未启用时返回空"""
	return {'success': True, 'key': COLLECT_KEY}


def _token_rejected(status: int, body: str) -> bool:
	"""识别 new-api 的 token 拒绝响应：401/403、正文含「无权」，或 4xx 且正文提到 token。

	只认 4xx：5xx/限流页正文也常带 "token" 字样，不能据此判 token 无效。
	"""
	return status in (401, 403) or '无权' in body or ('token' in body.lower() and 400 <= status < 500)


async def _collect_anyrouter_token(req: CollectRequest) -> dict:
	"""anyrouter.top 的采集：验证后写入 new_accounts_config.json（provider=anyrouter）"""
	headers = {
		'User-Agent': USER_AGENT,
		'Accept': 'application/json, text/plain, */*',
		'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
		'Referer': ANYROUTER_CONFIG['domain'],
		'Origin': ANYROUTER_CONFIG['domain'],
		'Authorization': f'Bearer {req.access_token}',
		ANYROUTER_CONFIG['api_user_key']: req.user_id or '0',
	}
	try:
		resp = await anyrouter_request('GET', _api_url(ANYROUTER_CONFIG['user_info_path']), headers)
		body = resp.text or ''
		status = resp.status_code
	except Exception as e:
		return {'success': False, 'error': f'验证请求异常: {type(e).__name__}: {str(e)[:80]}'}

	if _token_rejected(status, body):
		return {'success': False, 'error': f'token 无效（HTTP {status}）'}

	try:
		data = json.loads(body)
	except Exception:
		return {'success': False, 'error': f'站点返回非 JSON（HTTP {status}）'}

	if isinstance(data, dict) and data.get('success') is False:
		msg = str(data.get('error') or data.get('message') or '未知错误')[:100]
		return {'success': False, 'error': f'站点拒绝: {msg}'}

	inner = data.get('data', {}) if isinstance(data, dict) else {}
	user_id = str(req.user_id or inner.get('id') or data.get('id') or '')
	if not user_id:
		return {'success': False, 'error': '未能从响应取到 user id，请确认账号有效后重试'}

	username = inner.get('username') or data.get('username') or req.name or 'user'
	accounts = load_token_accounts()
	replaced = any(a.user_id == user_id or a.name == username for a in accounts)
	accounts = [a for a in accounts if a.user_id != user_id and a.name != username]
	accounts.append(TokenAccountItem(name=username, access_token=req.access_token, user_id=user_id, provider='anyrouter'))
	_atomic_write_json(NEW_ACCOUNTS_FILE, [a.model_dump() for a in accounts], indent=2)
	_set_site_status('anyrouter', 'ok', '')
	return {'success': True, 'message': f'AnyRouter 账号 {username} 已更新（{"覆盖" if replaced else "新增"}）'}


@app.options('/api/collect')
async def collect_preflight(request: Request):
	"""CORS 预检：书签脚本从站点页面跨域调用，需放行"""
	return Response(
		status_code=204,
		headers={
			'Access-Control-Allow-Origin': '*',
			'Access-Control-Allow-Methods': 'POST, OPTIONS',
			'Access-Control-Allow-Headers': 'Content-Type',
			'Access-Control-Max-Age': '86400',
		},
	)


@app.post('/api/collect')
async def collect_token(req: CollectRequest, request: Request):
	"""书签脚本采集端点：按 site_url 匹配站点，验证 token 后写入配置。

	书签脚本运行在站点页面上下文（可读该站 localStorage），因此需要 CORS 放行；
	`key` 与 COLLECT_KEY 一致才接受（防他人往配置里塞 token）。
	"""
	# CORS：预检与真实请求都放行（仅此端点）
	origin = request.headers.get('origin', '*')
	if request.method == 'OPTIONS':
		return Response(
			status_code=204,
			headers={
				'Access-Control-Allow-Origin': '*',
				'Access-Control-Allow-Methods': 'POST, OPTIONS',
				'Access-Control-Allow-Headers': 'Content-Type',
				'Access-Control-Max-Age': '86400',
			},
		)

	if not COLLECT_KEY and not is_admin_request(request):
		return JSONResponse(
			status_code=503,
			content={'success': False, 'error': '采集功能未启用（服务器未配置 COLLECT_KEY）'},
			headers={'Access-Control-Allow-Origin': origin},
		)
	if not is_admin_request(request) and (not req.key or not hmac.compare_digest(req.key, COLLECT_KEY)):
		return JSONResponse(
			status_code=401,
			content={'success': False, 'error': '采集密钥无效'},
			headers={'Access-Control-Allow-Origin': origin},
		)

	site = next(
		(s for s in load_newapi_sites() if s.domain.rstrip('/') == req.site_url.rstrip('/')),
		None,
	)
	if site is None:
		# anyrouter.top 是专用账号（provider=anyrouter，存 new_accounts_config.json），单独处理
		if req.site_url.rstrip('/') == ANYROUTER_CONFIG['domain']:
			return await _collect_anyrouter_token(req)
		return {'success': False, 'error': f'站点 {req.site_url} 未接入（先在「站点管理」添加）'}

	if site.type in ('sub2api', 'chatflows'):
		from server.sub2api import request_sub2api, response_data

		account = NewapiAccountItem(
			name='__verify__', access_token=req.access_token, user_id=req.user_id, refresh_token=req.refresh_token,
		)
		try:
			inner = response_data(await request_sub2api(site, account, 'GET', site.user_info_path, persist=False))
		except Exception as e:
			return JSONResponse(
				{'success': False, 'error': str(e)[:180]}, headers={'Access-Control-Allow-Origin': origin},
			)
		user_id = str(inner.get('id') or '')
		name = inner.get('email') or inner.get('username') or req.name
		if not user_id or not name:
			return JSONResponse(
				{'success': False, 'error': '无法从网页登录 Token 读取账号信息'}, headers={'Access-Control-Allow-Origin': origin},
			)
		accounts = load_newapi_accounts(site)
		replaced = any(a.user_id == user_id or a.name == name for a in accounts)
		accounts = [a for a in accounts if a.user_id != user_id and a.name != name]
		accounts.append(NewapiAccountItem(
			name=name, user_id=user_id, access_token=account.access_token, refresh_token=account.refresh_token,
		))
		save_newapi_accounts(site, accounts)
		_set_site_status(site.id, 'ok', '')
		return JSONResponse(
			{'success': True, 'message': f'{site.label} 账号 {name} 已更新（{"覆盖" if replaced else "新增"}）'},
			headers={'Access-Control-Allow-Origin': origin},
		)

	# 验证 token：带 Chrome 指纹调 user/self
	verify_account = NewapiAccountItem(name='__verify__', access_token=req.access_token, user_id=req.user_id or '')
	try:
		if site.auth_refresh_path:
			from server.newapi_jwt import request as request_jwt

			verify_account.refresh_token = req.refresh_token
			verify_account.auth_mode = req.auth_mode
			verify_account.username = req.username
			verify_account.password = req.password
			resp = await request_jwt(site, verify_account, 'GET', site.user_info_path, persist=False)
		else:
			resp = await anyrouter_request('GET', f'{site.domain}{site.user_info_path}', _newapi_headers(site, verify_account))
		body = resp.text or ''
		status = resp.status_code
	except Exception as e:
		_set_site_status(site.id, 'invalid', f'验证请求异常: {type(e).__name__}')
		return {'success': False, 'error': f'验证请求异常: {type(e).__name__}: {str(e)[:80]}'}

	if _token_rejected(status, body):
		_set_site_status(site.id, 'invalid', f'HTTP {status}')
		return {'success': False, 'error': f'token 无效（HTTP {status}）'}

	try:
		data = json.loads(body)
	except Exception:
		_set_site_status(site.id, 'invalid', f'响应非 JSON（HTTP {status}）')
		return {'success': False, 'error': f'站点返回非 JSON（HTTP {status}），可能被风控拦截'}

	if isinstance(data, dict) and data.get('success') is False:
		msg = str(data.get('error') or data.get('message') or '未知错误')[:100]
		_set_site_status(site.id, 'invalid', msg)
		return {'success': False, 'error': f'站点拒绝: {msg}'}

	# new-api 的 user/self 返回 {success, data: {id, username, ...}}，id 在 data 里
	inner = data.get('data', {}) if isinstance(data, dict) else {}
	user_id = str(req.user_id or inner.get('id') or data.get('id') or '')
	if not user_id:
		return {'success': False, 'error': '未能从响应取到 user id，请确认账号有效后重试'}

	# 写入配置：同名或同 user_id 覆盖，否则追加
	accounts = load_newapi_accounts(site)
	username = inner.get('username') or inner.get('display_name') or req.name or 'user'
	name = username
	existing = [a for a in accounts if a.user_id == user_id or a.name == name]
	replaced = bool(existing)
	if existing:
		accounts = [a for a in accounts if a not in existing]
	accounts.append(NewapiAccountItem(
		name=name, access_token=verify_account.access_token, user_id=user_id,
		refresh_token=verify_account.refresh_token, auth_mode=verify_account.auth_mode,
		username=verify_account.username, password=verify_account.password,
	))
	save_newapi_accounts(site, accounts)
	_set_site_status(site.id, 'ok', '')
	return {
		'success': True,
		'message': f'{site.label} 账号 {name} 已更新（{"覆盖" if replaced else "新增"}）',
	}


# ========== 密钥管理（new-api 的「令牌」/api/token/） ==========
# 实现已迁至 server/keys.py（拆分第一块）。过渡期约定：
#   - keys.py 不做模块级 import balance_server（防循环导入），函数体内对账号加载器、
#     请求通道、可变缓存等一切跨实体引用晚绑定 bs.<名字> —— 测试对 bs 命名空间的
#     monkeypatch（resolve_key_ctx / _agentrouter_session / _KeysExitRotator /
#     KEYS_CACHE_FILE 等）因此原样生效，本块迁移零测试改动；
#   - 文件路径常量留在本模块（测试会改写它们指向 tmp）；
#   - 后续域迁移时逐步把 bs.* 换成真正的模块内依赖，patch 目标随之迁移。
TOKEN_LIST_PATH = '/api/token/'
TOKEN_PAGE_SIZE = 100
KEYS_CACHE_FILE = Path(__file__).parent / 'keys_cache.json'
KEYS_CACHE_MAX_AGE = 30 * 24 * 3600  # 保存时清掉一个月没碰过的条目，防无限增长
AGENTROUTER_SESSION_TTL = 6 * 3600
AGENTROUTER_SESSION_FILE = Path(__file__).parent / 'agentrouter_sessions.json'

from server.keys import (  # noqa: E402
	_agentrouter_key_sessions,
	_agentrouter_login_lock,
	_agentrouter_session,
	_key_value_cache,
	_keys_cache_store_if_complete,
	_keys_list_cache,
	_keys_reveal_lock,
	_keys_reveal_until,
	_parse_token_items,
	_reveal_accounts,
	_reveal_scope,
	_token_row,
	KeyCtx,
	KEYS_REVEAL_CONCURRENCY,
	KEYS_REVEAL_LIMIT_WINDOW,
	KEYS_REVEAL_MAX_SWITCHES,
	keys_create,
	keys_router,
	keys_delete,
	keys_list,
	list_account_keys,
	load_agentrouter_sessions,
	load_keys_list_cache,
	reveal_key_values,
	resolve_key_ctx,
	save_agentrouter_sessions,
	save_keys_list_cache,
)

app.include_router(keys_router)




# ========== 每日用量统计（已迁至 server/usage.py） ==========
# 过渡期约定同 server/keys.py：usage.py 不做模块级 import balance_server，跨实体引用
# （USAGE_FILE、账号加载器、余额查询通道）在函数体内晚绑定 bs.<名字>，测试的
# monkeypatch 原样生效；_usage_cache/_usage_cache_path 会被 load/save 重绑，其读写
# 一律走 bs. 保证命名空间唯一事实来源。USAGE_FILE 常量留在本模块（测试会改写）。
from server.usage import (  # noqa: E402
	_usage_cache,
	_usage_cache_path,
	daily_snapshot_scheduler,
	load_usage_data,
	manual_snapshot,
	migrate_usage_keys,
	record_account_usage,
	record_usage_results,
	run_usage_key_migration,
	save_usage_data,
	seconds_until_midnight,
	take_daily_snapshot,
	usage_key,
	usage_router,
	get_today_usage,
	get_usage_history,
)

app.include_router(usage_router)

# ========== 最新余额快照（server/balances.py） ==========
# 账号页打开时直接铺出「上次查到的余额」，关浏览器/换设备都不用重查；只留最新一条，不存历史。
# 过渡期约定同上：域模块晚绑定 bs.<名字>，LATEST_BALANCES_FILE 常量留在 server/config.py。
from server.balances import (  # noqa: E402
	LATEST_BALANCE_MAX_AGE_MS,
	_balances_cache_path,
	balances_router,
	get_latest_balances,
	forget_latest_balances,
	load_latest_balances,
	record_balance_result,
	record_balance_results,
)

app.include_router(balances_router)

from server.lottery import lottery_router, lottery_scheduler  # noqa: E402

app.include_router(lottery_router)

from server.admin import admin_router, install_openapi  # noqa: E402

app.include_router(admin_router)
install_openapi(app)


@app.get('/API.md', include_in_schema=False)
async def public_api_markdown():
	"""公开提供完整 agent API 文档；直接读取 Markdown 源文件以保持内容同步。"""
	path = Path(__file__).parent / 'docs' / 'ALL_API_SKILL.md'
	if not path.is_file():
		return JSONResponse({'success': False, 'error': 'API 文档缺失'}, status_code=503)
	return FileResponse(path, media_type='text/markdown', headers={'Cache-Control': 'no-store, no-cache, must-revalidate'})


def load_token_accounts() -> list[TokenAccountItem]:
	"""从 new_accounts_config.json 加载 access_token 账号列表"""
	return _read_json_models(NEW_ACCOUNTS_FILE, TokenAccountItem, 'TOKEN')

async def startup_event():
	"""服务启动时初始化定时任务"""
	# 先把用量快照的 key 迁移成「站点:账号名」，再判断今日有没有快照 —— 顺序反了会用旧 key 判断
	run_usage_key_migration()
	# 恢复 agentrouter 的 session 缓存，避免重启后第一次查余额就是 18 次登录（会被 429）
	load_agentrouter_sessions()
	# 恢复密钥列表缓存：密钥很少变，打开弹窗默认走缓存，零上游请求
	load_keys_list_cache()
	# 如果今天还没有快照，启动时立即执行一次作为基准线
	today = datetime.now().strftime('%Y-%m-%d')
	usage_data = load_usage_data()
	if today not in usage_data:
		print(f'[USAGE] 今日 ({today}) 无快照数据，启动时立即执行快照')
		_spawn(take_daily_snapshot())
	_spawn(daily_snapshot_scheduler())
	print('[USAGE] 每日快照调度器已启动')

	# 恢复 Login 签到状态并启动每日签到调度器
	load_checkin_settings()
	_sites = load_newapi_sites()
	_site_flags = ' '.join(f'{s.label}={"开" if s.auto_checkin else "关"}' for s in _sites)
	print(
		f'[CHECKIN] 自动签到开关: AgentRouter={"开" if checkin_settings["agentrouter_auto"] else "关"} '
		f'AnyRouter={"开" if checkin_settings["anyrouter_auto"] else "关"} {_site_flags}'
	)
	load_checkin_state()
	_spawn(daily_checkin_scheduler())
	print('[CHECKIN] 每日签到调度器已启动')
	# 若今日尚未完成签到（服务在 0 点后才启动，或上一轮被重启中断），立即补一轮
	_accts = checkin_state.get('accounts', {})
	done_today = (
		checkin_state.get('date') == today
		and checkin_state.get('total', 0) > 0
		and len(_accts) >= checkin_state.get('total', 0)
		and all(v.get('status') != 'pending' for v in _accts.values())
	)
	if checkin_settings['agentrouter_auto'] and not done_today and not checkin_state['running']:
		login_accounts = load_login_accounts()
		if login_accounts:
			print(f'[CHECKIN] 今日 ({today}) 签到未完成，启动时补签一轮')
			start_login_checkin(trigger='auto')

	# 恢复 AnyRouter（Cookie + Token）签到状态；账号数量变化后仍补签新增账号。
	load_anyrouter_checkin_state()
	_a_accts = anyrouter_checkin_state.get('accounts', {})
	_anyrouter_entries = anyrouter_checkin_entries()
	_anyrouter_expected_keys = {entry[2] for entry in _anyrouter_entries}
	a_done_today = (
		anyrouter_checkin_state.get('date') == today
		and bool(_anyrouter_expected_keys)
		and anyrouter_checkin_state.get('total', 0) == len(_anyrouter_expected_keys)
		and set(_a_accts) == _anyrouter_expected_keys
		and all(v.get('status') != 'pending' for v in _a_accts.values())
	)
	if checkin_settings['anyrouter_auto'] and not a_done_today and not anyrouter_checkin_state['running']:
		if _anyrouter_entries:
			print(f'[ANYROUTER] 今日 ({today}) 签到未完成，启动时补签一轮')
			start_anyrouter_checkin(trigger='auto')

	# 恢复各站点的签到状态，按各自重置周期判断补签（中午周期不能用日历日判断）。
	for site in _sites:
		load_newapi_checkin_state(site)
	await run_scheduled_site_checkins()
	_spawn(site_checkin_scheduler())
	print('[SITE CHECKIN] 各站点自动签到调度器已启动（北京时间，按站点签到小时执行）')

	# 站点健康自动巡检（6 小时一轮，连续 3 次不可达自动暂停该站签到并推通知）
	_spawn(site_patrol_scheduler())
	print('[PATROL] 站点健康巡检调度器已启动')
	_spawn(lottery_scheduler())
	print('[LOTTERY] 每日自动抽奖调度器已启动')


# 三个 /api/usage/* 端点已迁至 server/usage.py（usage_router 已在上面 include）

def mask_proxy_url(url: str) -> str:
	"""把代理 URL 里的认证凭据打码。

	代理可能写成 http://user:pass@host:port，原样吐给前端会经由 devtools、
	截图或录屏泄露出去。主机和端口保留 —— 那才是排障要看的东西。

	只在 authority 段（`://` 之后、第一个 `/` 之前）动手，并且按**最后一个** `@`
	切分：密码本身可能含 `@`（`user:p@ssw0rd@host`），按第一个 `@` 切会把
	`ssw0rd` 原样留下 —— 半截密码照样是泄露。host 段不允许出现 `@`，
	所以最后一个 `@` 之前的一律是 userinfo。
	"""
	if not url:
		return ''
	m = re.match(r'^([A-Za-z0-9+.\-]+://)([^/]*)(.*)$', url)
	if not m:
		return url
	scheme, authority, rest = m.groups()
	if '@' in authority:
		authority = '***:***@' + authority.rsplit('@', 1)[1]
	return scheme + authority + rest


async def probe_tcp(host: str, port: int, timeout: float = 2.0) -> bool:
	"""探测 TCP 端口是否可连。用于判断本地代理有没有真的在跑。"""
	try:
		_, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=timeout)
		writer.close()
		with contextlib.suppress(Exception):
			await writer.wait_closed()
		return True
	except Exception:
		return False


# ── 前端静态资源与 SPA 路由回退 ──────────────────────────────────────────────
# 必须注册在所有 /api 路由之后：FastAPI 按注册顺序匹配，这个 catch-all 放前面
# 会把所有接口都吃掉。
@app.get('/{full_path:path}')
async def frontend_catch_all(full_path: str):
	"""服务构建产物里的静态文件，其余路径交还给前端路由。

	新前端用 react-router 的 BrowserRouter，/dashboard、/accounts 这类路径在服务端
	并不存在，直接访问或刷新会 404，所以要回退到 index.html 由前端接管。
	"""
	# 未匹配到任何已注册接口的 /api 路径，按 API 语义返回 JSON 而不是 HTML，
	# 否则前端的 fetch 会拿到一坨 HTML 然后在 JSON.parse 处炸掉，难以排查。
	if full_path == 'api' or full_path.startswith('api/'):
		return JSONResponse({'success': False, 'error': f'未知接口: /{full_path}'}, status_code=404)

	# 命中构建产物里的真实文件就直接返回（assets/*.js、favicon 等）
	if FRONTEND_DIST.is_dir():
		candidate = (FRONTEND_DIST / full_path).resolve()
		# 防目录穿越：解析后必须仍在 dist 内
		if candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
			# assets/ 下是带 content hash 的产物，内容变了文件名必变，可永久缓存
			headers = {'Cache-Control': 'public, max-age=31536000, immutable'} if full_path.startswith('assets/') else None
			return FileResponse(candidate, headers=headers)

	# 长得像静态文件的路径缺了文件就老实 404，绝不能回退 index.html——浏览器会把
	# HTML 当 JS 模块解析，报「Failed to fetch dynamically imported module」，看似
	# 代码坏了，实际是旧标签页在请求旧 hash 的 chunk（部署后尚未刷新的页面）
	last_segment = full_path.rsplit('/', 1)[-1]
	if '.' in last_segment:
		return JSONResponse({'success': False, 'error': f'静态资源不存在: /{full_path}'}, status_code=404)

	entry = frontend_index()
	if entry is None:
		return JSONResponse({'success': False, 'error': '前端资源缺失'}, status_code=503)
	return HTMLResponse(entry.read_text(encoding='utf-8'), headers={'Cache-Control': 'no-cache'})


if __name__ == '__main__':
	uvicorn.run(app, host='0.0.0.0', port=8003)
