"""管理员认证、统一路由调用及账号管理的 HTTP 回归。"""

import base64
import time

import pytest
from fastapi.routing import APIRoute

import balance_server as bs
from server import admin, lottery


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
	monkeypatch.setattr(bs, 'AUTH_USERNAME', 'test-admin')
	monkeypatch.setattr(bs, 'AUTH_PASSWORD', 'test:password')
	monkeypatch.setattr(bs, 'active_tokens', {})
	for name in ['NEWAPI_SITES_FILE', 'NEW_ACCOUNTS_FILE', 'AGENTROUTER_ACCOUNTS_FILE', 'CONFIG_FILE', 'USAGE_FILE', '_SITE_STATUS_FILE']:
		monkeypatch.setattr(bs, name, tmp_path / (name.lower() + '.json'))
	monkeypatch.setattr(bs, 'NEWAPI_SEED_SITES', [])
	monkeypatch.setattr(bs.NewapiSite, 'accounts_path', lambda self: tmp_path / f'{self.id}_accounts.json')
	monkeypatch.setattr(bs.NewapiSite, 'state_path', lambda self: tmp_path / f'{self.id}_checkin.json')
	monkeypatch.setattr(bs.NewapiSite, 'lottery_state_path', lambda self: tmp_path / f'{self.id}_lottery.json')
	monkeypatch.setattr(bs, '_site_status', {})
	bs.newapi_checkin_states.clear()
	lottery._states.clear()
	site = bs.NewapiSite(id='demo', label='Demo', domain='https://demo.example', type='sub2api')
	bs.save_newapi_sites([site])
	yield tmp_path
	bs.newapi_checkin_states.clear()
	lottery._states.clear()


@pytest.fixture
def auth(sandbox):
	value = base64.b64encode(b'test-admin:test:password').decode()
	return {'Authorization': 'Basic ' + value}


def test_basic_auth_accepts_password_with_colon(api_client, auth):
	status, data, _ = api_client('GET', '/api/check-auth', headers=auth)
	assert status == 200 and data['authenticated']
	status, _, headers = api_client('GET', '/api/sites', headers=auth)
	assert status == 200 and headers['cache-control'] == 'no-store'


@pytest.mark.parametrize('header', ['', 'Basic ???', 'Basic ' + base64.b64encode(b'test-admin:wrong').decode(), 'Bearer missing'])
def test_missing_or_invalid_auth_cannot_read_admin_data(api_client, sandbox, header):
	status, _, _ = api_client('GET', '/api/admin/accounts/export', headers={'Authorization': header})
	assert status == 401


def test_bearer_login_and_expiry_still_work(api_client, sandbox):
	status, result, _ = api_client('POST', '/api/login', {'username': 'test-admin', 'password': 'test:password'})
	assert status == 200 and result['expires_in'] == bs.TOKEN_EXPIRE_SECONDS
	headers = {'Authorization': 'Bearer ' + result['token']}
	assert api_client('GET', '/api/admin/accounts', headers=headers)[0] == 200
	bs.active_tokens[result['token']] = time.time() - 1
	assert api_client('GET', '/api/admin/accounts', headers=headers)[0] == 401


def test_capabilities_cover_every_registered_business_endpoint(api_client, auth):
	status, result, _ = api_client('GET', '/api/admin/capabilities', headers=auth)
	assert status == 200
	actual = {(a['method'], a['path']) for a in result['actions']}
	expected = {(method, r.path) for r in bs.app.routes if isinstance(r, APIRoute) and r.path.startswith('/api/') and r.path not in admin._META_PATHS for method in r.methods & {'GET', 'POST', 'PUT', 'DELETE'}}
	assert actual == expected
	assert {'lottery.start', 'accounts.import', 'sites.checkin.script', 'keys.create'} <= {a['action'] for a in result['actions']}


