"""SuperAPI 的 Cookie 续期、Chrome 配置和账号持久化离线回归。"""

import asyncio
import json
from datetime import datetime

import pytest
from starlette.requests import Request

import balance_server as bs
from server import newapi_jwt, sites


class Response:
	def __init__(self, data=None, status=200, success=True, cookie=None):
		self.status_code = status
		self.payload = {'success': success, 'data': data}
		self.headers = {'set-cookie': f'new_api_refresh={cookie}; HttpOnly; Path=/api/user/auth'} if cookie is not None else {}

	def json(self):
		return self.payload

	@property
	def text(self):
		return json.dumps(self.payload)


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
	bs.newapi_checkin_states.clear()
	bs.waf_cache.clear()
	newapi_jwt._refresh_locks.clear()
	s = bs.NewapiSite(id='superapi', label='SuperAPI', domain='https://superapi.buzz')
	bs.save_newapi_sites([s])
	yield s
	newapi_jwt._refresh_locks.clear()
	bs.newapi_checkin_states.clear()
	bs.waf_cache.clear()


@pytest.fixture
def account(site):
	a = bs.NewapiAccountItem(name='demo', access_token='', refresh_token='old-cookie')
	bs.save_newapi_accounts(site, [a])
	return a


@pytest.fixture
def upstream(monkeypatch):
	routes, calls = {}, []

	async def request(site, method, path, headers, json_body=None, **kwargs):
		calls.append({'method': method, 'path': path, 'headers': headers, 'body': json_body})
		response = routes[(method, path)]
		if isinstance(response, list):
			response = response.pop(0) if len(response) > 1 else response[0]
		if isinstance(response, Exception):
			raise response
		return response

	monkeypatch.setattr(bs, 'newapi_request', request)
	return routes, calls


def test_superapi_defaults_change_only_its_authentication_and_fingerprint(site, account):
	assert site.request_impersonate == 'chrome' and site.auth_refresh_cookie == 'new_api_refresh'
	assert site.auth_refresh_path == '/api/user/auth/refresh'
	assert site.sign_in_path == '/api/user/checkin' and site.checkin_hour == 0
	assert '' not in bs._newapi_headers(site, account) and 'new-api-user' not in bs._newapi_headers(site, account)
	ordinary = bs.NewapiSite(id='old', label='Old', domain='https://old.example')
	assert ordinary.request_impersonate == 'chrome131' and ordinary.auth_refresh_path == ''
	assert 'new-api-user' in bs._newapi_headers(ordinary, account)


def test_runtk_defaults_enable_newapi_key_login_and_sid_refresh():
	runtk = bs.NewapiSite(id='runtk', label='RunToken', domain='https://runtk.pro')
	assert runtk.type == 'newapi'
	assert runtk.api_user_key == 'new-api-user'
	assert runtk.auto_checkin is False
	assert runtk.auth_login_path == '/api/user/login'
	assert runtk.auth_refresh_path == '/api/user/auth/refresh'
	assert runtk.auth_refresh_header == 'X-Auth-Session'
	assert newapi_jwt.is_runtk(runtk)


def test_runtk_newapi_key_uses_standard_checkin_route_and_user_header(upstream):
	routes, calls = upstream
	runtk = bs.NewapiSite(id='runtk', label='RunToken（焕新版）', domain='https://runtk.pro')
	account = bs.NewapiAccountItem(name='demo', access_token='sk-test-token', user_id='42')
	routes[('GET', runtk.sign_in_path)] = Response({'enabled': True, 'stats': {'checked_in_today': False}})
	routes[('POST', runtk.sign_in_path)] = Response({'quota_awarded': 10000})

	out = asyncio.run(bs.sign_in_newapi(runtk, account))

	assert out['success'] and not out['already_signed']
	assert [(c['method'], c['path']) for c in calls] == [
		('GET', '/api/user/checkin'), ('POST', '/api/user/checkin'),
	]
	assert calls[-1]['headers']['Authorization'] == 'Bearer sk-test-token'
	assert calls[-1]['headers']['new-api-user'] == '42'


def test_freegg_defaults_to_cookie_refresh_without_auto_checkin():
	site = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	assert site.request_impersonate == 'chrome' and site.api_user_key == ''
	assert site.auth_refresh_path == '/api/user/auth/refresh'
	assert site.auth_refresh_cookie == 'new_api_refresh' and site.auth_login_path == ''
	assert site.sign_in_path == '/api/user/checkin' and site.checkin_page_path == '/profile'
	assert site.auto_checkin


