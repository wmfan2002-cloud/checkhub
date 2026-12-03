"""ChatflowsAI 独立签到接口与中午周期的离线回归。"""

import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

import balance_server as bs
from server import chatflows, lottery, sites, sub2api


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
	bs.newapi_checkin_states.clear()
	bs.waf_cache.clear()
	sub2api._refresh_locks.clear()
	s = bs.NewapiSite(id='chatflows-test', label='ChatflowsAI', domain='https://ai.chatflowsai.com', type='chatflows')
	bs.save_newapi_sites([s])
	yield s
	bs.newapi_checkin_states.clear()
	bs.waf_cache.clear()
	sub2api._refresh_locks.clear()


@pytest.fixture
def account(site):
	a = bs.NewapiAccountItem(name='demo', access_token='old-access', refresh_token='old-refresh', user_id='7')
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


def test_chatflows_defaults_keep_sub2api_auth_but_use_custom_checkin(site):
	assert site.user_info_path == '/api/v1/auth/me'
	assert site.status_path == '/api/v1/settings/public'
	assert site.sign_in_path == '/api/checkin'
	assert site.checkin_page_path == '/checkin/' and site.checkin_hour == 12
	assert site.quota_per_unit == 1 and site.api_user_key == ''
	assert site.auto_checkin and not site.auto_lottery


@pytest.mark.parametrize('hour', [-1, 24, True, '12'])
def test_schedule_hour_requires_an_integer_in_range(site, hour):
	with pytest.raises(ValidationError):
		bs.NewapiSite(**{**site.model_dump(), 'checkin_hour': hour})


def test_probe_recognizes_custom_menu_and_does_not_use_login_captcha(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/status')] = Response(status=404)
	routes[('GET', site.status_path)] = Response({
		'version': '0.2.18', 'site_name': 'ChatflowsAI', 'turnstile_enabled': True,
		'custom_menu_items': [{'id': 'daily-checkin', 'url': site.domain + '/checkin/'}],
	})

	async def page(domain):
		return {}

	monkeypatch.setattr(bs, 'probe_page_protection', page)
	out = asyncio.run(bs.probe_site({'domain': site.domain}))
	assert out['success'] and out['info']['type'] == 'chatflows'
	assert out['info']['checkin_hour'] == 12 and out['info']['checkin_page_path'] == '/checkin/'
	assert not out['info']['turnstile_check'] and out['info']['checkin_enabled'] is None
	assert not chatflows.is_site('https://lookalike.example', routes[('GET', site.status_path)].payload['data'])


def test_already_claimed_period_skips_submission_and_solver(site, account, upstream):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': False})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and out['already_signed'] and '本轮' in out['message']
	assert [(c['method'], c['path']) for c in calls] == [('GET', '/api/checkin/status')]


def test_checkin_submits_empty_body_and_reads_actual_amount(site, account, upstream):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	routes[('POST', '/api/checkin')] = Response({'amount': 50})
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and not out['already_signed'] and out['reward_amount'] == 50
	assert '50 额度' in out['message']
	assert calls[-1]['body'] is None and calls[-1]['path'] == '/api/checkin'
	assert calls[-1]['headers']['Authorization'] == 'Bearer old-access'
	assert calls[-1]['headers']['Referer'] == site.domain + '/checkin/'
	assert 'new-api-user' not in calls[-1]['headers']


@pytest.mark.parametrize('http_status', [200, 409])
def test_concurrent_409_is_confirmed_as_already_claimed(site, account, upstream, http_status):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = [Response({'can_checkin': True}), Response({'can_checkin': False})]
	routes[('POST', '/api/checkin')] = Response(status=http_status, code=409, message='本轮已签到')
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert out['success'] and out['already_signed']
	assert sum(c['method'] == 'POST' for c in calls) == 1 and len(calls) == 3


def test_409_without_confirmed_claim_is_a_failure(site, account, upstream):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	routes[('POST', '/api/checkin')] = Response(status=409, code=409)
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert not out['success'] and '未确认' in out['message']
	assert sum(c['method'] == 'POST' for c in calls) == 1


@pytest.mark.parametrize('data', [{}, {'can_checkin': 'false'}, {'can_checkin': None}])
def test_malformed_status_is_not_mistaken_for_already_claimed(site, account, upstream, data):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = Response(data)
	out = asyncio.run(bs.sign_in_newapi(site, account))
	assert not out['success'] and 'can_checkin' in out['message']
	assert all(c['method'] == 'GET' for c in calls)


def test_timeout_does_not_repeat_checkin_post(site, account, upstream):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	routes[('POST', '/api/checkin')] = TimeoutError('timeout')
	assert not asyncio.run(bs.sign_in_newapi(site, account))['success']
	assert sum(c['method'] == 'POST' for c in calls) == 1


@pytest.mark.parametrize('amount', [None, 'NaN', -1, 'Infinity'])
def test_invalid_reward_is_not_reported_as_success(site, account, upstream, amount):
	routes, _ = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	routes[('POST', '/api/checkin')] = Response({'amount': amount})
	assert not asyncio.run(bs.sign_in_newapi(site, account))['success']


def test_info_preserves_upstream_period_and_reset(site, account, upstream):
	routes, _ = upstream
	routes[('GET', '/api/checkin/status')] = Response({
		'can_checkin': False, 'period_key': '2026-11-23', 'next_reset_at': '2026-11-24T12:00:00+08:00',
		'checked_in_at': '2026-11-23T13:00:00+08:00',
	})
	out = asyncio.run(bs.newapi_checkin_info(site, account))
	assert out['success'] and out['checked_in_today'] and not out['turnstile_required']
	assert out['period_key'] == '2026-11-23' and out['next_reset_at'] == '2026-11-24T12:00:00+08:00'
	assert not asyncio.run(bs.newapi_turnstile_status(site))['enabled']


def test_custom_status_401_uses_existing_refresh_and_saves_rotated_tokens(site, account, upstream):
	routes, calls = upstream
	routes[('GET', '/api/checkin/status')] = [Response(status=401, code=401), Response({'can_checkin': True})]
	routes[('POST', '/api/v1/auth/refresh')] = Response({'access_token': 'new-access', 'refresh_token': 'new-refresh'})
	routes[('POST', '/api/checkin')] = Response({'amount': 50})
	assert asyncio.run(bs.sign_in_newapi(site, account))['success']
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.access_token, saved.refresh_token) == ('new-access', 'new-refresh')
	assert calls[1]['body'] == {'refresh_token': 'old-refresh'}
	assert calls[-1]['headers']['Authorization'] == 'Bearer new-access'