def test_public_api_markdown_is_available_without_admin_auth_and_matches_source():
	import asyncio
	from pathlib import Path
	from urllib.parse import urlsplit

	async def request():
		url = urlsplit('/API.md')
		scope = {
			'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'GET',
			'scheme': 'https', 'path': url.path, 'raw_path': url.path.encode(), 'query_string': b'',
			'root_path': '', 'server': ('testserver', 443), 'client': ('127.0.0.1', 1234),
			'headers': [(b'user-agent', b'Mozilla/5.0')],
		}
		finished = asyncio.Event()
		events = []
		sent_body = False

		async def receive():
			nonlocal sent_body
			if not sent_body:
				sent_body = True
				return {'type': 'http.request', 'body': b'', 'more_body': False}
			await finished.wait()
			return {'type': 'http.disconnect'}

		async def send(message):
			events.append(message)
			if message['type'] == 'http.response.body' and not message.get('more_body', False):
				finished.set()

		await asyncio.wait_for(bs.app(scope, receive, send), timeout=10)
		start = next(event for event in events if event['type'] == 'http.response.start')
		body = b''.join(event.get('body', b'') for event in events if event['type'] == 'http.response.body')
		return start['status'], {key.decode(): value.decode() for key, value in start['headers']}, body

	status, headers, body = asyncio.run(request())
	expected = (Path(bs.__file__).parent / 'docs' / 'ALL_API_SKILL.md').read_bytes()
	assert status == 200 and body == expected
	assert headers['content-type'].startswith('text/markdown')
	assert 'no-store' in headers['cache-control']


def test_schema_explains_basic_and_bearer(api_client, auth):
	status, result, _ = api_client('GET', '/api/admin/schema', headers=auth)
	assert status == 200
	assert result['components']['securitySchemes']['AdminBasic']['scheme'] == 'basic'
	assert result['paths']['/api/sites']['get']['security'] == [{'AdminBasic': []}, {'BearerAuth': []}]
	model = result['components']['schemas']['NewapiSite']
	assert 'chatflows' in model['properties']['type']['enum']
	assert model['properties']['checkin_hour']['maximum'] == 23


def test_execute_uses_path_query_and_existing_body_validation(api_client, auth):
	body = {'action': 'sites.accounts.save', 'path_params': {'site_id': 'demo'}, 'body': {'accounts': [{'name': 'a', 'access_token': 'fake-token', 'refresh_token': 'fake-refresh', 'checkin_time': '04:25'}]}}
	status, result, _ = api_client('POST', '/api/admin/execute', body, auth)
	assert status == 200 and result['success']
	status, result, _ = api_client('POST', '/api/admin/execute', {'action': 'sites.accounts.list', 'path_params': {'site_id': 'demo'}}, auth)
	assert status == 200 and result['result']['accounts'][0]['refresh_token'] == 'fake-refresh'
	assert result['result']['accounts'][0]['checkin_time'] == '04:25'
	status, result, _ = api_client('POST', '/api/admin/execute', {'action': 'accounts.list', 'query': {'search': 'no-match'}}, auth)
	assert status == 200 and result['result']['total'] == 0
	assert api_client('POST', '/api/admin/execute', {'action': 'accounts.add'}, auth)[0] == 422
	assert api_client('POST', '/api/admin/execute', {'action': 'sites.accounts.list'}, auth)[0] == 400


def test_execute_rejects_unknown_action_and_path_escape(api_client, auth):
	assert api_client('POST', '/api/admin/execute', {'action': 'admin_execute'}, auth)[0] == 400
	assert api_client('POST', '/api/admin/execute', {'action': 'sites.accounts.list', 'path_params': {'site_id': '../escape'}}, auth)[0] == 400


def test_account_add_update_and_safe_listing(api_client, auth):
	body = {'kind': 'site', 'site_id': 'demo', 'account': {'name': 'first', 'access_token': 'fake-token', 'refresh_token': 'fake-refresh', 'checkin_time': '06:30'}}
	status, result, _ = api_client('POST', '/api/admin/accounts/add', body, auth)
	assert status == 200 and result['ref'] == 'site:demo:0'
	_, result, _ = api_client('GET', '/api/admin/accounts', headers=auth)
	assert 'access_token' not in result['accounts'][0]
	assert api_client('POST', '/api/admin/accounts/update', {'ref': 'site:demo:0', 'expected_name': 'wrong', 'account': {'name': 'next'}}, auth)[0] == 409
	assert api_client('POST', '/api/admin/accounts/update', {'ref': 'site:demo:0', 'expected_name': 'first', 'account': {'name': 'next', 'checkin_time': '21:45'}}, auth)[0] == 200
	_, result, _ = api_client('GET', '/api/admin/accounts?include_secrets=true', headers=auth)
	assert result['accounts'][0]['refresh_token'] == 'fake-refresh' and result['accounts'][0]['name'] == 'next'
	assert result['accounts'][0]['checkin_time'] == '21:45'