def test_freegg_cookie_only_account_bootstraps_and_rotates_refresh_cookie(site, upstream):
	routes, calls = upstream
	freegg = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	bs.save_newapi_sites([freegg])
	account = bs.NewapiAccountItem(name='freegg-user', access_token='', refresh_token='old-freegg-cookie')
	bs.save_newapi_accounts(freegg, [account])
	routes[('GET', freegg.user_info_path)] = [
		Response(status=401, success=False), Response({'quota': 1500000, 'used_quota': 250000}),
	]
	routes[('POST', freegg.auth_refresh_path)] = Response({'access_token': 'freegg-jwt'}, cookie='rotated-freegg-cookie')

	out = asyncio.run(bs.query_balance_newapi(freegg, account))
	assert out['success'] and out['quota'] == 3 and out['used'] == .5
	saved = bs.load_newapi_accounts(freegg)[0]
	assert saved.access_token and saved.refresh_token.endswith('cookie')
	assert calls[1]['headers']['Cookie'].startswith('new_api_refresh=')
	assert calls[1]['headers']['Origin'] == freegg.domain
	assert calls[2]['headers']['Authorization'] == f'Bearer {saved.access_token}'


def test_freegg_probe_reports_cookie_refresh_defaults_and_disabled_checkin(upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response({
		'version': 'v1.0.0-rc.49', 'system_name': 'FreeGG', 'checkin_enabled': False,
		'turnstile_check': True, 'turnstile_site_key': 'site-key',
	})
	profiles = []

	async def page(domain, impersonate='chrome131'):
		profiles.append(impersonate)
		return {}

	monkeypatch.setattr(bs, 'probe_page_protection', page)
	async def auth(domain, impersonate='chrome131'):
		return {}
	monkeypatch.setattr(bs, 'probe_auth_frontend', auth)
	out = asyncio.run(bs.probe_site({'domain': 'https://freegg.app'}))
	assert out['success'] and out['info']['system_name'] == 'FreeGG'
	assert out['info']['checkin_enabled'] is False and out['info']['turnstile_check'] is False
	assert out['info']['auth_login_path'] == ''
	assert out['info']['auth_refresh_path'] == '/api/user/auth/refresh'
	assert out['info']['auth_refresh_cookie'] == 'new_api_refresh'
	assert out['info']['checkin_page_path'] == '/profile'
	assert profiles == ['chrome']


def test_freegg_checkin_status_uses_profile_page_monthly_endpoint(site, upstream):
	routes, calls = upstream
	freegg = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	account = bs.NewapiAccountItem(name='freegg-user', access_token='freegg-jwt')
	bs.save_newapi_accounts(freegg, [account])
	month = datetime.now().strftime('%Y-%m')
	path = f'/api/user/checkin?month={month}'
	routes[('GET', '/profile')] = Response()
	routes[('GET', path)] = Response({'enabled': True, 'stats': {'checked_in_today': False, 'total_checkins': 8, 'total_quota': 2400}})

	info = asyncio.run(bs.newapi_checkin_info(freegg, account))
	assert info['success'] and info['enabled'] and not info['checked_in_today']
	assert info['total_checkins'] == 8 and info['total_reward'] == 2400
	assert calls[0]['path'] == path
	assert calls[0]['headers']['Referer'] == 'https://freegg.app/profile'


def test_freegg_profile_balance_increase_confirms_checkin_without_post(site, upstream, monkeypatch):
	routes, calls = upstream
	freegg = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	account = bs.NewapiAccountItem(name='freegg-user', access_token='freegg-jwt')
	bs.save_newapi_sites([freegg])
	bs.save_newapi_accounts(freegg, [account])
	routes[('GET', '/profile')] = Response()
	balances = iter([{'success': True, 'quota': 20.02}, {'success': True, 'quota': 20.27}])

	async def query_balance(site, acc):
		return next(balances)

	monkeypatch.setattr(bs, 'query_balance_newapi', query_balance)

	result = asyncio.run(bs.sign_in_newapi(freegg, account))
	assert result['success'] and not result['already_signed'] and result['reward_amount'] == .25
	assert '余额增加 $0.25' in result['message']
	assert [(c['method'], c['path']) for c in calls] == [('GET', '/profile')]
	assert calls[0]['headers']['Referer'] == 'https://freegg.app/profile'


def test_freegg_no_balance_change_and_unavailable_status_is_not_success(site, upstream, monkeypatch):
	routes, calls = upstream
	freegg = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	account = bs.NewapiAccountItem(name='freegg-user', access_token='freegg-jwt')
	bs.save_newapi_sites([freegg])
	bs.save_newapi_accounts(freegg, [account])
	month = datetime.now().strftime('%Y-%m')
	status_path = f'/api/user/checkin?month={month}'
	routes[('GET', '/profile')] = Response()
	disabled = Response(success=False)
	disabled.payload['message'] = 'Check-in feature is not enabled'
	routes[('GET', status_path)] = disabled

	async def query_balance(site, acc):
		return {'success': True, 'quota': 20.02}

	async def no_sleep(_):
		return None

	monkeypatch.setattr(bs, 'query_balance_newapi', query_balance)
	monkeypatch.setattr(sites.asyncio, 'sleep', no_sleep)

	result = asyncio.run(bs.sign_in_newapi(freegg, account))
	assert not result['success'] and '余额未增加' in result['message']
	assert 'Check-in feature is not enabled' in result['message']
	assert [(c['method'], c['path']) for c in calls] == [('GET', '/profile'), ('GET', status_path)]


def test_freegg_no_balance_change_but_status_checked_is_already_signed(site, upstream, monkeypatch):
	routes, calls = upstream
	freegg = bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app')
	account = bs.NewapiAccountItem(name='freegg-user', access_token='freegg-jwt')
	bs.save_newapi_sites([freegg])
	bs.save_newapi_accounts(freegg, [account])
	month = datetime.now().strftime('%Y-%m')
	status_path = f'/api/user/checkin?month={month}'
	routes[('GET', '/profile')] = Response()
	routes[('GET', status_path)] = Response({'stats': {'checked_in_today': True}})

	async def query_balance(site, acc):
		return {'success': True, 'quota': 20.02}

	async def no_sleep(_):
		return None

	monkeypatch.setattr(bs, 'query_balance_newapi', query_balance)
	monkeypatch.setattr(sites.asyncio, 'sleep', no_sleep)

	result = asyncio.run(bs.sign_in_newapi(freegg, account))
	assert result['success'] and result['already_signed']
	assert [(c['method'], c['path']) for c in calls] == [('GET', '/profile'), ('GET', status_path)]


def test_freegg_turnstile_is_not_pre_solved_even_when_public_setting_is_enabled(site, upstream):
	assert asyncio.run(bs.newapi_turnstile_status(
		bs.NewapiSite(id='freegg', label='FreeGG', domain='https://freegg.app'),
	)) == {'enabled': False, 'site_key': '', 'probed': True}


def test_cookie_only_account_bootstraps_jwt_and_persists_rotated_cookie(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = [Response(status=401, success=False), Response({'quota': 1000000, 'used_quota': 250000})]
	routes[('POST', site.auth_refresh_path)] = Response({'access_token': 'new-jwt'}, cookie='new-cookie')
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert out['success'] and out['quota'] == 2 and out['used'] == .5
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.access_token, saved.refresh_token) == ('new-jwt', 'new-cookie')
	assert calls[1]['headers']['Cookie'] == 'new_api_refresh=old-cookie'
	assert calls[1]['body'] is None and 'Authorization' not in calls[1]['headers']
	assert calls[2]['headers']['Authorization'] == 'Bearer new-jwt' and 'Cookie' not in calls[2]['headers']


def test_password_mode_logs_in_and_persists_jwt_cookie_and_password(site, upstream):
	routes, calls = upstream
	account = bs.NewapiAccountItem(
		name='demo', access_token='', auth_mode='password', username='demo@example.com', password='fake-password',
	)
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'quota': 1250000, 'used_quota': 250000})]
	routes[('POST', site.auth_login_path + '?turnstile=')] = Response({
		'access_token': 'password-jwt', 'user': {'id': 7, 'username': 'demo'},
	}, cookie='password-cookie')
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert out['success'] and out['quota'] == 2.5 and out['used'] == .5
	assert calls[1]['path'] == '/api/user/login?turnstile='
	assert calls[1]['body'] == {'username': 'demo@example.com', 'password': 'fake-password'}
	assert calls[1]['headers']['Origin'] == site.domain and 'Cookie' not in calls[1]['headers']
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.access_token, saved.refresh_token, saved.auth_mode, saved.username, saved.password) == (
		'password-jwt', 'password-cookie', 'password', 'demo@example.com', 'fake-password',
	)
	assert calls[-1]['headers']['Authorization'] == 'Bearer password-jwt'


