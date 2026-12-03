"""Sub2API 签到适配：网页登录 JWT、refresh_token 续期与双额度池余额。

复用 sites 域的账号文件、请求通道和签到状态机。Sub2API 的响应信封是
{code, message, data}，验证码放在 JSON 中，不能套用 new-api 的令牌接口。
"""

import asyncio
import math
import time
from urllib.parse import urlsplit

SUB2API_DEFAULTS = {
	'user_info_path': '/api/v1/auth/me',
	'sign_in_path': '/api/v1/check-in',
	'status_path': '/api/v1/settings/public',
	'checkin_page_path': '/check-in',
	'api_user_key': '',
	'quota_per_unit': 1,
	'concurrency': 3,
}

_refresh_locks: dict[tuple[str, str, str], asyncio.Lock] = {}
SUB2API_LOGIN_PATH = '/api/v1/auth/login'

MENGMA_DEFAULTS = {
	'sign_in_path': '/api/v1/checkin/checkin',
	'checkin_status_path': '/api/v1/checkin/status',
	'checkin_page_path': '/checkin',
	'lottery_supported': True,
	'lottery_hour': 0,
}


def is_mengma(site_or_domain) -> bool:
	"""MengMaAI exposes Sub2API auth/balance APIs but a custom check-in and blind-box API."""
	domain = getattr(site_or_domain, 'domain', site_or_domain)
	return urlsplit(str(domain or '')).hostname in ('mengmaai.pro', 'www.mengmaai.pro')


def response_data(resp) -> dict:
	"""拒绝 HTTP 错误、非 JSON 及业务失败，避免把失败应答算成余额 0。"""
	try:
		payload = resp.json()
	except Exception:
		raise RuntimeError(f'站点返回非 JSON（HTTP {resp.status_code}），可能遇到防护验证') from None
	if not isinstance(payload, dict):
		raise RuntimeError('站点响应格式异常')
	if resp.status_code != 200 or payload.get('code') not in (0, '0'):
		message = str(payload.get('message') or f'HTTP {resp.status_code}')[:180]
		raise RuntimeError(message)
	data = payload.get('data')
	if not isinstance(data, dict):
		raise RuntimeError('站点响应缺少 data')
	return data


def _headers(site, token: str = '') -> dict:
	import balance_server as bs

	headers = {
		'User-Agent': bs.USER_AGENT,
		'Accept': 'application/json',
		'Origin': site.domain,
		'Referer': site.domain.rstrip('/') + site.checkin_page_path,
		'Cache-Control': 'no-store',
	}
	if token:
		headers['Authorization'] = f'Bearer {token}'
	return headers


def _saved_account(site, account):
	import balance_server as bs

	return next((a for a in bs.load_newapi_accounts(site) if a.name == account.name and a.user_id == account.user_id), None)


def _copy_tokens(target, source):
	target.access_token = source.access_token
	target.refresh_token = source.refresh_token
	target.username = source.username
	target.password = source.password
	target.auth_mode = source.auth_mode


async def _password_login(site, account) -> tuple[str, str]:
	"""Log in with the saved email/password and return a fresh JWT pair."""
	import balance_server as bs

	if not account.username or not account.password:
		raise RuntimeError('refresh_token 已失效，且未保存账号密码；请在账号管理编辑账号添加')
	settings = await public_settings(site)
	body = {'email': account.username, 'password': account.password}
	if settings.get('turnstile_enabled'):
		solver = bs.get_turnstile_solver_config()
		site_key = settings.get('turnstile_site_key') or ''
		if not site_key or not solver.get('api_key'):
			raise RuntimeError('该站登录需要 Turnstile；请在设置页配置打码平台，或更新浏览器 refresh_token')
		solved = await bs.solve_turnstile_token(site_key, site.domain.rstrip('/') + '/login')
		if not solved.get('success'):
			raise RuntimeError(f'Turnstile 求解失败：{solved.get("error", "未知错误")}')
		body['turnstile_token'] = solved['token']
	headers = _headers(site)
	headers['Referer'] = site.domain.rstrip('/') + '/login'
	resp = await bs.newapi_request(site, 'POST', SUB2API_LOGIN_PATH, headers, json_body=body)
	data = response_data(resp)
	if data.get('temp_token') or data.get('requires_2fa') or data.get('require_verification'):
		raise RuntimeError('账号登录需要额外验证，后台无法完成；请重新登录浏览器并更新 refresh_token')
	access = data.get('access_token')
	refresh = data.get('refresh_token')
	if not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh:
		raise RuntimeError('账号密码登录响应缺少 access_token 或 refresh_token')
	return access, refresh