def test_cookie_edits_preserve_all_shared_config_sections(api_client, auth):
	bs._atomic_write_json(bs.CONFIG_FILE, {'accounts': [], 'email': {'email_pass': 'fake-smtp'}, 'notify': {'url': 'fake-url'}, 'turnstile_solver': {'api_key': 'fake-key'}})
	body = {'kind': 'cookie', 'account': {'name': 'cookie', 'cookies': {'session': 'fake-cookie'}, 'api_user': '3'}}
	assert api_client('POST', '/api/admin/accounts/add', body, auth)[0] == 200
	config = bs._read_json_cached(bs.CONFIG_FILE)
	assert config['email']['email_pass'] == 'fake-smtp' and config['notify']['url'] == 'fake-url' and config['turnstile_solver']['api_key'] == 'fake-key'


def test_import_export_roundtrip_and_delete_validation(api_client, auth):
	accounts = [{'kind': 'site', 'provider': 'demo', 'name': 'a', 'access_token': 'fake', 'refresh_token': 'refresh'}, {'kind': 'login', 'name': 'b', 'username': 'user', 'password': 'fake-pass'}]
	assert api_client('POST', '/api/admin/accounts/import', {'accounts': accounts}, auth)[0] == 200
	_, result, _ = api_client('GET', '/api/admin/accounts/export', headers=auth)
	assert api_client('POST', '/api/admin/accounts/import', {'accounts': result['accounts'], 'mode': 'replace'}, auth)[0] == 200
	status, _, _ = api_client('POST', '/api/admin/accounts/delete', {'refs': ['site:demo:0', 'login:99']}, auth)
	assert status == 400 and len(bs.load_newapi_accounts(bs.get_newapi_site('demo'))) == 1
	assert api_client('POST', '/api/admin/accounts/delete', {'refs': ['site:demo:0']}, auth)[1]['removed'] == 1


def test_superapi_password_credentials_import_as_site_accounts(api_client, auth, sandbox):
	superapi = bs.NewapiSite(id='superapi', label='SuperAPI', domain='https://superapi.buzz')
	bs.save_newapi_sites([bs.get_newapi_site('demo'), superapi])
	body = {'accounts': [{
		'provider': 'superapi', 'name': 'user@example.com', 'access_token': '', 'user_id': '',
		'auth_mode': 'password', 'username': 'user@example.com', 'password': 'fake-password',
	}]}
	status, result, _ = api_client('POST', '/api/admin/accounts/import', body, auth)
	assert status == 200 and result['imported'] == 1
	saved = bs.load_newapi_accounts(superapi)
	assert len(saved) == 1
	assert (saved[0].auth_mode, saved[0].username, saved[0].password) == (
		'password', 'user@example.com', body['accounts'][0]['password'],
	)
	_, listed, _ = api_client('GET', '/api/admin/accounts', headers=auth)
	account = next(row for row in listed['accounts'] if row.get('site_id') == 'superapi')
	assert 'password' not in account
	_, exported, _ = api_client('GET', '/api/admin/accounts/export', headers=auth)
	export = next(row for row in exported['accounts'] if row.get('site_id') == 'superapi')
	assert export['password'] == body['accounts'][0]['password'] and export['auth_mode'] == 'password'
	body['accounts'][0].pop('auth_mode')
	body['accounts'][0]['name'] = 'user-two@example.com'
	body['accounts'][0]['username'] = 'user-two@example.com'
	assert api_client('POST', '/api/admin/accounts/import', body, auth)[0] == 200
	saved = bs.load_newapi_accounts(superapi)
	assert [(a.name, a.auth_mode) for a in saved] == [('user@example.com', 'password'), ('user-two@example.com', 'password')]