def test_custom_session_header_续期并保存旋转后的sid(site, upstream):
	routes, calls = upstream
	wududu = bs.NewapiSite(
		id='wududu', label='Wududu', domain='https://wududu.edu.kg', api_user_key='',
		auth_login_path='/api/user/login', auth_refresh_path='/api/user/auth/refresh',
		auth_refresh_header='X-Auth-Session',
	)
	account = bs.NewapiAccountItem(name='demo', access_token='', refresh_token='old-sid', auth_mode='cookie')
	bs.save_newapi_sites([wududu])
	bs.save_newapi_accounts(wududu, [account])
	routes[('GET', wududu.user_info_path)] = [Response(status=401), Response({'quota': 1500000, 'used_quota': 0})]
	routes[('POST', wududu.auth_refresh_path)] = Response({
		'access_token': 'rotated-jwt', 'session': {'sid': 'new-sid', 'current': True},
	})

	out = asyncio.run(bs.query_balance_newapi(wududu, account))

	assert out['success'] and out['quota'] == 3
	assert calls[1]['headers']['X-Auth-Session'] == 'old-sid'
	assert 'Cookie' not in calls[1]['headers']
	saved = bs.load_newapi_accounts(wududu)[0]
	assert (saved.access_token, saved.refresh_token) == ('rotated-jwt', 'new-sid')


