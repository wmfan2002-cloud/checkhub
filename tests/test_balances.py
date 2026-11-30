"""最新余额快照（server/balances.py）的离线单测。

存在的理由：账号页打开时直接铺这份数据，它写错了页面上不会报错，只会显示错的数字。
三条容易写错的规则在这里钉住：
  1. 失败结果不能覆盖上次的成功读数（WAF/限流很常见，冲掉的话页面就空了）；
  2. 一个账号永远只有一条，反复查询不能让文件长胖；
  3. 超过 30 天的残留条目要清掉，已删账号的 key 能通过 /api/balances/forget 摘掉。
"""

import asyncio
import json
from datetime import datetime, timedelta

import pytest

import balance_server as bs
from server import balances as bal


@pytest.fixture
def latest_file(tmp_path, monkeypatch):
	"""最新余额文件与内存缓存都指向 tmp_path，避免碰真实数据"""
	path = tmp_path / 'latest_balances.json'
	monkeypatch.setattr(bs, 'LATEST_BALANCES_FILE', path)
	monkeypatch.setattr(bal, '_balances_cache', None)
	monkeypatch.setattr(bal, '_balances_cache_path', None)
	return path


def ok(name, quota, used, username=''):
	return {'name': name, 'success': True, 'quota': quota, 'used': used, 'username': username}


def test_写入后能读回来(latest_file):
	bal.record_balance_results('agentrouter', [ok('a', 12.5, 3.25, 'u')], now_ms=1_700_000_000_000)
	got = bal.load_latest_balances()['agentrouter:a']
	assert got['quota'] == 12.5 and got['used'] == 3.25
	assert got['username'] == 'u'
	assert got['saved_at'] == 1_700_000_000_000
	assert got['success'] is True
	assert json.loads(latest_file.read_text(encoding='utf-8'))['balances']['agentrouter:a']['quota'] == 12.5


def test_失败结果不覆盖上次的成功读数(latest_file):
	bal.record_balance_results('agentrouter', [ok('a', 12.5, 3.25)], now_ms=1_700_000_000_000)
	written = bal.record_balance_results(
		'agentrouter', [{'name': 'a', 'success': False, 'error': '被阿里云 WAF 拦截'}], now_ms=1_700_000_900_000
	)
	assert written == 0
	got = bal.load_latest_balances()['agentrouter:a']
	assert got['quota'] == 12.5, '一次失败把上次已知的余额冲掉，页面就直接空了'
	assert got['saved_at'] == 1_700_000_000_000, '查询时间也不能被失败请求刷新'


def test_同一账号反复查询只留一条(latest_file):
	for i in range(5):
		bal.record_balance_results('agentrouter', [ok('a', i, 0)], now_ms=1_700_000_000_000 + i)
	data = json.loads(latest_file.read_text(encoding='utf-8'))
	assert list(data['balances']) == ['agentrouter:a'], '只存最新一条，不能变成历史记录'
	assert data['balances']['agentrouter:a']['quota'] == 4


def test_同名账号在不同站点各记各的(latest_file):
	bal.record_balance_results('gorouter', [ok('5', 106.33, 0)], now_ms=1_700_000_000_000)
	bal.record_balance_results('agentrouter', [ok('5', 2025.0, 0)], now_ms=1_700_000_000_000)
	got = bal.load_latest_balances()
	assert got['gorouter:5']['quota'] == 106.33
	assert got['agentrouter:5']['quota'] == 2025.0


def test_签到单条记录保留上次的用户名(latest_file):
	bal.record_balance_results('agentrouter', [ok('a', 1, 0, 'linuxdo_1')], now_ms=1_700_000_000_000)
	bal.record_balance_result('agentrouter', 'a', 1.5, 2.5, now_ms=1_700_000_100_000)
	got = bal.load_latest_balances()['agentrouter:a']
	assert got['username'] == 'linuxdo_1', '签到只拿得到 used/quota，别把 username 冲成空'
	assert got['used'] == 1.5 and got['quota'] == 2.5 and got['saved_at'] == 1_700_000_100_000


def test_超过30天的条目在写入时清掉(latest_file):
	old = int((datetime.now() - timedelta(days=40)).timestamp() * 1000)
	bal.record_balance_results('agentrouter', [ok('old', 1, 0)], now_ms=old)
	bal.record_balance_results('agentrouter', [ok('new', 2, 0)])
	got = bal.load_latest_balances()
	assert 'agentrouter:old' not in got
	assert got['agentrouter:new']['quota'] == 2


def test_文件损坏时按空处理而不是让账号页崩(latest_file):
	latest_file.write_text('{not json', encoding='utf-8')
	assert bal.load_latest_balances() == {}


def test_写盘失败不影响调用方(latest_file, monkeypatch):
	def boom(*a, **kw):
		raise OSError('磁盘满')

	monkeypatch.setattr(bs, '_atomic_write_json', boom)
	assert bal.record_balance_results('agentrouter', [ok('a', 1, 0)]) == 0, '展示缓存写失败不该往上抛'
	assert bal.record_balance_result('agentrouter', 'b', 1, 0) is None


def test_查询端点返回全部条目与最新时间(latest_file):
	bal.record_balance_results('agentrouter', [ok('a', 1, 0)], now_ms=1_700_000_000_000)
	bal.record_balance_results('gorouter', [ok('b', 2, 0)], now_ms=1_700_000_500_000)
	out = asyncio.run(bs.get_latest_balances())
	assert out['success'] is True
	assert out['saved_at'] == 1_700_000_500_000
	assert set(out['balances']) == {'agentrouter:a', 'gorouter:b'}


def test_没有条目时最新时间为null(latest_file):
	out = asyncio.run(bs.get_latest_balances())
	assert out == {'success': True, 'saved_at': None, 'balances': {}}


def test_forget删除指定条目且幂等(latest_file):
	bal.record_balance_results('agentrouter', [ok('a', 1, 0), ok('b', 2, 0)])
	out = asyncio.run(bs.forget_latest_balances({'keys': ['agentrouter:a', '不存在的key']}))
	assert out == {'success': True, 'removed': 1}
	assert set(bal.load_latest_balances()) == {'agentrouter:b'}
	# 再删一次不能报错（账号可能已经在另一个标签页删掉了）
	assert asyncio.run(bs.forget_latest_balances({'keys': ['agentrouter:a']})) == {'success': True, 'removed': 0}


def test_forget参数不是数组时明确报错(latest_file):
	out = asyncio.run(bs.forget_latest_balances({'keys': 'agentrouter:a'}))
	assert out['success'] is False and 'keys' in out['error']


def test_记用量时同步更新最新余额(latest_file):
	"""所有写今日快照的地方都会顺手更新展示快照 —— 漏接一个端点，账号页就会显示旧余额。"""
	bs.record_usage_results('anyrouter', [ok('a', 24.36, 3100.64)])
	assert bal.load_latest_balances()['anyrouter:a']['quota'] == 24.36
	bs.record_account_usage('agentrouter', 'b', 10.0, 2025.0)
	assert bal.load_latest_balances()['agentrouter:b']['quota'] == 2025.0


def test_记用量失败时不污染最新余额(latest_file):
	bs.record_usage_results('anyrouter', [{'name': 'a', 'success': False, 'error': 'x'}])
	assert bal.load_latest_balances() == {}