def test_sub2api_password_only_import_as_site_account(api_client, auth, sandbox):
	body = {'accounts': [{
		'provider': 'demo', 'name': 'demo-login', 'access_token': '', 'refresh_token': '',
		'username': 'demo@example.com', 'password': 'fake-password',
	}]}
	status, result, _ = api_client('POST', '/api/admin/accounts/import', body, auth)
	assert status == 200 and result['imported'] == 1
	saved = bs.load_newapi_accounts(bs.get_newapi_site('demo'))
	assert len(saved) == 1 and saved[0].access_token == ''
	assert saved[0].username == 'demo@example.com' and saved[0].password == body['accounts'][0]['password']


def test_dedupe_uses_cookie_expiry_and_keeps_distinct_sub2api_names(api_client, auth):
	def cookie(timestamp):
		return base64.urlsafe_b64encode(f'{timestamp}|fake|sig'.encode()).decode()
	data = [{'kind': 'token', 'name': 'token', 'access_token': 'fake', 'user_id': '7'}, {'kind': 'cookie', 'name': 'old', 'api_user': '7', 'cookies': {'session': cookie(1750000000)}}, {'kind': 'cookie', 'name': 'new', 'api_user': '7', 'cookies': {'session': cookie(1760000000)}}, {'kind': 'site', 'provider': 'demo', 'name': 'x', 'access_token': 'fake'}, {'kind': 'site', 'provider': 'demo', 'name': 'y', 'access_token': 'fake'}]
	assert api_client('POST', '/api/admin/accounts/import', {'accounts': data}, auth)[0] == 200
	_, preview, _ = api_client('POST', '/api/admin/accounts/dedupe', {}, auth)
	assert preview['removed'] == 2 and len(bs.load_cookie_accounts()) == 2
	assert api_client('POST', '/api/admin/accounts/dedupe', {'apply': True}, auth)[0] == 200
	assert bs.load_cookie_accounts()[0].name == 'new' and len(bs.load_newapi_accounts(bs.get_newapi_site('demo'))) == 2


def test_invalid_import_is_validated_before_any_write(api_client, auth):
	body = {'accounts': [{'kind': 'login', 'name': 'ok', 'username': 'x', 'password': 'fake'}, {'kind': 'site', 'provider': 'not-registered', 'name': 'bad', 'access_token': 'fake'}]}
	assert api_client('POST', '/api/admin/accounts/import', body, auth)[0] == 400
	assert not bs.AGENTROUTER_ACCOUNTS_FILE.exists()


def test_usage_report_does_not_subtract_lifetime_used_from_balance(api_client, auth):
	bs.save_usage_data({'2026-11-21': {'demo:a': {'quota': 20, 'used': 1000, 'used0': 998}}, '2026-11-22': {'demo:a': {'quota': 21, 'used': 1002, 'used0': 1000}}})
	_, result, _ = api_client('GET', '/api/admin/usage/report', headers=auth)
	assert result['days'][-1]['balance'] == 21 and result['total_spend'] == 4
	assert result['days'][-1]['net_credits'] == 3
	assert api_client('GET', '/api/admin/usage/report?days=999', headers=auth)[0] == 422


def test_read_only_overview_and_guide_are_available(api_client, auth):
	status, result, _ = api_client('GET', '/api/admin/overview', headers=auth)
	assert status == 200 and result['account_count'] == 0
	assert api_client('GET', '/api/admin/guide', headers=auth)[0] == 200


def test_batch_balance_query_respects_selected_ref(api_client, auth, monkeypatch):
	api_client('POST', '/api/admin/accounts/import', {'accounts': [{'kind': 'site', 'provider': 'demo', 'name': 'a', 'access_token': 'fake'}, {'kind': 'site', 'provider': 'demo', 'name': 'b', 'access_token': 'fake'}]}, auth)
	called = []

	async def query(site_id, names=''):
		called.append((site_id, names))
		return {'success': True, 'results': [{'name': names, 'success': True, 'quota': 10, 'used': 200}]}

	monkeypatch.setattr(bs, 'query_site', query)
	status, result, _ = api_client('POST', '/api/admin/balances/query', {'refs': ['site:demo:1']}, auth)
	assert status == 200 and called == [('demo', 'b')] and result['results'][0]['ref'] == 'site:demo:1'
