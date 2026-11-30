"""抽奖扣费选择、次数限制、幂等状态与并发启动回归。"""

import asyncio
import json
from datetime import datetime

import pytest

import balance_server as bs
from server import lottery, sub2api


class Response:
	def __init__(self, data=None, status=200, code=0, message='ok'):
		self.status_code = status
		self.payload = {'code': code, 'message': message, 'data': data}

	def json(self):
		return self.payload


@pytest.fixture
def env(tmp_path, monkeypatch):
	monkeypatch.setattr(bs, 'NEWAPI_SITES_FILE', tmp_path / 'sites.json')
	monkeypatch.setattr(bs.NewapiSite, 'accounts_path', lambda self: tmp_path / f'{self.id}_accounts.json')
	monkeypatch.setattr(bs.NewapiSite, 'lottery_state_path', lambda self: tmp_path / f'{self.id}_lottery.json')
	monkeypatch.setattr(bs, 'USAGE_FILE', tmp_path / 'usage.json')
	lottery._states.clear()
	site = bs.NewapiSite(id='demo', label='Demo', domain='https://demo.example', type='sub2api', auto_lottery=True, lottery_supported=True, lottery_max_draws=3)
	bs.save_newapi_sites([site])
	bs.save_newapi_accounts(site, [bs.NewapiAccountItem(name='a', access_token='fake')])

	async def balance(*args):
		return {'success': True, 'name': 'a', 'used': 1, 'quota': 10}

	async def no_sleep(seconds):
		return None

	monkeypatch.setattr(bs, 'query_balance_newapi', balance)
	monkeypatch.setattr(lottery.asyncio, 'sleep', no_sleep)
	yield site
	lottery._states.clear()


def test_sites_without_lottery_feature_are_rejected_by_lottery_routes(env):
	from fastapi import HTTPException

	unsupported = bs.NewapiSite(id='no-lottery', label='No lottery', domain='https://no-lottery.example', type='sub2api', lottery_supported=False)
	bs.save_newapi_sites([env, unsupported])
	with pytest.raises(HTTPException, match='未接入抽奖'):
		lottery._site(unsupported.id)


def status(**changes):
	return {'enabled': True, 'window_open': True, 'can_draw': True, 'today_draws': 0, 'today_remaining': 10, 'bonus_draws': 0, 'free_balance': 1000, 'costs': {'free': {'enabled': True, 'amount': '88'}}, **changes}


def draw(cost_type='free', draw_id=1, actual=1):
	return {'draw': {'id': draw_id, 'cost_type': cost_type, 'cost_paid': 0, 'cost_free': 88 if cost_type == 'free' else 0, 'cost_activity': 0, 'prize_type': 'paid', 'prize_amount': 2, 'prize_amount_actual': actual, 'status': 'win'}}


def test_bonus_has_priority_even_when_free_balance_is_insufficient(env):
	assert lottery.choose_cost(status(bonus_draws=1, free_balance=0), env)[0] == 'bonus'
	assert lottery.choose_cost(status(), env)[0] == 'free'


@pytest.mark.parametrize('changes', [{'today_remaining': 0}, {'today_draws': 3}, {'can_draw': False}, {'window_open': False}, {'enabled': False}, {'free_balance': 87}, {'costs': {'paid': {'enabled': True, 'amount': '1'}}}])
def test_unavailable_or_insufficient_accounts_do_not_draw(env, changes):
	assert lottery.choose_cost(status(**changes), env)[0] is None


def test_free_reserve_is_honored(env):
	env.lottery_free_reserve = 20
	assert lottery.choose_cost(status(free_balance=100), env)[0] is None
	assert lottery.choose_cost(status(free_balance=108), env)[0] == 'free'


@pytest.mark.parametrize('amount', ['NaN', 'Infinity', '-1', 'not-a-number'])
def test_invalid_fee_cannot_be_used(env, amount):
	with pytest.raises(ValueError):
		lottery.choose_cost(status(costs={'free': {'enabled': True, 'amount': amount}}), env)


