"""Sub2API 协议、Token 续期与签到调度的离线回归测试。"""

import asyncio
import json

import pytest
from starlette.requests import Request

import balance_server as bs
from server import sub2api


class Response:
	def __init__(self, data=None, status=200, code=0, message='ok'):
		self.status_code = status
		self.payload = {'code': code, 'message': message, 'data': data}

	def json(self):
		return self.payload


@pytest.fixture
def site(tmp_path, monkeypatch):
	monkeypatch.setattr(bs, 'NEWAPI_SITES_FILE', tmp_path / 'sites.json')
	monkeypatch.setattr(bs, 'NEWAPI_SEED_SITES', [])
	monkeypatch.setattr(bs.NewapiSite, 'accounts_path', lambda self: tmp_path / f'{self.id}_accounts.json')
	monkeypatch.setattr(bs.NewapiSite, 'state_path', lambda self: tmp_path / f'{self.id}_state.json')
	monkeypatch.setattr(bs, 'USAGE_FILE', tmp_path / 'usage.json')
	monkeypatch.setattr(bs, 'CONFIG_FILE', tmp_path / 'config.json')
	monkeypatch.setattr(bs, '_SITE_STATUS_FILE', tmp_path / 'status.json')
	monkeypatch.setattr(bs, '_site_status', {})
	sub2api._refresh_locks.clear()
	bs.waf_cache.clear()
	bs.newapi_checkin_states.clear()
	s = bs.NewapiSite(id='subtest', label='Sub test', domain='https://sub.example', type='sub2api')
	bs.save_newapi_sites([s])
	yield s
	sub2api._refresh_locks.clear()
	bs.waf_cache.clear()
	bs.newapi_checkin_states.clear()


@pytest.fixture
def account(site):
	a = bs.NewapiAccountItem(name='demo', access_token='old-access', refresh_token='old-refresh', user_id='1')
	bs.save_newapi_accounts(site, [a])
	return a


@pytest.fixture
def upstream(monkeypatch):
	routes, calls = {}, []

	async def request(s, method, path, headers, json_body=None, **kw):
		calls.append({'method': method, 'path': path, 'headers': headers, 'body': json_body})
		response = routes[(method, path)]
		if isinstance(response, list):
			response = response.pop(0) if len(response) > 1 else response[0]
		if isinstance(response, Exception):
			raise response
		return response

	monkeypatch.setattr(bs, 'newapi_request', request)
	return routes, calls


def test_protocol_defaults_preserve_newapi_and_allow_overrides():
	old = bs.NewapiSite(id='old', label='Old', domain='https://old.example')
	assert old.type == 'newapi' and old.quota_per_unit == 500000
	new = bs.NewapiSite(id='new', label='New', domain='https://new.example', type='sub2api')
	assert (new.user_info_path, new.sign_in_path, new.status_path) == (
		'/api/v1/auth/me', '/api/v1/check-in', '/api/v1/settings/public',
	)
	assert new.api_user_key == '' and new.quota_per_unit == 1
	custom = bs.NewapiSite(**{**new.model_dump(), 'sign_in_path': '/custom/check-in'})
	assert custom.sign_in_path == '/custom/check-in'
	mengma = bs.NewapiSite(id='mengmaai', label='MengMa AI', domain='https://mengmaai.pro', type='sub2api')
	assert mengma.sign_in_path == '/api/v1/checkin/checkin'
	assert mengma.checkin_status_path == '/api/v1/checkin/status'
	assert mengma.checkin_page_path == '/checkin'
	assert mengma.lottery_supported and mengma.lottery_hour == 0


def test_accounts_api_preserves_refresh_token(site, account):
	out = asyncio.run(bs.get_site_accounts(site.id))
	assert out['accounts'][0]['refresh_token'] == 'old-refresh'
	assert asyncio.run(bs.post_site_accounts(site.id, {'accounts': out['accounts']}))['success']
	assert bs.load_newapi_accounts(site)[0].refresh_token == 'old-refresh'