def _save_refreshed_account(site, account, old_access: str, access: str, refresh: str, persist: bool) -> None:
	import balance_server as bs

	if not persist:
		account.access_token, account.refresh_token = access, refresh
		return
	accounts = bs.load_newapi_accounts(site)
	current = next((a for a in accounts if a.name == account.name and a.user_id == account.user_id), None)
	if current is not None and current.access_token != old_access:
		_copy_tokens(account, current)
		return
	account.access_token, account.refresh_token = access, refresh
	if current is not None:
		# Keep credentials that may have been edited in the UI while this login request was in flight.
		account.username, account.password, account.auth_mode = current.username, current.password, current.auth_mode
		_copy_tokens(current, account)
	bs.save_newapi_accounts(site, accounts)


async def request_sub2api(site, account, method: str, path: str, json_body=None, *, persist: bool = True):
	"""401 时只续期一次；同账号并发共享续期锁，轮换后的 Token 先落盘再重试。

	验证码失败或网络超时不会重打签到 POST。persist=False 用于尚未保存的书签采集账号。
	"""
	import balance_server as bs

	if persist:
		current = _saved_account(site, account)
		if current is not None:
			_copy_tokens(account, current)
	failed_token = account.access_token
	resp = await bs.newapi_request(site, method, path, _headers(site, failed_token), json_body=json_body)
	if resp.status_code != 401:
		return resp
	lock = _refresh_locks.setdefault((site.id, site.domain, account.name), asyncio.Lock())
	async with lock:
		current = _saved_account(site, account) if persist else None
		if current is not None and current.access_token != failed_token:
			_copy_tokens(account, current)
		elif account.access_token == failed_token:
			refresh_error = ''
			credentials = None
			if account.refresh_token:
				try:
					refresh_resp = await bs.newapi_request(
						site, 'POST', '/api/v1/auth/refresh', _headers(site),
						json_body={'refresh_token': account.refresh_token},
					)
					data = response_data(refresh_resp)
					token, refresh = data.get('access_token'), data.get('refresh_token')
					if not isinstance(token, str) or not token or not isinstance(refresh, str) or not refresh:
						raise RuntimeError('续期响应缺少 access_token 或 refresh_token')
					credentials = token, refresh
				except Exception as e:
					refresh_error = str(e)[:120]
			if credentials is None:
				if account.username and account.password:
					try:
						credentials = await _password_login(site, account)
					except Exception as e:
						prefix = f'refresh_token 续期失败（{refresh_error}）；' if refresh_error else ''
						raise RuntimeError(f'{prefix}账号密码登录失败：{str(e)[:150]}') from None
				else:
					if refresh_error:
						raise RuntimeError(f'refresh_token 已失效（{refresh_error}）；请编辑账号填写密码以启用登录恢复') from None
					raise RuntimeError('网页 Token 已过期；请填写 refresh_token 或编辑账号添加用户名和密码')
			token, refresh = credentials
			_save_refreshed_account(site, account, failed_token, token, refresh, persist)
	return await bs.newapi_request(site, method, path, _headers(site, account.access_token), json_body=json_body)


async def public_settings(site) -> dict:
	import balance_server as bs

	key = f'sub2api-public:{site.id}:{site.domain}'
	cached = bs.waf_cache.get(key)
	if cached and cached['expires'] > time.time():
		return cached['value']
	resp = await bs.newapi_request(site, 'GET', site.status_path, _headers(site))
	data = response_data(resp)
	bs.waf_cache[key] = {'value': data, 'expires': time.time() + bs.WAF_CACHE_TTL}
	return data


async def checkin_status(site, account) -> dict:
	path = getattr(site, 'checkin_status_path', '') or site.sign_in_path.rstrip('/') + '/status'
	return response_data(await request_sub2api(site, account, 'GET', path))


async def turnstile_status(site) -> dict:
	import balance_server as bs

	try:
		settings = await public_settings(site)
		enabled = bool(settings.get('turnstile_enabled'))
		accounts = bs.load_newapi_accounts(site)
		if accounts:
			try:
				status = await checkin_status(site, accounts[0])
				enabled = bool(status.get('turnstile_required', enabled))
			except Exception:
				pass  # 未登录时用公开配置；执行签到时会按账号核实并返回实际原因。
		return {'enabled': enabled, 'site_key': settings.get('turnstile_site_key') or '', 'probed': True}
	except Exception:
		return {'enabled': True, 'site_key': '', 'probed': False}