def test_runner_uses_bonus_then_free_and_stops_at_daily_limit(env, monkeypatch):
	posts = []

	async def get_status(site, account):
		return status(today_draws=len(posts), today_remaining=10 - len(posts), bonus_draws=1 if not posts else 0)

	async def request(site, account, method, path, json_body=None, **kw):
		assert method == 'POST' and path == '/api/v1/lottery'
		posts.append(json_body)
		assert lottery.load_state(site)['accounts']['a']['pending']['idempotency_key'] == json_body['idempotency_key']
		return Response(draw(json_body['cost_type'], len(posts)))

	monkeypatch.setattr(lottery, 'upstream_status', get_status)
	monkeypatch.setattr(sub2api, 'request_sub2api', request)
	asyncio.run(lottery.run_lottery(env))
	assert [p['cost_type'] for p in posts] == ['bonus', 'free', 'free']
	assert all(p['boost'] is False for p in posts)
	entry = lottery.load_state(env)['accounts']['a']
	assert (entry['draws'], entry['bonus_used'], entry['free_spent'], entry['paid_won']) == (3, 1, 176, 3)
	assert not lottery.load_state(env)['running']


def test_actual_zero_reward_is_not_replaced_by_nominal_reward(env):
	entry = lottery._account_state(None, lottery._period(12))
	lottery._accept_draw(entry, draw(actual=0))
	assert entry['paid_won'] == 0


def test_timeout_preserves_key_and_retry_does_not_charge_twice(env, monkeypatch):
	env.lottery_max_draws = 1
	bs.save_newapi_sites([env])
	posts, stored, charges = [], {}, []

	async def get_status(site, account):
		return status(today_draws=len(charges), today_remaining=10 - len(charges))

	async def request(site, account, method, path, json_body=None, **kw):
		key = json_body['idempotency_key']
		posts.append(key)
		if key not in stored:
			charges.append(key)
			stored[key] = draw(draw_id=len(charges))
			raise TimeoutError('ambiguous timeout')
		return Response(stored[key])

	monkeypatch.setattr(lottery, 'upstream_status', get_status)
	monkeypatch.setattr(sub2api, 'request_sub2api', request)
	asyncio.run(lottery.run_lottery(env))
	assert lottery.load_state(env)['accounts']['a']['status'] == 'uncertain'
	lottery._states.clear()  # 模拟重启，待确认标识必须从磁盘恢复。
	asyncio.run(lottery.run_lottery(env))
	assert len(charges) == 1 and posts[0] == posts[1]
	assert lottery.load_state(env)['accounts']['a']['draws'] == 1


def test_result_ids_prevent_double_counting(env):
	entry = lottery._account_state(None, lottery._period(12))
	lottery._accept_draw(entry, draw())
	lottery._accept_draw(entry, draw())
	assert entry['draws'] == 1 and entry['free_spent'] == 88


def test_definitive_rejection_does_not_leave_uncertain_request(env, monkeypatch):
	async def get_status(*args):
		return status()

	async def request(*args, **kwargs):
		return Response(status=400, code='LIMIT', message='limit reached')

	monkeypatch.setattr(lottery, 'upstream_status', get_status)
	monkeypatch.setattr(sub2api, 'request_sub2api', request)
	asyncio.run(lottery.run_lottery(env))
	entry = lottery.load_state(env)['accounts']['a']
	assert entry['status'] == 'failed' and entry['pending'] is None


def test_manual_stop_prevents_next_draw(env, monkeypatch):
	posts = []

	async def get_status(*args):
		return status()

	async def request(site, account, method, path, json_body=None, **kw):
		posts.append(json_body)
		lottery.load_state(site)['stop_requested'] = True
		return Response(draw())

	monkeypatch.setattr(lottery, 'upstream_status', get_status)
	monkeypatch.setattr(sub2api, 'request_sub2api', request)
	asyncio.run(lottery.run_lottery(env))
	assert len(posts) == 1 and lottery.load_state(env)['accounts']['a']['status'] == 'stopped'


def test_start_reserves_running_state_before_scheduling(env, monkeypatch):
	def spawn(coro):
		coro.close()

	monkeypatch.setattr(bs, '_spawn', spawn)
	assert lottery.start_lottery(env)
	assert not lottery.start_lottery(env)


def test_state_write_failure_prevents_start(env, monkeypatch):
	def fail(*args, **kw):
		raise OSError('disk unavailable')

	monkeypatch.setattr(lottery, 'save_state', fail)
	with pytest.raises(OSError):
		lottery.start_lottery(env)
	assert not lottery.load_state(env)['running']


def test_corrupt_state_is_not_silently_discarded(env):
	env.lottery_state_path().write_text('{broken')
	with pytest.raises(json.JSONDecodeError):
		lottery.load_state(env)


def test_schedules_follow_noon_reset_period(env):
	assert lottery._period(12, datetime(2026, 11, 24, 0, 10)) == '2026-11-23'
	assert lottery._period(12, datetime(2026, 11, 24, 12, 10)) == '2026-11-24'
	assert lottery._next_run(env, datetime(2026, 11, 24, 12, 30)).startswith('2026-11-25T12:00:10')