def test_custom_session_header_password登录可初始化jwt和sid(site, upstream):
	routes, calls = upstream
	wududu = bs.NewapiSite(
		id='wududu', label='Wududu', domain='https://wududu.edu.kg', api_user_key='',
		auth_login_path='/api/user/login', auth_refresh_path='/api/user/auth/refresh',
		auth_refresh_header='X-Auth-Session',
	)
	account = bs.NewapiAccountItem(
		name='demo', access_token='', auth_mode='password', username='user@example.test', password='fake-password',
	)
	bs.save_newapi_sites([wududu])
	bs.save_newapi_accounts(wududu, [account])
	routes[('GET', wududu.user_info_path)] = [Response(status=401), Response({'quota': 1000000, 'used_quota': 0})]
	routes[('POST', wududu.auth_login_path + '?turnstile=')] = Response({
		'access_token': 'login-jwt', 'session': {'sid': 'session-sid', 'current': True},
	})

	out = asyncio.run(bs.query_balance_newapi(wududu, account))

	assert out['success'] and out['quota'] == 2
	assert calls[1]['body'] == {'username': 'user@example.test', 'password': 'fake-password'}
	saved = bs.load_newapi_accounts(wududu)[0]
	assert (saved.access_token, saved.refresh_token, saved.auth_mode) == ('login-jwt', 'session-sid', 'password')


def test_expired_token_mode_does_not_try_cookie_refresh(site, upstream):
	routes, calls = upstream
	account = bs.NewapiAccountItem(name='token-account', access_token='expired-jwt', auth_mode='token')
	routes[('GET', site.user_info_path)] = Response(status=401, success=False)
	routes[('POST', site.auth_refresh_path)] = Response({'access_token': 'should-not-be-used'}, cookie='rotated-cookie')

	result = asyncio.run(bs.query_balance_newapi(site, account))

	assert not result['success'] and result['error'] == 'HTTP 401'
	assert [call['method'] for call in calls] == ['GET']


def test_password_mode_rejects_two_factor_challenge_without_checkin_post(site, upstream):
	routes, calls = upstream
	account = bs.NewapiAccountItem(name='demo', access_token='', auth_mode='password', username='demo', password='fake-password')
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.sign_in_path)] = Response(status=401)
	routes[('POST', site.auth_login_path + '?turnstile=')] = Response({'require_verification': True, 'flow_token': 'fake-flow', 'methods': [{'method': 'email'}]})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert not out['success'] and '二次验证' in out['message']
	assert not any(call['method'] == 'POST' and call['path'] == site.sign_in_path for call in calls)


def test_password_login_failure_is_not_repeated_or_reported_as_zero_balance(site, upstream):
	routes, calls = upstream
	account = bs.NewapiAccountItem(name='demo', access_token='', auth_mode='password', username='demo', password='fake-password')
	bs.save_newapi_accounts(site, [account])
	routes[('GET', site.user_info_path)] = Response(status=401)
	routes[('POST', site.auth_login_path + '?turnstile=')] = Response(status=401, success=False)
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'quota' not in out and '账号密码登录失败' in out['error']
	assert [call['path'] for call in calls] == [site.user_info_path, site.auth_login_path + '?turnstile=']


