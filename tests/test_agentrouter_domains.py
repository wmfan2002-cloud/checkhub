"""AgentRouter 域名故障转移（主域 agentrouter.org → 备用域 ps.air-outer.com）。

两个域名是同一套 new-api 后端，但 cookie 与域名绑定，且主域可能被墙 / 被 WAF 拦 /
直接 5xx。这里用假 Session 覆盖四种情形：
- 主域 5xx / 连接异常 → 自动切备用域，且读余额也打备用域；
- 主域 429 / 密码错是业务应答，不触发故障转移（换域名也救不了）；
- 全部域名不可用时报清楚每个域名的原因；
- 成功后记住可用域名，后续请求优先走它。

    .venv/bin/python -m pytest tests/test_agentrouter_domains.py -q
"""

import asyncio
import json

import pytest

import balance_server as bs
from server import agentrouter as ar

PRIMARY = 'https://agentrouter.org'
BACKUP = 'https://ps.air-outer.com'


class FakeResponse:
	def __init__(self, status_code=200, payload=None, body=None):
		self.status_code = status_code
		self.text = body if body is not None else json.dumps(payload or {})
		self.headers = {'content-type': 'application/json'}
		self.cookies = {}

	def json(self):
		return json.loads(self.text)


LOGIN_OK = FakeResponse(payload={
	'success': True,
	'data': {'id': 105950, 'username': 'u', 'quota': 0, 'used_quota': 0, 'checked_in': False},
})
SELF_OK = FakeResponse(payload={
	'success': True,
	'data': {'id': 105950, 'username': 'u', 'quota': 1012500000, 'used_quota': 5000000},
})
WAF_SLIDE = FakeResponse(body=(
	'<!doctype html><meta name="aliyun_waf_aa" content="ff92"><script>'
	'var captcha = new SlideCaptcha();</script>'
))


class DomainSession:
	"""按域名返回预设响应：`routes[domain]` 是响应对象，或一个要抛出的异常实例。"""

	def __init__(self, routes, cookies=None):
		self.routes = routes
		self.cookies = dict(cookies or {})
		self.calls = []

	@staticmethod
	def _domain(url: str) -> str:
		for d in (PRIMARY, BACKUP):
			if url.startswith(d):
				return d
		return url

	def _pick(self, url):
		self.calls.append(url)
		result = self.routes[self._domain(url)]
		if isinstance(result, Exception):
			raise result
		return result

	def post(self, url, **kw):
		return self._pick(url)

	def get(self, url, **kw):
		return self._pick(url)


@pytest.fixture(autouse=True)
def clean_state(monkeypatch, tmp_path):
	"""域名偏好是模块级全局，不清理会让用例互相污染；session 缓存/落盘同样要隔离。"""
	monkeypatch.setattr(ar, '_preferred_domain', None)
	monkeypatch.setattr(bs, 'AGENTROUTER_SESSION_FILE', tmp_path / 'agentrouter_sessions.json')
	bs._agentrouter_key_sessions.clear()
	yield
	bs._agentrouter_key_sessions.clear()


def _patch_session(monkeypatch, session):
	monkeypatch.setattr(bs, '_get_cffi_session', lambda key, proxies=None: session)


# ===== 故障转移 =====


def test_主域5xx时自动改用备用域且余额也打备用域(monkeypatch):
	sess = DomainSession({PRIMARY: FakeResponse(status_code=502), BACKUP: LOGIN_OK})
	_patch_session(monkeypatch, sess)

	# 登录成功后再读 /api/user/self：按域名分别返回
	self_calls = []

	class Sess(DomainSession):
		def get(self, url, **kw):
			self_calls.append(url)
			return SELF_OK

	sess = Sess({PRIMARY: FakeResponse(status_code=502), BACKUP: LOGIN_OK})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.query_balance_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is True
	assert r['quota'] == 2025.0
	# 第一次请求打主域拿到 502 是正常的（要先试才知道它不行）；后续登录与读余额都必须打备用域
	assert sess.calls[0].startswith(PRIMARY)
	assert len([u for u in sess.calls if u.startswith(PRIMARY)]) == 1, f'主域只该试一次，不该每步都重试: {sess.calls}'
	assert all(url.startswith(BACKUP) for url in sess.calls[1:]), f'登录与读余额都必须打备用域，实际: {sess.calls}'
	assert ar._preferred_domain == BACKUP, '成功的域名要记住，后续请求直接走它，不再每次先白试主域'


def test_主域连接异常时切备用域(monkeypatch):
	sess = DomainSession({PRIMARY: ConnectionError('curl: (28) Connection timed out'), BACKUP: LOGIN_OK})
	# 主域抛异常，备用域正常：读余额也走备用域
	class Sess(DomainSession):
		def get(self, url, **kw):
			self.calls.append(url)
			return SELF_OK

	sess = Sess({PRIMARY: ConnectionError('curl: (28) Connection timed out'), BACKUP: LOGIN_OK})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.sign_in_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is True and r['message'] == '签到成功'
	assert ar._preferred_domain == BACKUP