def test_password_only_sub2api_account_can_be_saved_without_access_token(site):
	account = bs.NewapiAccountItem(name='password-only', username='demo@example.com', password='demo-password')
	assert account.access_token == '' and account.refresh_token == ''
	bs.save_newapi_accounts(site, [account])
	saved = bs.load_newapi_accounts(site)[0]
	assert saved.username == 'demo@example.com' and saved.password


def test_probe_identifies_sub2api_without_claiming_checkin_enabled(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response(status=404)
	routes[('GET', site.status_path)] = Response({'version': '0.2.18', 'site_name': 'Demo', 'turnstile_enabled': True})

	async def page(domain):
		return {}

	monkeypatch.setattr(bs, 'probe_page_protection', page)
	out = asyncio.run(bs.probe_site({'domain': site.domain}))
	assert out['success'] and out['info']['type'] == 'sub2api'
	assert out['info']['quota_per_unit'] == 1
	assert out['info']['checkin_enabled'] is None


def test_probe_identifies_mengma_custom_checkin_and_blindbox(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response(status=404)
	routes[('GET', '/api/v1/settings/public')] = Response({
		'version': '0.2.27-a6-busyfix', 'site_name': 'MengMa AI', 'turnstile_enabled': False,
	})
	monkeypatch.setattr(bs, 'probe_page_protection', lambda domain: _resolved({}))
	out = asyncio.run(bs.probe_site({'domain': 'https://mengmaai.pro'}))
	assert out['success'] and out['info']['type'] == 'sub2api'
	assert out['info']['checkin_page_path'] == '/checkin'
	assert out['info']['lottery_supported'] is True


async def _resolved(value):
	return value


def test_mengma_checkin_uses_its_status_and_no_body_checkin_routes(site, account, upstream):
	routes, calls = upstream
	mengma = bs.NewapiSite(id='mengmaai', label='MengMa AI', domain='https://mengmaai.pro', type='sub2api')
	routes[('GET', '/api/v1/checkin/status')] = Response({
		'config': {'enabled': True, 'lottery_enabled': True},
		'checked_in_today': False,
		'state': {'chances': 2, 'current_streak': 4, 'total_checkins': 9},
	})
	routes[('POST', '/api/v1/checkin/checkin')] = Response({
		'reward_balance': 0.125, 'chances_awarded': 2, 'streak': 4,
	})
	info = asyncio.run(sub2api.checkin_info(mengma, account))
	out = asyncio.run(sub2api.sign_in(mengma, account))
	assert info['success'] and info['enabled'] and not info['checked_in_today']
	assert out['success'] and '$0.125' in out['message'] and '2 次' in out['message']
	assert [(c['method'], c['path'], c['body']) for c in calls] == [
		('GET', '/api/v1/checkin/status', None),
		('GET', '/api/v1/checkin/status', None),
		('POST', '/api/v1/checkin/checkin', None),
	]


def test_mengma_already_signed_status_prevents_duplicate_checkin(site, account, upstream):
	routes, calls = upstream
	mengma = bs.NewapiSite(id='mengmaai', label='MengMa AI', domain='https://mengmaai.pro', type='sub2api')
	routes[('GET', '/api/v1/checkin/status')] = Response({
		'config': {'enabled': True}, 'checked_in_today': True,
		'state': {'chances': 1, 'current_streak': 1, 'total_checkins': 1},
	})
	out = asyncio.run(sub2api.sign_in(mengma, account))
	assert out['success'] and out['already_signed']
	assert len(calls) == 1 and calls[0]['method'] == 'GET'


def test_already_signed_does_not_post_or_solve(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True, 'checked_in_today': True, 'turnstile_required': True})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and out['already_signed']
	assert len(calls) == 1


@pytest.mark.parametrize('pool', ['free', 'paid'])
def test_checkin_uses_json_token_and_sub2api_response(site, account, upstream, pool):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True, 'checked_in_today': False})
	routes[('POST', site.sign_in_path)] = Response({'reward_amount': .25, 'today_pool': pool, 'already_checked_in': False})
	out = asyncio.run(bs.sign_in_newapi(site, account, turnstile_token='verified-token'))
	assert out['success'] and not out['already_signed']
	assert '$0.25' in out['message']
	assert ('免费额度' if pool == 'free' else '付费额度') in out['message']
	assert calls[-1]['body'] == {'turnstile_token': 'verified-token'}
	assert calls[-1]['headers']['Authorization'] == 'Bearer old-access'
	assert 'new-api-user' not in calls[-1]['headers']
	assert '?' not in calls[-1]['path']


