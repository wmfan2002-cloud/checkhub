"""ChatflowsAI 独立签到服务：Sub2API 登录 JWT、北京时间中午重置。"""

from urllib.parse import urlsplit

from server import sub2api

CHATFLOWS_DEFAULTS = {
	**sub2api.SUB2API_DEFAULTS,
	'sign_in_path': '/api/checkin',
	'checkin_page_path': '/checkin/',
	'checkin_hour': 12,
}


def is_site(domain: str, settings: dict) -> bool:
	"""只识别已核实的自定义签到服务，其他 Sub2API 站点继续使用标准适配。"""
	if urlsplit(domain).hostname != 'ai.chatflowsai.com':
		return False
	return any(
		isinstance(item, dict)
		and urlsplit(str(item.get('url') or '')).hostname == 'ai.chatflowsai.com'
		and urlsplit(str(item.get('url') or '')).path.rstrip('/') == '/checkin'
		for item in settings.get('custom_menu_items') or []
	)


async def checkin_status(site, account) -> dict:
	data = sub2api.response_data(await sub2api.request_sub2api(
		site, account, 'GET', site.sign_in_path.rstrip('/') + '/status',
	))
	if not isinstance(data.get('can_checkin'), bool):
		raise RuntimeError('签到状态缺少 can_checkin，无法确认本轮是否已签')
	return data


async def turnstile_status(site) -> dict:
	# 独立签到页面没有验证码；Sub2API 登录页的验证码设置不适用于这个服务。
	return {'enabled': False, 'site_key': '', 'probed': True}


async def checkin_info(site, account) -> dict:
	try:
		status = await checkin_status(site, account)
		return {
			'name': account.name, 'success': True, 'enabled': True,
			'checked_in_today': not status['can_checkin'], 'turnstile_required': False,
			'period_key': status.get('period_key'), 'next_reset_at': status.get('next_reset_at'),
			'checked_in_at': status.get('checked_in_at'),
		}
	except Exception as e:
		return {'name': account.name, 'success': False, 'error': str(e)[:180]}


def _already_signed(account) -> dict:
	return {'name': account.name, 'success': True, 'already_signed': True, 'message': '本轮已签到（每天北京时间 12 点重置）'}


async def sign_in(site, account, turnstile_token: str | None = None) -> dict:
	"""先查可签状态，空体提交一次；409 再查状态确认，不重复提交 POST。"""
	try:
		status = await checkin_status(site, account)
		if not status['can_checkin']:
			return _already_signed(account)
		resp = await sub2api.request_sub2api(site, account, 'POST', site.sign_in_path)
		try:
			payload = resp.json()
		except Exception:
			payload = {}
		conflict = resp.status_code == 409 or (isinstance(payload, dict) and payload.get('code') in (409, '409'))
		if conflict:
			if not (await checkin_status(site, account))['can_checkin']:
				return _already_signed(account)
			raise RuntimeError('站点返回签到冲突，但未确认本轮已签，请同步状态后重试')
		data = sub2api.response_data(resp)
		amount = sub2api._amount(data['amount'])
		if amount < 0:
			raise RuntimeError('站点返回了无效的签到奖励')
		return {
			'name': account.name, 'success': True, 'already_signed': False,
			'reward_amount': amount, 'message': f'签到成功，获得 {amount:g} 额度',
		}
	except Exception as e:
		return {'name': account.name, 'success': False, 'message': str(e)[:180]}