def test_checkin_flow_updates_state_and_existing_balance_snapshots(site, account, upstream):
	routes, _ = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	routes[('POST', '/api/checkin')] = Response({'amount': 50})
	routes[('GET', '/api/v1/auth/me')] = Response({'id': 7, 'email': 'demo@example.com', 'balance': 125})
	routes[('GET', '/api/v1/usage/dashboard/stats')] = Response({'total_actual_cost': 25})
	asyncio.run(bs.run_newapi_checkin(site))
	state = bs.newapi_state(site)
	assert not state['running'] and state['accounts']['demo']['status'] == 'signed'
	assert json.loads(site.state_path().read_text())['accounts']['demo']['status'] == 'signed'
	assert bs.load_latest_balances()[site.id + ':demo']['quota'] == 125
	assert bs._newapi_checkin_status_payload(site)['checkin_hour'] == 12


def test_later_auto_batch_does_not_repeat_notifications_for_an_earlier_failure(site, account, monkeypatch):
	bad = bs.NewapiAccountItem(name='bad', access_token='bad-token')
	bs.save_newapi_accounts(site, [account, bad])
	now = datetime.now()
	bs.newapi_state(site).update({
		'period': sites.site_checkin_period(site, now),
		'started_at': now.isoformat(),
		'accounts': {'bad': {'status': 'failed', 'message': 'earlier failure'}, 'demo': {'status': 'pending'}},
	})
	notifications = []

	async def sign_in(_site, _account, turnstile_token=None):
		return {'success': True, 'message': 'signed'}

	async def query_balance(_site, _account):
		return {'success': False}

	monkeypatch.setattr(bs, 'sign_in_newapi', sign_in)
	monkeypatch.setattr(bs, 'query_balance_newapi', query_balance)
	monkeypatch.setattr(bs, 'notify_configured', lambda: True)
	monkeypatch.setattr(bs, 'get_notify_config', lambda: {'on_checkin_failed': True})
	monkeypatch.setattr(bs, 'send_webhook_notify', lambda *args: notifications.append(args))

	asyncio.run(bs.run_newapi_checkin(site, trigger='auto', account_names=['demo']))
	assert not notifications


def test_collect_imports_chatflows_login_token_and_refresh(site, upstream, monkeypatch):
	routes, _ = upstream
	routes[('GET', '/api/v1/auth/me')] = Response({'id': 7, 'email': 'demo@example.com', 'balance': 100})
	monkeypatch.setattr(bs, 'COLLECT_KEY', 'test-collect')
	request = Request({'type': 'http', 'method': 'POST', 'headers': [(b'origin', site.domain.encode())]})
	out = asyncio.run(bs.collect_token(bs.CollectRequest(
		site_url=site.domain, access_token='web-token', refresh_token='refresh-token', key='test-collect',
	), request))
	assert json.loads(out.body)['success']
	saved = bs.load_newapi_accounts(site)[0]
	assert (saved.name, saved.user_id, saved.refresh_token) == ('demo@example.com', '7', 'refresh-token')


def test_chatflows_is_not_sent_to_newapi_keys_or_sub2api_lottery(site, account):
	ctx, error = asyncio.run(bs.resolve_key_ctx(f'site:{site.id}:0'))
	assert ctx is None and '原站' in error
	with pytest.raises(HTTPException) as exc:
		asyncio.run(lottery.get_lottery_settings(site.id))
	assert exc.value.status_code == 400