def test_turnstile_solver_uses_checkin_page(site, account, upstream, monkeypatch):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True, 'turnstile_required': True})
	routes[('GET', site.status_path)] = Response({'turnstile_site_key': 'site-key'})
	routes[('POST', site.sign_in_path)] = Response({'reward_amount': 1})
	monkeypatch.setattr(bs, 'get_turnstile_solver_config', lambda: {'api_key': 'fake-key'})
	solver_calls = []

	async def solve(key, url):
		solver_calls.append((key, url))
		return {'success': True, 'token': 'solved-token'}

	monkeypatch.setattr(bs, 'solve_turnstile_token', solve)
	assert asyncio.run(bs.sign_in_newapi(site, account))['success']
	assert solver_calls == [('site-key', site.domain + '/check-in')]
	assert calls[-1]['body'] == {'turnstile_token': 'solved-token'}


def test_required_turnstile_without_solver_returns_actionable_error(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True, 'turnstile_required': True})
	routes[('GET', site.status_path)] = Response({'turnstile_site_key': 'site-key'})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert not out['success'] and out['turnstile_blocked']
	assert '浏览器' in out['message']
	assert all(c['method'] == 'GET' for c in calls)


def test_turnstile_failure_does_not_submit_checkin(site, account, upstream, monkeypatch):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True, 'turnstile_required': True})
	routes[('GET', site.status_path)] = Response({'turnstile_site_key': 'site-key'})
	monkeypatch.setattr(bs, 'get_turnstile_solver_config', lambda: {'api_key': 'fake-key'})

	async def solve(key, url):
		return {'success': False, 'error': 'no balance'}

	monkeypatch.setattr(bs, 'solve_turnstile_token', solve)
	assert not asyncio.run(bs.sign_in_newapi(site, account))['success']
	assert all(c['method'] == 'GET' for c in calls)


def test_checkin_timeout_does_not_repeat_post(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True})
	routes[('POST', site.sign_in_path)] = TimeoutError('timeout')
	assert not asyncio.run(bs.sign_in_newapi(site, account))['success']
	assert sum(c['method'] == 'POST' for c in calls) == 1


def test_disabled_checkin_does_not_post(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': False})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert not out['success'] and '未开启' in out['message']
	assert len(calls) == 1


def test_expired_access_token_refreshes_and_persists_both_tokens(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'balance': 1})]
	routes[('POST', '/api/v1/auth/refresh')] = Response({'access_token': 'new-access', 'refresh_token': 'new-refresh'})
	assert asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path)).status_code == 200
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.access_token, saved.refresh_token) == ('new-access', 'new-refresh')
	assert calls[1]['body'] == {'refresh_token': 'old-refresh'}
	assert calls[2]['headers']['Authorization'] == 'Bearer new-access'


def test_concurrent_401_responses_share_one_refresh(site, account, monkeypatch):
	calls = []

	async def request(s, method, path, headers, json_body=None, **kw):
		calls.append((method, path))
		await asyncio.sleep(0)
		if path == '/api/v1/auth/refresh':
			return Response({'access_token': 'new-access', 'refresh_token': 'new-refresh'})
		return Response({'balance': 1}) if headers['Authorization'] == 'Bearer new-access' else Response(status=401)

	monkeypatch.setattr(bs, 'newapi_request', request)

	async def query():
		return await asyncio.gather(*[
			sub2api.request_sub2api(site, a, 'GET', site.user_info_path) for a in [account, account.model_copy()]
		])

	assert all(r.status_code == 200 for r in asyncio.run(query()))
	assert calls.count(('POST', '/api/v1/auth/refresh')) == 1


def test_refresh_write_failure_prevents_authenticated_retry(site, account, upstream, monkeypatch):
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	routes[('POST', '/api/v1/auth/refresh')] = Response({'access_token': 'new-access', 'refresh_token': 'new-refresh'})

	def fail_save(*args):
		raise OSError('disk error')

	monkeypatch.setattr(bs, 'save_newapi_accounts', fail_save)
	with pytest.raises(OSError):
		asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path))
	assert len(calls) == 2
	assert bs.load_newapi_accounts(site)[0].access_token == 'old-access'


