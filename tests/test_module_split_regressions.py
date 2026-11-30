"""模块化拆分（server/ 包）遗留问题的回归测试，外加本地部署必需的出口配置。

拆分时有两类问题，CI 都是全绿的：
- 20 处名字没跟着搬过去（ruff F821 能扫出来），调用到就是 NameError → HTTP 500：
  保存 Token / AgentRouter 账号、Cookie 签到启动与状态、代理诊断全挂；
- agentrouter / mihomo / sites 三个 router 没挂到 app 上，19 个端点在 HTTP 层根本不存在，
  请求全部落进 SPA 兜底路由回「未知接口」404。

其余用例都是直接调函数的，会绕过路由；所以第一条专门从路由表层面检查。
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import balance_server as bs

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
	"""账号文件、站点注册表、用量快照全部指到 tmp_path，避免碰真实配置。"""
	monkeypatch.setattr(bs, 'NEW_ACCOUNTS_FILE', tmp_path / 'new_accounts_config.json')
	monkeypatch.setattr(bs, 'AGENTROUTER_ACCOUNTS_FILE', tmp_path / 'agentrouter_accounts.json')
	monkeypatch.setattr(bs, 'USAGE_FILE', tmp_path / 'daily_usage.json')
	monkeypatch.setattr(bs, 'NEWAPI_SITES_FILE', tmp_path / 'newapi_sites.json')
	monkeypatch.setattr(bs, 'NEWAPI_SEED_SITES', [])
	monkeypatch.setattr(bs.NewapiSite, 'accounts_path', lambda self: tmp_path / f'{self.id}_accounts.json')
	monkeypatch.setattr(bs.NewapiSite, 'state_path', lambda self: tmp_path / f'{self.id}_checkin_state.json')
	# query_site 成功后会记站点健康状态：内存字典 + 落盘，两者都得隔离，否则测试站点会混进真实的 site_status.json
	monkeypatch.setattr(bs, '_SITE_STATUS_FILE', tmp_path / 'site_status.json')
	monkeypatch.setattr(bs, '_site_status', {})
	monkeypatch.setattr(
		bs,
		'anyrouter_checkin_state',
		{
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
			'accounts': {},
			'logs': [],
		},
	)
	return tmp_path


# ===== 路由：server/ 下每个 router 的端点都必须在 SPA 兜底之前注册 =====


def test_server包里声明的端点都能经路由访问到():
	"""漏 include_router 的话，端点照样能被测试直接调用，但 HTTP 请求永远到不了它。"""
	import re

	routes = [r for r in bs.app.routes if hasattr(r, 'path')]
	catch_all = next(i for i, r in enumerate(routes) if r.path == '/{full_path:path}')
	assert catch_all == len(routes) - 1, 'SPA 兜底必须是最后一条路由，否则它后面的端点全被吃掉'
	reachable = {(m, r.path) for r in routes[:catch_all] if hasattr(r, 'methods') for m in r.methods}

	declared = []
	for f in sorted((ROOT / 'server').glob('*.py')):
		router = f'{f.stem}_router'
		for method, path in re.findall(rf"@{router}\.(get|post|put|delete)\('([^']+)'\)", f.read_text(encoding='utf-8')):
			declared.append((method.upper(), path, f.name))
	assert declared, '一个端点都没扫到，正则或目录结构变了'
	missing = [f'{m} {p}（{name}）' for m, p, name in declared if (m, p) not in reachable]
	assert not missing, '以下端点没有挂到 app 上（漏了 app.include_router）：\n' + '\n'.join(missing)


# ===== Cookie 签到：_anyrouter_checkin_status_payload 在迁移中丢失 =====


def test_cookie签到状态端点能返回(sandbox):
	bs.anyrouter_checkin_state['accounts'] = {
		'a': {'status': 'signed', 'message': '签到成功', 'time': 't'},
		'b': {'status': 'failed', 'message': '失败', 'time': 't'},
	}
	out = asyncio.run(bs.anyrouter_checkin_status())
	assert out['success'] is True
	st = out['status']
	assert (st['signed'], st['failed'], st['done']) == (1, 1, 2)
	assert {a['name'] for a in st['accounts']} == {'a', 'b'}


def test_cookie签到启动在运行中时带回状态而不是500(sandbox):
	bs.anyrouter_checkin_state['running'] = True
	out = asyncio.run(bs.anyrouter_checkin_start())
	assert out['success'] is False
	assert out['status']['running'] is True


# ===== 保存账号：路径常量没导入 =====


def test_保存Token账号写到配置的路径(sandbox):
	accounts = [{'name': 't1', 'access_token': 'x' * 16, 'user_id': '1'}]
	out = asyncio.run(bs.save_token_accounts({'accounts': accounts}))
	assert out['success'] is True, out
	assert json.loads((sandbox / 'new_accounts_config.json').read_text(encoding='utf-8'))[0]['name'] == 't1'


def test_保存AgentRouter账号写到配置的路径(sandbox):
	accounts = [{'name': 'a1', 'username': 'u@example.com', 'password': 'p'}]
	out = asyncio.run(bs.save_login_accounts({'accounts': accounts}))
	assert out['success'] is True, out
	assert json.loads((sandbox / 'agentrouter_accounts.json').read_text(encoding='utf-8'))[0]['name'] == 'a1'


# ===== 代理诊断：函数体里的名字一个都没导入 =====


def test_代理诊断端点能返回且带出两个出口(sandbox):
	out = asyncio.run(bs.get_proxy_info())
	assert out['success'] is True
	assert set(out['proxy']) >= {'url', 'source', 'direct', 'has_credentials', 'reachable'}
	# agentrouter 出口单列，前端据此解释「anyrouter 通、agentrouter 不通」这类半通状态
	assert set(out['agentrouter_proxy']) == {'url', 'direct'}


# ===== 站点查询：concurrency 为 0 时回落到全局并发上限 =====


def test_站点并发为0时不会因常量未导入而崩(sandbox, monkeypatch):
	(sandbox / 'newapi_sites.json').write_text(
		json.dumps([{'id': 's', 'label': 'S', 'domain': 'https://s.example', 'concurrency': 0}]), encoding='utf-8'
	)
	(sandbox / 's_accounts.json').write_text(
		json.dumps([{'name': 'n', 'access_token': 'tok', 'user_id': '1'}]), encoding='utf-8'
	)

	async def fake_bal(site, acc):
		return {'name': acc.name, 'success': True, 'quota': 1.0, 'used': 2.0, 'username': ''}

	monkeypatch.setattr(bs, 'query_balance_newapi', fake_bal)
	out = asyncio.run(bs.query_site('s'))
	assert out['success'] is True


# ===== 手动查询余额写今日快照（总览页读的是快照）=====


def test_手动查询站点余额会写今日快照(sandbox, monkeypatch):
	(sandbox / 'newapi_sites.json').write_text(
		json.dumps([{'id': 's', 'label': 'S', 'domain': 'https://s.example'}]), encoding='utf-8'
	)
	(sandbox / 's_accounts.json').write_text(
		json.dumps([{'name': 'n', 'access_token': 'tok', 'user_id': '1'}]), encoding='utf-8'
	)

	async def fake_bal(site, acc):
		return {'name': acc.name, 'success': True, 'quota': 24.36, 'used': 3100.64, 'username': ''}

	monkeypatch.setattr(bs, 'query_balance_newapi', fake_bal)
	asyncio.run(bs.query_site('s'))
	day = next(iter(bs.load_usage_data().values()))
	assert day['s:n']['quota'] == 24.36


def test_批量记账不覆盖当天基线(sandbox):
	bs.record_usage_results('anyrouter', [{'name': 'a', 'success': True, 'quota': -0.64, 'used': 3100.64}])
	bs.record_usage_results('anyrouter', [{'name': 'a', 'success': True, 'quota': 24.36, 'used': 3100.64}])
	entry = next(iter(bs.load_usage_data().values()))['anyrouter:a']
	assert entry['quota'] == 24.36, '余额要取最新一次'
	assert entry['used0'] == 3100.64, '今日用量基线只认当天第一次'


def test_批量记账跳过失败结果(sandbox):
	assert bs.record_usage_results('anyrouter', [{'name': 'a', 'success': False, 'error': 'x'}]) == 0
	assert bs.load_usage_data() == {}


# ===== 添加站点：拒绝裸域名要留日志 =====


def test_保存站点拒绝裸域名时会打日志(sandbox, capsys):
	out = asyncio.run(bs.save_sites({'sites': [{'id': 'a', 'label': 'A', 'domain': 'api.example.com/'}]}))
	assert out['success'] is False
	assert '[SITES]' in capsys.readouterr().out, '拒绝原因必须进服务端日志，否则只能靠用户复述报错'


# ===== SPA 托管：重新构建后旧 chunk 必须 404 =====


def test_静态资源不存在时给404而不是HTML():
	"""vite build 会清空 dist，老页面来取旧 chunk 必须拿到 404；

	回退成 HTML 的话浏览器会把一份 200 的 HTML 当 JS 解析，报出来的错跟真正原因毫无关系。
	"""
	assert asyncio.run(bs.frontend_catch_all('assets/sites-page-旧hash.js')).status_code == 404
	assert asyncio.run(bs.frontend_catch_all('favicon-nope.ico')).status_code == 404


def test_SPA路由回退到入口HTML且不许缓存(monkeypatch, tmp_path):
	dist = tmp_path / 'dist'
	dist.mkdir()
	(dist / 'index.html').write_text('<html>ok</html>', encoding='utf-8')
	monkeypatch.setattr(bs, 'FRONTEND_DIST', dist)
	resp = asyncio.run(bs.frontend_catch_all('sites'))
	assert resp.status_code == 200
	assert 'no-cache' in resp.headers['cache-control'] or 'no-store' in resp.headers['cache-control']


# ===== 上游出口：UPSTREAM_PROXY / AGENTROUTER_PROXY =====


def _config_in_subprocess(tmp_path: Path, env_overrides: dict) -> tuple[str, str]:
	"""在独立进程里导入 server.config 的副本，读出两个出口。

	config 在导入期求值且会读仓库根的 .env，所以拷一份到没有 .env 的临时目录再导入，
	保证只受这里给的环境变量影响。
	"""
	pkg = tmp_path / 'server'
	pkg.mkdir()
	(pkg / '__init__.py').write_text('', encoding='utf-8')
	shutil.copy(ROOT / 'server' / 'config.py', pkg / 'config.py')
	env = {k: v for k, v in os.environ.items() if k not in ('UPSTREAM_PROXY', 'AGENTROUTER_PROXY', 'HTTPS_PROXY', 'HTTP_PROXY')}
	env.update(env_overrides)
	env['PYTHONPATH'] = str(tmp_path)
	code = 'import server.config as c; print(repr(c._LOCAL_PROXY)); print(repr(c._AGENTROUTER_PROXY))'
	out = subprocess.run([sys.executable, '-c', code], cwd=tmp_path, env=env, capture_output=True, text=True, check=True)
	lines = [ln for ln in out.stdout.splitlines() if not ln.startswith('[PROXY]')]
	return eval(lines[0]), eval(lines[1])  # noqa: S307 —— 自己打印的 repr


def test_出口默认走本地代理(tmp_path):
	assert _config_in_subprocess(tmp_path, {}) == ('http://127.0.0.1:7890', 'http://127.0.0.1:7890')


def test_UPSTREAM_PROXY显式置空即直连且不连带agentrouter(tmp_path):
	# anyrouter 在墙外机器上只能直连；agentrouter 前面是阿里云 WAF，直连拿到的是 challenge 页
	assert _config_in_subprocess(tmp_path, {'UPSTREAM_PROXY': ''}) == ('', 'http://127.0.0.1:7890')


def test_AGENTROUTER_PROXY可以单独配(tmp_path):
	got = _config_in_subprocess(tmp_path, {'UPSTREAM_PROXY': '', 'AGENTROUTER_PROXY': 'http://10.0.0.2:1080'})
	assert got == ('', 'http://10.0.0.2:1080')


def test_未设置UPSTREAM_PROXY时兼容HTTPS_PROXY(tmp_path):
	assert _config_in_subprocess(tmp_path, {'HTTPS_PROXY': 'http://10.0.0.3:8080'})[0] == 'http://10.0.0.3:8080'