def test_server_browser_script_works_without_a_turnstile_key(site, account, upstream):
	routes, _ = upstream
	routes[('GET', '/api/checkin/status')] = Response({'can_checkin': True})
	out = asyncio.run(sites.site_checkin_script(site.id))
	assert out['success'] and out['pending'] == 1
	assert out['page_url'] == site.domain + '/checkin/'
	assert '"type": "chatflows"' in out['script'] and '"site_key": ""' in out['script']


def _previous_run(site, stamp, status='signed'):
	bs.newapi_state(site).update({
		'started_at': stamp, 'date': stamp[:10], 'total': 1, 'accounts': {'demo': {'status': status}},
	})


def test_noon_period_survives_midnight_and_restart(site, account):
	_previous_run(site, '2026-11-23 13:00:00')
	bs.save_newapi_checkin_state(site)
	bs.newapi_checkin_states.clear()
	bs.load_newapi_checkin_state(site)
	assert sites.site_checkin_run_complete(site, datetime(2026, 11, 24, 0, 5))
	assert sites.site_checkin_run_complete(site, datetime(2026, 11, 24, 11, 59, 59))
	assert not sites.site_checkin_run_complete(site, datetime(2026, 11, 24, 12))


def test_scheduler_waits_for_noon_reset_grace_then_starts_once(site, account, monkeypatch):
	_previous_run(site, '2026-11-22 13:00:00')
	calls = []

	def start(s, trigger, account_names=None):
		calls.append((s.id, trigger, account_names))
		bs.newapi_state(s)['running'] = True
		return True

	monkeypatch.setattr(bs, 'start_newapi_checkin', start)
	for now in [datetime(2026, 11, 23, 0, 5), datetime(2026, 11, 23, 11, 59), datetime(2026, 11, 23, 12, 0, 9)]:
		asyncio.run(sites.run_scheduled_site_checkins(now))
	assert not calls
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 23, 12, 0, 10)))
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 23, 12, 1)))
	assert calls == [(site.id, 'auto', ['demo'])]


def test_new_accounts_are_collected_by_the_running_scheduler(site, account, monkeypatch):
	_previous_run(site, '2026-11-23 13:00:00')
	bs.save_newapi_accounts(site, [account, bs.NewapiAccountItem(name='added', access_token='added-token')])
	calls = []
	monkeypatch.setattr(bs, 'start_newapi_checkin', lambda s, trigger, account_names=None: calls.append((s.id, trigger, account_names)))
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 23, 15)))
	assert calls == [(site.id, 'auto', ['added'])]


def test_auto_disabled_and_empty_sites_are_not_started(site, account, monkeypatch):
	calls = []
	monkeypatch.setattr(bs, 'start_newapi_checkin', lambda s, trigger, account_names=None: calls.append(s.id))
	site.auto_checkin = False
	bs.save_newapi_sites([site])
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 23, 15)))
	site.auto_checkin = True
	bs.save_newapi_sites([site])
	bs.save_newapi_accounts(site, [])
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 23, 15)))
	assert not calls


def test_default_sites_keep_midnight_schedule_and_chatflows_keeps_noon(site, account, monkeypatch):
	ordinary = bs.NewapiSite(id='ordinary', label='Ordinary', domain='https://ordinary.example')
	bs.save_newapi_sites([ordinary, site])
	bs.save_newapi_accounts(ordinary, [account])
	_previous_run(ordinary, '2026-11-23 01:00:00')
	_previous_run(site, '2026-11-23 13:00:00')
	calls = []
	monkeypatch.setattr(bs, 'start_newapi_checkin', lambda s, trigger, account_names=None: calls.append(s.id))
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 24, 0, 0, 10)))
	assert calls == ['ordinary']
	assert ordinary.checkin_hour == 0
	assert sites.next_site_checkin_at(site, datetime(2026, 11, 24, 1)).isoformat() == '2026-11-24T12:00:10+08:00'


def test_per_account_schedule_starts_only_due_accounts(site, monkeypatch):
	accounts = [
		bs.NewapiAccountItem(name='early', access_token='a', checkin_time='13:10'),
		bs.NewapiAccountItem(name='late', access_token='b', checkin_time='21:00'),
		bs.NewapiAccountItem(name='default', access_token='c'),
		bs.NewapiAccountItem(name='done', access_token='d', checkin_time='14:00'),
	]
	bs.save_newapi_accounts(site, accounts)
	period = '2026-11-24'
	bs.newapi_state(site).update({
		'period': period,
		'started_at': period + 'T13:00:00+08:00',
		'accounts': {'done': {'status': 'signed'}},
	})
	calls = []

	def start(s, trigger, account_names=None):
		calls.append((s.id, trigger, account_names))
		return True

	monkeypatch.setattr(bs, 'start_newapi_checkin', start)
	asyncio.run(sites.run_scheduled_site_checkins(datetime(2026, 11, 24, 18)))
	assert calls == [(site.id, 'auto', ['early', 'default'])]


def test_scheduler_uses_beijing_time_even_for_utc_clock(site, account):
	assert sites.site_checkin_period(site, datetime(2026, 11, 23, 3, 59, tzinfo=timezone.utc)) == '2026-11-22'
	assert sites.site_checkin_period(site, datetime(2026, 11, 23, 4, 0, tzinfo=timezone.utc)) == '2026-11-23'