def test_concurrent_queries_share_one_cookie_rotation(site, account, monkeypatch):
	calls = []

	async def request(site, method, path, headers, json_body=None):
		calls.append(path)
		await asyncio.sleep(0)
		if path == site.auth_refresh_path:
			return Response({'access_token': 'new-jwt'}, cookie='new-cookie')
		return Response({'quota': 1}) if headers['Authorization'] == 'Bearer new-jwt' else Response(status=401)

	monkeypatch.setattr(bs, 'newapi_request', request)

	async def query():
		return await asyncio.gather(*(newapi_jwt.request(site, a, 'GET', site.user_info_path) for a in [account, account.model_copy()]))

	assert all(response.status_code == 200 for response in asyncio.run(query()))
	assert calls.count(site.auth_refresh_path) == 1


def test_already_signed_account_refreshes_during_preflight_but_does_not_post(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path)] = [Response(status=401), Response({'enabled': True, 'stats': {'checked_in_today': True}})]
	routes[('POST', site.auth_refresh_path)] = Response({'access_token': 'new-jwt'}, cookie='new-cookie')
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and out['already_signed']
	assert not any(call['method'] == 'POST' and call['path'] == site.sign_in_path for call in calls)


def test_checkin_posts_once_after_successful_preflight(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path)] = Response({'enabled': True, 'stats': {'checked_in_today': False}})
	routes[('POST', site.sign_in_path)] = Response({'quota': 50000})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and not out['already_signed']
	assert len(calls) == 2 and calls[-1]['body'] is None


def test_auto_turnstile_preflight_is_staggered_with_the_account_batch(site, account, monkeypatch):
	second = account.model_copy(update={'name': 'second'})
	bs.save_newapi_accounts(site, [account, second])
	monkeypatch.setattr(bs, 'newapi_turnstile_status', lambda _site: _async_result({'enabled': True, 'site_key': 'key'}))
	monkeypatch.setattr(bs, 'get_turnstile_solver_config', lambda: {'api_key': 'configured', 'provider': ''})
	monkeypatch.setattr(bs, 'newapi_checkin_info', lambda _site, acc: _async_result({
		'success': True, 'checked_in_today': True, 'name': acc.name,
	}))
	calls = []

	async def observed(items, worker, *, enabled, seed=''):
		items = list(items)
		calls.append((len(items), enabled, seed))
		return await asyncio.gather(*(worker(item) for item in items))

	monkeypatch.setattr(sites, 'staggered_gather', observed)
	asyncio.run(bs.run_newapi_checkin(site, trigger='auto'))

	assert calls == [(2, True, f'site:{site.id}:preflight')]
	assert bs.newapi_state(site)['already'] == 2


async def _async_result(value):
	return value


def test_english_already_signed_message_is_normal_skip(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.sign_in_path)] = Response({'enabled': True, 'stats': {'checked_in_today': False}})
	routes[('POST', site.sign_in_path)] = Response(success=False)
	routes[('POST', site.sign_in_path)].payload['message'] = 'Already checked in today'
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and out['already_signed']


def test_checkin_timeout_does_not_repeat_submission(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.sign_in_path)] = Response({'enabled': True, 'stats': {'checked_in_today': False}})
	routes[('POST', site.sign_in_path)] = TimeoutError('timeout')
	assert not asyncio.run(bs.sign_in_newapi(site, account))['success']
	assert sum(call['method'] == 'POST' for call in calls) == 1


def test_missing_refresh_cookie_returns_actionable_error(site, account, upstream):
	account.refresh_token = ''
	bs.save_newapi_accounts(site, [account])
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'new_api_refresh' in out['error']
	assert len(calls) == 1


def test_expired_cookie_is_not_retried_or_reported_as_zero_balance(site, account, upstream):
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	routes[('POST', site.auth_refresh_path)] = Response(status=401, success=False, cookie='')
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'quota' not in out and len(calls) == 2
	assert bs.load_newapi_accounts(site)[0].refresh_token == 'old-cookie'


def test_business_failure_is_not_recorded_as_zero_balance(site, account, upstream):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = Response(success=False)
	out = asyncio.run(bs.query_balance_newapi(site, account))
	assert not out['success'] and 'quota' not in out


