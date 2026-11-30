"""服务器生成脚本的配置、转义与页面 API 回归。"""

import asyncio
import json
import re

import balance_server as bs
from server import scripts, sites


def test_generated_script_escapes_names_and_keeps_protocol_paths():
	site = bs.NewapiSite(id='x', label='X', domain='https://x.example', type='sub2api')
	account = bs.NewapiAccountItem(name='a"</script>', access_token='fake-token')
	code = scripts.build_checkin_script(site, [account], {'site_key': 'dynamic-key'})
	config = json.loads(re.search(r'const C = (.*);', code).group(1))
	assert config['accounts'][0]['name'] == account.name
	assert config['path'] == '/api/v1/check-in' and config['site_key'] == 'dynamic-key'
	assert '</script>' not in code and 'innerHTML' not in code


def test_script_api_skips_already_signed_and_keeps_refreshed_token(tmp_path, monkeypatch):
	monkeypatch.setattr(bs, 'NEWAPI_SITES_FILE', tmp_path / 'sites.json')
	monkeypatch.setattr(bs.NewapiSite, 'accounts_path', lambda self: tmp_path / 'accounts.json')
	site = bs.NewapiSite(id='s', label='S', domain='https://s.example', type='sub2api')
	bs.save_newapi_sites([site])
	bs.save_newapi_accounts(site, [bs.NewapiAccountItem(name='done', access_token='old'), bs.NewapiAccountItem(name='pending', access_token='old')])
	bs.newapi_checkin_states.clear()

	async def info(s, account):
		account.access_token = 'refreshed-token'
		return {'success': True, 'checked_in_today': account.name == 'done'}

	async def turnstile(s):
		return {'enabled': True, 'site_key': 'dynamic-key'}

	monkeypatch.setattr(bs, 'newapi_checkin_info', info)
	monkeypatch.setattr(bs, 'newapi_turnstile_status', turnstile)
	out = asyncio.run(sites.site_checkin_script('s'))
	assert out['pending'] == 1 and out['total'] == 2
	config = json.loads(re.search(r'const C = (.*);', out['script']).group(1))
	assert config['accounts'][0]['access_token'] == 'refreshed-token'
	assert out['page_url'] == 'https://s.example/check-in'
	bs.newapi_checkin_states.clear()
