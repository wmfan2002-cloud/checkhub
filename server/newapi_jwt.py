"""新版 New API 网页会话：Bearer JWT + HttpOnly 续期 Cookie。"""

import asyncio
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

SUPERAPI_DEFAULTS = {
	'request_impersonate': 'chrome',
	'api_user_key': '',
	'auth_login_path': '/api/user/login',
	'auth_refresh_path': '/api/user/auth/refresh',
	'auth_refresh_cookie': 'new_api_refresh',
}

# FreeGG uses the same HttpOnly session-refresh cookie. Its profile page is the
# observed check-in trigger; the service confirms success by measuring quota
# before and after visiting it instead of relying on a check-in write endpoint.
FREEGG_DEFAULTS = {
	**SUPERAPI_DEFAULTS,
	'auth_login_path': '',
	'checkin_page_path': '/profile',
	'auto_checkin': True,
}

_refresh_locks: dict[tuple[str, str, str, str], asyncio.Lock] = {}


def is_freegg(site) -> bool:
	return urlsplit(site.domain).hostname in ('freegg.app', 'www.freegg.app')


def _saved_account(site, account):
	import balance_server as bs

	return next((a for a in bs.load_newapi_accounts(site) if a.name == account.name and a.user_id == account.user_id), None)


def _copy_tokens(target, source):
	target.access_token, target.refresh_token = source.access_token, source.refresh_token


def _rotated_cookie(response, name: str) -> str | None:
	headers = response.headers
	values = headers.get_list('set-cookie') if hasattr(headers, 'get_list') else [headers.get('set-cookie', '')]
	rotated = None
	for value in values:
		cookies = SimpleCookie()
		cookies.load(value)
		if name in cookies:
			rotated = cookies[name].value
	return rotated


async def _password_login(site, account):
	"""在冷启动或 refresh cookie 过期时，用站点密码登录并取新的 JWT/cookie。"""
	import balance_server as bs

	if not (site.auth_login_path and account.username and account.password):
		raise RuntimeError('登录凭据缺失；填写 new_api_refresh Cookie，或选择账号密码登录并填写用户名、密码')
	if any(char in account.username + account.password for char in '\r\n'):
		raise RuntimeError('用户名或密码格式无效')
	headers = {
		'User-Agent': bs.USER_AGENT, 'Accept': 'application/json', 'Content-Type': 'application/json',
		'Origin': site.domain, 'Referer': site.domain.rstrip('/') + '/login',
	}
	response = await bs.newapi_request(
		site, 'POST', site.auth_login_path + '?turnstile=', headers,
		json_body={'username': account.username, 'password': account.password},
	)
	try:
		payload = response.json()
	except Exception:
		raise RuntimeError('账号密码登录接口返回非 JSON，可能遇到站点防护') from None
	if response.status_code != 200 or not isinstance(payload, dict) or not payload.get('success'):
		message = payload.get('message') if isinstance(payload, dict) else None
		raise RuntimeError(f'账号密码登录失败：{str(message or f"HTTP {response.status_code}")[:120]}')
	data = payload.get('data') or {}
	if not isinstance(data, dict) or not isinstance(data.get('access_token'), str) or not data.get('access_token'):
		if isinstance(data, dict) and (data.get('require_verification') or data.get('flow_token') or data.get('methods')):
			raise RuntimeError('该账号要求二次验证，后台无法代填验证码；请改用 new_api_refresh Cookie 登录方式')
		raise RuntimeError('账号密码登录响应缺少 access_token；请改用 new_api_refresh Cookie 登录方式')
	cookie = _rotated_cookie(response, site.auth_refresh_cookie)
	if not cookie:
		raise RuntimeError('账号密码登录成功但没有下发 new_api_refresh Cookie，无法维持自动登录')
	return data['access_token'], cookie


async def request(site, account, method: str, path: str, json_body=None, *, persist: bool = True):
	"""401 后续期一次；同账号并发共享锁，轮换凭据落盘后才重试原请求。"""
	import balance_server as bs

	if persist:
		current = _saved_account(site, account)
		if current is not None:
			_copy_tokens(account, current)
	failed = account.access_token, account.refresh_token
	response = await bs.newapi_request(site, method, path, bs._newapi_headers(site, account), json_body=json_body)
	if response.status_code != 401:
		return response
	lock = _refresh_locks.setdefault((site.id, site.domain, account.name, account.user_id), asyncio.Lock())
	async with lock:
		current = _saved_account(site, account) if persist else None
		if current is not None and (current.access_token, current.refresh_token) != failed:
			_copy_tokens(account, current)
		elif (account.access_token, account.refresh_token) == failed:
			if account.auth_mode == 'password':
				token, refresh_token = await _password_login(site, account)
			else:
				if not site.auth_refresh_path or not site.auth_refresh_cookie:
					raise RuntimeError('站点未配置可用的 Cookie 续期方式')
				cookie = account.refresh_token.strip()
				if not cookie:
					raise RuntimeError('请提供 new_api_refresh Cookie，或在登录方式中选择账号密码')
				if any(char in cookie for char in ';\r\n'):
					raise RuntimeError('续期 Cookie 只填写 new_api_refresh 的值，不要填写完整 Cookie 请求头')
				headers = {
					'User-Agent': bs.USER_AGENT, 'Accept': 'application/json', 'Content-Type': 'application/json',
					'Origin': site.domain, 'Referer': site.domain.rstrip('/') + site.checkin_page_path,
					'Cookie': f'{site.auth_refresh_cookie}={cookie}',
				}
				refreshed = await bs.newapi_request(site, 'POST', site.auth_refresh_path, headers)
				try:
					payload = refreshed.json()
				except Exception:
					raise RuntimeError('续期接口返回非 JSON，可能遇到站点防护') from None
				if refreshed.status_code != 200 or not isinstance(payload, dict) or not payload.get('success'):
					raise RuntimeError('登录续期失败，请重新登录原站并更新 new_api_refresh Cookie')
				data = payload.get('data') or {}
				token = data.get('access_token') if isinstance(data, dict) else None
				if not isinstance(token, str) or not token:
					raise RuntimeError('登录续期响应缺少 access_token')
				rotated = _rotated_cookie(refreshed, site.auth_refresh_cookie)
				if rotated == '':
					raise RuntimeError('原站清除了登录续期 Cookie，请重新登录后采集')
				refresh_token = cookie if rotated is None else rotated
			if persist:
				accounts = bs.load_newapi_accounts(site)
				current = next((a for a in accounts if a.name == account.name and a.user_id == account.user_id), None)
				if current is not None and (current.access_token, current.refresh_token) != failed:
					_copy_tokens(account, current)
				else:
					account.access_token, account.refresh_token = token, refresh_token
					if current is not None:
						_copy_tokens(current, account)
					bs.save_newapi_accounts(site, accounts)
			else:
				account.access_token, account.refresh_token = token, refresh_token
	return await bs.newapi_request(site, method, path, bs._newapi_headers(site, account), json_body=json_body)