def test_disk_failure_prevents_authenticated_retry(site, account, upstream, monkeypatch):
	routes, calls = upstream
	routes[('GET', site.user_info_path)] = Response(status=401)
	routes[('POST', site.auth_refresh_path)] = Response({'access_token': 'new-jwt'}, cookie='new-cookie')
	monkeypatch.setattr(bs, 'save_newapi_accounts', lambda *args: (_ for _ in ()).throw(OSError('disk failure')))
	with pytest.raises(OSError):
		asyncio.run(newapi_jwt.request(site, account, 'GET', site.user_info_path))
	assert len(calls) == 2 and bs.load_newapi_accounts(site)[0].refresh_token == 'old-cookie'


def test_collector_uses_same_jwt_refresh_without_saving_verification_account(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', site.user_info_path)] = [Response(status=401), Response({'id': 9, 'username': 'user9', 'quota': 500000})]
	routes[('POST', site.auth_refresh_path)] = Response({'access_token': 'new-jwt'}, cookie='new-cookie')
	monkeypatch.setattr(bs, 'COLLECT_KEY', 'test-collector')
	request = Request({'type': 'http', 'method': 'POST', 'headers': [(b'origin', site.domain.encode())]})
	result = asyncio.run(bs.collect_token(bs.CollectRequest(site_url=site.domain, access_token='', refresh_token='old-cookie', key='test-collector'), request))
	assert result['success']
	saved = bs.load_newapi_accounts(site)
	assert len(saved) == 1 and saved[0].name == 'user9'
	assert (saved[0].access_token, saved[0].refresh_token) == ('new-jwt', 'new-cookie')


def test_superapi_request_uses_current_chrome_session(site, monkeypatch):
	calls = []

	class Session:
		def request(self, method, url, headers, json):
			return Response({'version': 'test'})

	def session(key, **kwargs):
		calls.append((key, kwargs))
		return Session()

	monkeypatch.setattr(bs, '_get_cffi_session', session)
	bs.protection_cache.pop(site.domain, None)
	response = asyncio.run(sites.newapi_request(site, 'GET', site.status_path, {}, _auto_bypass=False))
	assert response.status_code == 200
	assert calls == [('newapi:superapi:chrome', {'impersonate': 'chrome'})]


def test_probe_reports_checkin_and_cookie_configuration(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', site.status_path)] = Response({'version': 'v1', 'system_name': 'SuperAPI', 'checkin_enabled': True, 'turnstile_check': False})
	profiles = []

	async def page(domain, impersonate='chrome131'):
		profiles.append(impersonate)
		return {}

	monkeypatch.setattr(bs, 'probe_page_protection', page)
	async def auth(domain, impersonate='chrome131'):
		return {}
	monkeypatch.setattr(bs, 'probe_auth_frontend', auth)
	out = asyncio.run(bs.probe_site({'domain': site.domain}))
	assert out['success'] and out['info']['checkin_enabled'] and not out['info']['turnstile_check']
	assert out['info']['auth_refresh_cookie'] == 'new_api_refresh' and profiles == ['chrome']


def test_probe_recognizes_runtk_fork_without_public_version(upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response({
		'system_name': 'RunToken（焕新版）', 'quota_per_unit': 500000,
		'checkin_enabled': True, 'turnstile_check': False, 'password_login_enabled': True,
	})

	async def protection(*_args, **_kwargs):
		return {}

	async def auth(*_args, **_kwargs):
		return {}

	monkeypatch.setattr(bs, 'probe_page_protection', protection)
	monkeypatch.setattr(bs, 'probe_auth_frontend', auth)
	out = asyncio.run(bs.probe_site({'domain': 'https://runtk.pro'}))

	assert out['success'] and out['info']['type'] == 'newapi'
	assert out['info']['system_name'] == 'RunToken（焕新版）'
	assert out['info']['version'] == '未公开版本 · New API 二开'
	assert out['info']['checkin_enabled'] and not out['info']['turnstile_check']
	assert out['info']['auth_login_path'] == '/api/user/login'
	assert out['info']['auth_refresh_path'] == '/api/user/auth/refresh'
	assert out['info']['auth_refresh_header'] == 'X-Auth-Session'
	assert out['info']['auth_capabilities']['password_login']['enabled']


def test_probe_does_not_accept_missing_version_for_unknown_newapi_forks(upstream):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response({'system_name': 'Unknown Fork'})
	out = asyncio.run(bs.probe_site({'domain': 'https://unknown.example'}))
	assert not out['success'] and 'version' in out['error']