def test_expired_refresh_token_keeps_original_saved_credentials(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	routes[('POST', '/api/v1/auth/refresh')] = Response(status=401, code='INVALID_REFRESH_TOKEN', message='refresh expired')
	with pytest.raises(RuntimeError, match='refresh expired'):
		asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path))
	assert bs.load_newapi_accounts(site)[0].refresh_token == 'old-refresh'


def test_invalid_refresh_falls_back_to_password_login_and_persists_rotated_tokens(site, account, upstream):
	routes, calls = upstream
	account.username = 'demo@example.com'
	account.password = 'demo-password'
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'balance': 2, 'free_balance': 1})]
	routes[('POST', '/api/v1/auth/refresh')] = Response(status=401, code='INVALID_REFRESH_TOKEN', message='invalid refresh token')
	routes[('GET', site.status_path)] = Response({'turnstile_enabled': False, 'site_name': 'Demo'})
	routes[('POST', '/api/v1/auth/login')] = Response({
		'access_token': 'password-access', 'refresh_token': 'password-refresh', 'expires_in': 3600,
	})

	response = asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path))
	assert response.status_code == 200
	login_call = next(call for call in calls if call['path'] == '/api/v1/auth/login')
	assert login_call['body'] == {'email': 'demo@example.com', 'password': 'demo-password'}
	assert login_call['headers']['Referer'] == site.domain + '/login'
	assert calls[-1]['headers']['Authorization'] == 'Bearer password-access'
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.access_token, saved.refresh_token, saved.username, saved.password) == (
		'password-access', 'password-refresh', 'demo@example.com', 'demo-password',
	)


def test_password_login_without_refresh_token_is_supported(site, upstream):
	routes, calls = upstream
	account = bs.NewapiAccountItem(name='demo', username='demo@example.com', password='demo-password')
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'balance': 2, 'free_balance': 0})]
	routes[('GET', site.status_path)] = Response({'turnstile_enabled': False})
	routes[('POST', '/api/v1/auth/login')] = Response({'access_token': 'password-access', 'refresh_token': 'password-refresh'})

	assert asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path)).status_code == 200
	assert not any(call['path'] == '/api/v1/auth/refresh' for call in calls)
	assert next(call for call in calls if call['path'] == '/api/v1/auth/login')['body']['email'] == 'demo@example.com'


def test_password_fallback_solves_turnstile_when_site_requires_it(site, account, upstream, monkeypatch):
	routes, calls = upstream
	site.domain = 'https://sub.100xlabs.space'
	account.username = 'demo@example.com'
	account.password = 'demo-password'
	bs.save_newapi_sites([site])
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'balance': 1})]
	routes[('POST', '/api/v1/auth/refresh')] = Response(status=401, code='INVALID_REFRESH_TOKEN', message='invalid refresh token')
	routes[('GET', site.status_path)] = Response({'turnstile_enabled': True, 'turnstile_site_key': 'site-key'})
	routes[('POST', '/api/v1/auth/login')] = Response({'access_token': 'fresh-access', 'refresh_token': 'fresh-refresh'})
	monkeypatch.setattr(bs, 'get_turnstile_solver_config', lambda: {'api_key': 'test-key'})
	solved = []

	async def solve(key, url):
		solved.append((key, url))
		return {'success': True, 'token': 'login-turnstile'}

	monkeypatch.setattr(bs, 'solve_turnstile_token', solve)
	assert asyncio.run(sub2api.request_sub2api(site, account, 'GET', site.user_info_path)).status_code == 200
	login_call = next(call for call in calls if call['path'] == '/api/v1/auth/login')
	assert login_call['body'] == {
		'email': 'demo@example.com', 'password': 'demo-password', 'turnstile_token': 'login-turnstile',
	}
	assert solved == [('site-key', site.domain + '/login')]


