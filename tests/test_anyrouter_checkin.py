"""AnyRouter uses NewAPI's built-in check-in route and scoped dashboard PATs."""

import asyncio

import balance_server as bs
from server import cookies


class Response:
	status_code = 200
	text = ''

	def __init__(self, payload):
		self.payload = payload

	def json(self):
		return self.payload


def test_newapi_personal_access_token_can_check_in_without_user_id(monkeypatch):
	account = cookies.TokenAccountItem(name='pat-user', access_token='nap_test-token')
	calls = []

	async def request(method, url, headers, cookies=None, json_body=None):
		calls.append((method, url, headers, cookies, json_body))
		return Response({
			'success': True,
			'message': 'Check-in successful',
			'data': {'quota_awarded': 500_000},
		})

	monkeypatch.setattr(cookies, 'anyrouter_request', request)
	monkeypatch.setattr(cookies, 'anyrouter_block_reason', lambda response: None)

	result = asyncio.run(cookies.sign_in_with_token(account, {'acw_tc': 'waf'}))

	assert cookies.ANYROUTER_CONFIG['sign_in_path'] == '/api/user/checkin'
	assert result == {
		'name': 'pat-user', 'success': True,
		'message': '签到成功，获得 $1 额度', 'already_signed': False,
	}
	method, url, headers, sent_cookies, body = calls[0]
	assert method == 'POST' and url == 'https://anyrouter.top/api/user/checkin'
	assert headers['Authorization'] == 'Bearer nap_test-token'
	assert 'new-api-user' not in headers
	assert sent_cookies == {'acw_tc': 'waf'} and body is None


def test_newapi_personal_access_token_already_signed_is_reported_successfully(monkeypatch):
	async def request(*args, **kwargs):
		return Response({'success': False, 'message': 'Already checked in today'})

	monkeypatch.setattr(cookies, 'anyrouter_request', request)
	monkeypatch.setattr(cookies, 'anyrouter_block_reason', lambda response: None)
	result = asyncio.run(cookies.sign_in_with_token(
		cookies.TokenAccountItem(name='pat-user', access_token='nap_test-token'), {},
	))
	assert result['success'] and result['already_signed']


def test_anyrouter_daily_state_machine_includes_cookie_and_token_accounts(monkeypatch):
	state = bs._blank_checkin_state()
	cookie_account = cookies.AccountItem(name='cookie-user', cookies={'session': 's'}, api_user='1')
	token_account = cookies.TokenAccountItem(name='pat-user', access_token='nap_test-token')

	async def fake_sign_in(account, waf_cookies):
		assert waf_cookies == {'acw_tc': 'waf'}
		return {'name': account.name, 'success': True, 'message': 'Cookie signed'}

	async def fake_sign_in_with_token(account, waf_cookies):
		assert waf_cookies == {'acw_tc': 'waf'}
		return {'name': account.name, 'success': True, 'message': 'Token signed'}

	async def get_waf():
		return {'acw_tc': 'waf'}

	monkeypatch.setattr(bs, 'anyrouter_checkin_state', state)
	monkeypatch.setattr(bs, 'load_cookie_accounts', lambda: [cookie_account])
	monkeypatch.setattr(bs, 'load_token_accounts', lambda: [token_account])
	monkeypatch.setattr(bs, '_get_waf_cookies_if_needed', get_waf)
	monkeypatch.setattr(bs, 'sign_in', fake_sign_in)
	monkeypatch.setattr(cookies, 'sign_in_with_token', fake_sign_in_with_token)
	monkeypatch.setattr(cookies, 'save_anyrouter_checkin_state', lambda: None)

	asyncio.run(cookies.run_anyrouter_checkin(trigger='auto'))

	assert state['total'] == 2
	assert state['running'] is False
	assert state['signed'] == 2 and state['already'] == 0 and state['failed'] == 0
	assert {item['kind'] for item in state['accounts'].values()} == {'cookie', 'token'}