def _amount(value) -> float:
	amount = float(value)
	if not math.isfinite(amount):
		raise ValueError('余额或用量不是有效数字')
	return amount


async def query_balance(site, account) -> dict:
	try:
		user = response_data(await request_sub2api(site, account, 'GET', site.user_info_path))
		stats = response_data(await request_sub2api(site, account, 'GET', '/api/v1/usage/dashboard/stats'))
		paid, free = _amount(user['balance']), _amount(user.get('free_balance', 0))
		return {
			'name': account.name, 'success': True,
			'quota': round(paid + free, 2), 'used': round(_amount(stats['total_actual_cost']), 2),
			'username': user.get('email') or user.get('username') or account.name,
		}
	except Exception as e:
		return {'name': account.name, 'success': False, 'error': str(e)[:180]}


async def checkin_info(site, account) -> dict:
	try:
		status = await checkin_status(site, account)
		config = status.get('config') or {}
		return {
			'name': account.name, 'success': True, 'enabled': status.get('enabled', config.get('enabled')),
			'checked_in_today': bool(status.get('checked_in_today')),
			'turnstile_required': bool(status.get('turnstile_required')),
			'total_checkins': status.get('total_check_in_days', (status.get('state') or {}).get('total_checkins')),
			'total_reward': (
				_amount((status.get('state') or {}).get('total_reward', 0)) if is_mengma(site) else
				_amount(status.get('total_free_reward', 0)) + _amount(status.get('total_paid_reward', 0))
			),
		}
	except Exception as e:
		return {'name': account.name, 'success': False, 'error': str(e)[:180]}


async def sign_in(site, account, turnstile_token: str | None = None) -> dict:
	"""先核对今日状态，已签账号不消费验证码；按每个账号的 turnstile_required 决定过验。"""
	import balance_server as bs

	try:
		status = await checkin_status(site, account)
		config = status.get('config') or {}
		if not status.get('enabled', config.get('enabled')):
			return {'name': account.name, 'success': False, 'message': '站点未开启每日签到'}
		if status.get('checked_in_today'):
			return {'name': account.name, 'success': True, 'already_signed': True, 'message': '今日已签到'}
		if status.get('turnstile_required') and not turnstile_token:
			settings = await public_settings(site)
			site_key = settings.get('turnstile_site_key') or ''
			if not site_key or not bs.get_turnstile_solver_config()['api_key']:
				return {
					'name': account.name, 'success': False, 'turnstile_blocked': True,
					'message': '签到需要 Turnstile 验证，请配置打码平台或使用浏览器签到脚本',
				}
			solved = await bs.solve_turnstile_token(site_key, site.domain.rstrip('/') + site.checkin_page_path)
			if not solved.get('success'):
				return {'name': account.name, 'success': False, 'message': f'过验失败：{solved.get("error", "未知错误")}'[:180]}
			turnstile_token = solved['token']
		resp = await request_sub2api(
			site, account, 'POST', site.sign_in_path,
			json_body=None if is_mengma(site) else {'turnstile_token': turnstile_token or ''},
		)
		data = response_data(resp)
		if is_mengma(site):
			if data.get('already_checked_in'):
				return {'name': account.name, 'success': True, 'already_signed': True, 'message': '今日已签到'}
			reward = _amount(data.get('reward_balance', 0))
			chances = int(data.get('chances_awarded', 0) or 0)
			return {
				'name': account.name, 'success': True, 'already_signed': False,
				'message': f'签到成功，盲盒奖励余额 ${reward:.4f}，获得 {chances} 次开盒机会',
				'reward_amount': reward, 'chances_awarded': chances,
			}
		already = bool(data.get('already_checked_in'))
		reward = _amount(data.get('reward_amount', 0))
		pool = '付费额度' if data.get('today_pool') == 'paid' else '免费额度'
		return {
			'name': account.name, 'success': True, 'already_signed': already,
			'message': '今日已签到' if already else f'签到成功，获得 ${reward:g} {pool}',
		}
	except Exception as e:
		return {'name': account.name, 'success': False, 'message': str(e)[:180]}