def test_concurrent_invalid_refreshes_share_one_password_login(site, account, monkeypatch):
	calls = []
	account.username = 'demo@example.com'
	account.password = 'demo-password'
	bs.save_newapi_accounts(site, [account])

	async def request(s, method, path, headers, json_body=None, **kwargs):
		calls.append((method, path))
		await asyncio.sleep(0)
		if path == site.status_path:
			return Response({'turnstile_enabled': False})
		if path == '/api/v1/auth/refresh':
			return Response(status=401, code='INVALID_REFRESH_TOKEN', message='invalid refresh token')
		if path == '/api/v1/auth/login':
			await asyncio.sleep(0.01)
			return Response({'access_token': 'password-access', 'refresh_token': 'password-refresh'})
		return Response({'balance': 1}) if headers.get('Authorization') == 'Bearer password-access' else Response(status=401)

	monkeypatch.setattr(bs, 'newapi_request', request)

	async def query():
		return await asyncio.gather(*[
			sub2api.request_sub2api(site, a, 'GET', site.user_info_path)
			for a in (account, account.model_copy())
		])

	responses = asyncio.run(query())
	assert all(response.status_code == 200 for response in responses)
	assert calls.count(('POST', '/api/v1/auth/login')) == 1
	assert bs.load_newapi_accounts(site)[0].refresh_token == 'password-refresh'


def test_expired_token_without_refresh_returns_clear_message(site, account, upstream):
	account.refresh_token = ''
	bs.save_newapi_accounts(site, [account])
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'refresh_token' in out['error']
	assert len(calls) == 1


def test_balance_includes_both_pools_and_actual_lifetime_spend(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = Response({'balance': 2.25, 'free_balance': 30.5, 'email': 'demo@example.com'})
	routes[('GET', '/api/v1/usage/dashboard/stats')] = Response({'total_actual_cost': 18.75, 'total_cost': 999})
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert out['success'] and out['quota'] == 32.75 and out['used'] == 18.75


def test_business_error_is_not_recorded_as_zero_balance(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = Response({'balance': 0}, code='DISABLED', message='account disabled')
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'quota' not in out


def test_checkin_info_normalizes_sub2api_status(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({
		'enabled': True, 'checked_in_today': True, 'total_check_in_days': 12,
		'total_free_reward': 5.5, 'total_paid_reward': 1.25,
	})
	out = asyncio.run(bs.newapi_checkin_info(site, account))
	assert out['checked_in_today'] and out['total_checkins'] == 12 and out['total_reward'] == 6.75


def test_checkin_flow_reuses_state_machine_and_balance_snapshots(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.sign_in_path + '/status')] = Response({'enabled': True})
	routes[('POST', site.sign_in_path)] = Response({'reward_amount': 1, 'today_pool': 'free'})
	routes[('GET', site.user_info_path)] = Response({'balance': 2, 'free_balance': 10})
	routes[('GET', '/api/v1/usage/dashboard/stats')] = Response({'total_actual_cost': 3})
	asyncio.run(bs.run_newapi_checkin(site))
	state = bs.newapi_state(site)
	assert not state['running'] and state['accounts']['demo']['status'] == 'signed'
	assert json.loads(site.state_path().read_text())['accounts']['demo']['status'] == 'signed'
	assert bs.load_latest_balances()['subtest:demo']['quota'] == 12


def test_collect_imports_web_auth_and_refresh_token(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = Response({'id': 7, 'email': 'user@example.com', 'balance': 1})
	monkeypatch.setattr(bs, 'COLLECT_KEY', 'fake-collect-key')
	request = Request({'type': 'http', 'method': 'POST', 'headers': [(b'origin', b'https://sub.example')]})
	req = bs.CollectRequest(site_url=site.domain, access_token='web-token', refresh_token='refresh-token', key='fake-collect-key')
	out = asyncio.run(bs.collect_token(req, request))
	assert json.loads(out.body)['success']
	assert out.headers['Access-Control-Allow-Origin'] == site.domain
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.name, saved.user_id, saved.refresh_token) == ('user@example.com', '7', 'refresh-token')


def test_keys_endpoint_rejects_sub2api_without_calling_newapi_keys(site, account):
	ctx, error = asyncio.run(bs.resolve_key_ctx(f'site:{site.id}:0'))
	assert ctx is None and '原站管理' in error