def test_TLS握手失败后的域名转移与重试使用全新Session(monkeypatch):
	routes = {
		PRIMARY: [ConnectionError('curl: (35) TLS connect error: invalid library'), LOGIN_OK],
		BACKUP: [ConnectionError('curl: (35) TLS connect error: invalid library')],
	}
	keys = []

	class SequencedSession:
		def __init__(self):
			self.cookies = {}

		def post(self, url, **kwargs):
			domain = PRIMARY if url.startswith(PRIMARY) else BACKUP
			response = routes[domain].pop(0)
			if isinstance(response, Exception):
				raise response
			return response

	def session(key, proxies=None):
		keys.append(key)
		return SequencedSession()

	monkeypatch.setattr(bs, '_get_cffi_session', session)
	original_sleep = asyncio.sleep
	monkeypatch.setattr(asyncio, 'sleep', lambda *_: original_sleep(0))
	account = bs.LoginAccountItem(name='a', username='u', password='p')
	response, _, domain, error = asyncio.run(ar.agentrouter_login(account))
	assert response is LOGIN_OK and domain == PRIMARY and not error
	assert len(keys) == 3 and len(set(keys)) == 3
	assert 'agentrouter-login-agentrouter.org-attempt-0' in keys[0]
	assert 'agentrouter-login-ps.air-outer.com-attempt-0' in keys[1]
	assert 'agentrouter-login-agentrouter.org-attempt-1' in keys[2]


def test_主域被WAF拦时切备用域(monkeypatch):
	class Sess(DomainSession):
		def get(self, url, **kw):
			self.calls.append(url)
			return SELF_OK

	sess = Sess({PRIMARY: WAF_SLIDE, BACKUP: LOGIN_OK})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.query_balance_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is True, '主域被滑块拦时备用域应该能救回来'
	# 主域被拦的那次请求必然打主域；之后的登录与读余额都走备用域
	assert all(url.startswith(BACKUP) for url in sess.calls[1:]), f'实际调用: {sess.calls}'


def test_主域429不触发故障转移(monkeypatch):
	# 各域名共用一套后端与限流：主域 429 说明账号级/站点级限流，换域名重打只会加重
	sess = DomainSession({PRIMARY: FakeResponse(status_code=429, body=''), BACKUP: LOGIN_OK})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.query_balance_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is False and '限流' in r['error']
	assert all(url.startswith(PRIMARY) for url in sess.calls), '429 是业务应答，不是域名故障'
	assert ar._preferred_domain == PRIMARY


def test_密码错误不触发故障转移(monkeypatch):
	sess = DomainSession({
		PRIMARY: FakeResponse(payload={'success': False, 'message': '用户名或密码错误'}),
		BACKUP: LOGIN_OK,
	})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.query_balance_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is False and '密码' in r['error']
	assert len(sess.calls) == 1, '业务失败不该被备用域掩盖成另一次登录'


def test_所有域名都不可用时报出每个域名的原因(monkeypatch):
	sess = DomainSession({
		PRIMARY: ConnectionError('curl: (28) Connection timed out'),
		BACKUP: FakeResponse(status_code=503),
	})
	_patch_session(monkeypatch, sess)
	r = asyncio.run(bs.query_balance_login(bs.LoginAccountItem(name='a', username='u', password='p')))
	assert r['success'] is False
	assert 'agentrouter.org' in r['error'] and 'ps.air-outer.com' in r['error'], '排障时要能看出两个域名分别怎么了'


def test_成功后记住域名并优先使用(monkeypatch):
	# 前一次已经确认备用域可用，下一次请求应直接打备用域（不先朝主域白打）
	monkeypatch.setattr(ar, '_preferred_domain', BACKUP)
	assert bs.agentrouter_domains()[0] == BACKUP
	assert bs.agentrouter_preferred_domain() == BACKUP


def test_session缓存记下登录域名(monkeypatch):
	sess = DomainSession({PRIMARY: FakeResponse(status_code=502), BACKUP: LOGIN_OK}, cookies={'session': 'S'})
	_patch_session(monkeypatch, sess)
	# _agentrouter_session 里有 1.5s 的登录间隔，测试里去掉
	monkeypatch.setattr(bs, '_agentrouter_login_lock', asyncio.Lock())
	orig_sleep = asyncio.sleep
	monkeypatch.setattr(asyncio, 'sleep', lambda *_: orig_sleep(0))
	acc = bs.LoginAccountItem(name='a', username='u', password='p')
	asyncio.run(bs._agentrouter_session(acc))
	cached = bs._agentrouter_key_sessions['a']
	assert cached['domain'] == BACKUP
	assert bs.agentrouter_session_domain('a') == BACKUP, '读余额要拿这个域名，否则主域 cookie 打备用域会 401'


def test_旧session缓存没有domain时按主域补(monkeypatch, tmp_path):
	f = tmp_path / 'agentrouter_sessions.json'
	f.write_text(json.dumps({'a': {'cookies': {'session': 'S'}, 'user_id': '1', 'expires': 9e18}}), encoding='utf-8')
	monkeypatch.setattr(bs, 'AGENTROUTER_SESSION_FILE', f)
	bs._agentrouter_key_sessions.clear()
	bs.load_agentrouter_sessions()
	assert bs._agentrouter_key_sessions['a']['domain'] == PRIMARY


def test_域名配置可经环境变量覆盖():
	# 配置解析在 server/config.py，这里只验证默认值包含两个域名且第一个是主域
	assert bs.AGENTROUTER_DOMAINS[0] == PRIMARY
	assert BACKUP in bs.AGENTROUTER_DOMAINS
