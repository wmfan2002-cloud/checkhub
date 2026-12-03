"""Sub2API 抽奖：赠券优先，再使用免费额度；持久化请求标识与运行结果。"""

import asyncio
import json
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from server import sub2api

lottery_router = APIRouter()
_states: dict[Path, dict] = {}
SCHEDULER_INTERVAL = 60


class LotterySettingsRequest(BaseModel):
	model_config = ConfigDict(extra='forbid')
	enabled: bool | None = None
	max_daily_draws: int | None = Field(default=None, ge=1, le=100)
	free_reserve: float | None = Field(default=None, ge=0, allow_inf_nan=False)
	schedule_hour: int | None = Field(default=None, ge=0, le=23)


class PendingClearRequest(BaseModel):
	names: list[str]


def _site(site_id: str):
	import balance_server as bs

	site = bs.get_newapi_site(site_id)
	if site is None:
		raise HTTPException(404, '站点不存在')
	if site.type != 'sub2api' or not site.lottery_supported:
		raise HTTPException(400, '该站未接入抽奖功能')
	return site


def _settings(site) -> dict:
	blindbox = sub2api.is_mengma(site)
	return {
		'enabled': site.auto_lottery,
		'mode': 'blindbox' if blindbox else 'credit_lottery',
		'strategy': 'checkin_chances' if blindbox else 'bonus_then_free',
		'boost': False,
		'max_daily_draws': site.lottery_max_draws, 'free_reserve': site.lottery_free_reserve,
		'schedule_hour': site.lottery_hour,
	}


def _period(hour: int, now: datetime | None = None) -> str:
	return ((now or datetime.now()) - timedelta(hours=hour)).strftime('%Y-%m-%d')


def _next_run(site, now: datetime | None = None) -> str | None:
	if sub2api.is_mengma(site):
		return None  # Scan for earned chances; there is no fixed draw time.
	now = now or datetime.now().astimezone()
	at = now.replace(hour=site.lottery_hour, minute=0, second=10, microsecond=0)
	if at <= now:
		at += timedelta(days=1)
	return at.isoformat(timespec='seconds')


def load_state(site) -> dict:
	path = site.lottery_state_path()
	if path in _states:
		return _states[path]
	if path.exists():
		data = json.loads(path.read_text(encoding='utf-8'))
		if not isinstance(data, dict):
			raise ValueError('抽奖状态文件格式异常，拒绝丢弃尚未确认的请求')
	else:
		data = {}
	data['interrupted'] = bool(data.get('running'))
	data['running'] = False
	data['stop_requested'] = False
	data.setdefault('accounts', {})
	data.setdefault('logs', [])
	_states[path] = data
	return data


def save_state(site, state: dict) -> None:
	import balance_server as bs

	bs._atomic_write_json(site.lottery_state_path(), state, indent=2)


def _log(site, state: dict, message: str):
	state['logs'].append({'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'), 'message': message})
	state['logs'] = state['logs'][-100:]
	print(f'[{site.id.upper()} LOTTERY] {message}')
	save_state(site, state)


def _decimal(value) -> Decimal:
	try:
		number = Decimal(str(value))
	except InvalidOperation:
		raise ValueError('抽奖接口返回了无效金额') from None
	if not number.is_finite() or number < 0:
		raise ValueError('抽奖接口返回了无效金额')
	return number


def choose_cost(status: dict, site) -> tuple[str | None, str]:
	"""每一抽都重新检查次数、赠券、费用和余额，避免配置变动后继续扣费。"""
	if not status.get('enabled') or not status.get('window_open'):
		return None, '抽奖活动未开启或不在开放时间'
	if not status.get('can_draw'):
		return None, status.get('unavailable_reason') or '当前无法抽奖'
	used = int(status.get('today_draws') or 0)
	if int(status.get('today_remaining') or 0) <= 0 or used >= site.lottery_max_draws:
		return None, '已达到当日抽奖次数上限'
	if int(status.get('bonus_draws') or 0) > 0:
		return 'bonus', ''
	cost = (status.get('costs') or {}).get('free') or {}
	if not cost.get('enabled') or 'amount' not in cost:
		return None, '站点未开放免费额度抽奖'
	amount = _decimal(cost['amount'])
	if _decimal(status.get('free_balance') or 0) < amount + _decimal(site.lottery_free_reserve):
		return None, '免费额度不足或已达到保留额度'
	return 'free', ''


async def upstream_status(site, account) -> dict:
	if sub2api.is_mengma(site):
		return sub2api.response_data(await sub2api.request_sub2api(
			site, account, 'GET', '/api/v1/checkin/status',
		))
	return sub2api.response_data(await sub2api.request_sub2api(site, account, 'GET', '/api/v1/lottery/status'))


async def upstream_history(site, account, page: int = 1, page_size: int = 20) -> dict:
	if sub2api.is_mengma(site):
		data = await upstream_status(site, account)
		return {'draws': data.get('draws') or [], 'state': data.get('state') or {}}
	resp = await sub2api.request_sub2api(
		site, account, 'GET', f'/api/v1/lottery/draws?page={page}&page_size={page_size}',
	)
	return sub2api.response_data(resp)


def _account_state(previous: dict | None, period: str) -> dict:
	if previous and (previous.get('period') == period or previous.get('pending')):
		return {**previous, 'status': 'pending', 'message': '等待抽奖'}
	return {
		'period': period, 'status': 'pending', 'message': '等待抽奖', 'draws': 0,
		'bonus_used': 0, 'free_spent': 0.0, 'paid_won': 0.0, 'free_won': 0.0,
		'chance_used': 0, 'results': [], 'received_ids': [], 'pending': None,
	}


def _accept_draw(entry: dict, data: dict) -> dict:
	draw = data.get('draw')
	if not isinstance(draw, dict) or draw.get('id') is None:
		raise ValueError('抽奖响应缺少结果，保留请求标识等待重试')
	if draw.get('cost_type') not in ('bonus', 'free') or _decimal(draw.get('cost_paid', 0)) != 0:
		raise ValueError('站点返回的消耗方式异常，停止后续抽奖')
	if _decimal(draw.get('cost_activity', 0)) != 0 or _decimal(draw.get('boost_activity_cost', 0)) != 0:
		raise ValueError('站点返回了额外活跃度消耗，停止后续抽奖')
	if draw['id'] not in entry['received_ids']:
		actual = draw.get('prize_amount_actual')
		amount = float(_decimal(draw.get('prize_amount', 0) if actual is None else actual))
		entry['draws'] += 1
		entry['bonus_used'] += int(draw['cost_type'] == 'bonus')
		entry['free_spent'] = round(entry['free_spent'] + float(_decimal(draw.get('cost_free', 0))), 6)
		if draw.get('prize_type') == 'paid':
			entry['paid_won'] = round(entry['paid_won'] + amount, 6)
		elif draw.get('prize_type') == 'free':
			entry['free_won'] = round(entry['free_won'] + amount, 6)
		entry['received_ids'].append(draw['id'])
		entry['received_ids'] = entry['received_ids'][-200:]
		entry['results'].append({
			'id': draw['id'], 'cost_type': draw['cost_type'], 'cost_free': draw.get('cost_free', 0),
			'prize_type': draw.get('prize_type'), 'amount': amount, 'status': draw.get('status'),
		})
		entry['results'] = entry['results'][-100:]
	entry['pending'] = None
	return draw


def _accept_mengma_draw(entry: dict, data: dict) -> dict:
	"""Record a MengMa blind-box result; the endpoint spends one earned chance, never balance."""
	draw = data.get('draw')
	if not isinstance(draw, dict) or not isinstance(draw.get('prize_type'), str):
		raise ValueError('盲盒响应缺少 draw.prize_type，保留请求等待核对')
	prize_type = draw['prize_type']
	if prize_type == 'balance':
		amount = float(_decimal(draw.get('amount')))
	else:
		amount = 0.0
	draw_id = draw.get('id')
	dedupe_id = str(draw_id) if draw_id is not None else uuid4().hex
	if dedupe_id not in entry['received_ids']:
		entry['draws'] += 1
		entry['chance_used'] = entry.get('chance_used', 0) + 1
		if prize_type == 'balance':
			entry['paid_won'] = round(entry['paid_won'] + amount, 6)
		entry['received_ids'].append(dedupe_id)
		entry['received_ids'] = entry['received_ids'][-200:]
		entry['results'].append({
			'id': dedupe_id, 'cost_type': 'chance', 'prize_type': prize_type,
			'prize_name': str(draw.get('prize_name') or '')[:120], 'amount': amount,
			'status': draw.get('status'),
		})
		entry['results'] = entry['results'][-100:]
	entry['pending'] = None
	return draw


def _mengma_chances(status: dict) -> int:
	state = status.get('state') or {}
	try:
		return max(0, int(state.get('chances') or 0))
	except (TypeError, ValueError):
		raise ValueError('签到状态中的 state.chances 不是有效次数') from None


async def _run_mengma_account(site, account, entry: dict, period: str, trigger: str, state: dict) -> None:
	"""Open only chances already granted by check-in. Ambiguous POSTs are never retried."""
	import balance_server as bs

	if entry.get('pending'):
		entry.update(status='uncertain', message='盲盒请求结果未确认；核对站点记录后再清理待确认请求')
		return
	max_draws = max(0, site.lottery_max_draws - int(entry.get('draws') or 0))
	if max_draws == 0:
		entry.update(status='done', message='已达到本周期的项目开盒上限')
		return

	for _ in range(max_draws):
		if state.get('stop_requested'):
			entry.update(status='stopped', message='已停止开盲盒')
			return
		current = bs.get_newapi_site(site.id)
		if current is None or current.domain != site.domain or (trigger == 'auto' and not current.auto_lottery):
			entry.update(status='stopped', message='站点配置已改变或自动盲盒已关闭')
			return
		status = await upstream_status(site, account)
		config = status.get('config') or {}
		if not config.get('enabled') or not config.get('lottery_enabled'):
			entry.update(status='skipped', message='站点未开启签到或盲盒活动')
			return
		chances = _mengma_chances(status)
		if chances < 1:
			entry.update(status='done' if entry.get('draws') else 'skipped', message='没有可用的签到赠送盲盒次数')
			return

		pending = {
			'period': period, 'kind': 'blindbox', 'chance_count_before': chances,
			'created_at': datetime.now().isoformat(timespec='seconds'),
		}
		entry['pending'] = pending
		entry['status'] = 'running'
		save_state(site, state)
		resp = await sub2api.request_sub2api(
			site, account, 'POST', '/api/v1/checkin/draw',
		)
		if 400 <= resp.status_code < 500:
			entry['pending'] = None
		if resp.status_code == 200:
			try:
				if resp.json().get('code') not in (0, '0'):
					entry['pending'] = None
			except Exception:
				pass
		data = sub2api.response_data(resp)
		draw = _accept_mengma_draw(entry, data)
		name = str(draw.get('prize_name') or '未中奖')
		if draw.get('prize_type') == 'balance':
			message = f'盲盒第 {entry["draws"]} 次：{name}，余额 +${float(draw.get("amount", 0)):g}'
		else:
			message = f'盲盒第 {entry["draws"]} 次：{name}，未获得余额'
		entry.update(status='running', message=message)
		_log(site, state, f'{account.name}: {message}')
		await asyncio.sleep(0.3)

	entry.update(status='done', message=f'已开启 {entry["draws"]} 次盲盒')


async def run_lottery(site, trigger: str = 'manual'):
	import balance_server as bs

	state = load_state(site)
	state.update({
		'running': True, 'interrupted': False,
		'trigger': trigger, 'started_at': datetime.now().isoformat(timespec='seconds'), 'finished_at': None,
	})
	if trigger == 'auto':
		state['last_auto_date'] = datetime.now().strftime('%Y-%m-%d')
		state['retry_at'] = None
	period = _period(site.lottery_hour)
	accounts = bs.load_newapi_accounts(site)
	state['accounts'] = {a.name: _account_state(state['accounts'].get(a.name), period) for a in accounts}
	try:
		start_message = (
			f'开始自动开盲盒（{trigger}），共 {len(accounts)} 个账号；只使用签到赠送的次数'
			if sub2api.is_mengma(site) else
			f'开始抽奖（{trigger}），共 {len(accounts)} 个账号，赠券优先，之后使用免费额度'
		)
		_log(site, state, start_message)
		for account in accounts:
			entry = state['accounts'][account.name]
			try:
				if sub2api.is_mengma(site):
					await _run_mengma_account(site, account, entry, period, trigger, state)
				else:
					for _ in range(site.lottery_max_draws + 1):
						if state['stop_requested']:
							entry.update(status='stopped', message='已停止抽奖')
							break
						current = bs.get_newapi_site(site.id)
						if current is None or current.domain != site.domain or (trigger == 'auto' and not current.auto_lottery):
							entry.update(status='stopped', message='站点配置已改变或自动抽奖已关闭')
							break
						pending = entry.get('pending')
						if pending and pending.get('period') != period:
							raise ValueError('上一抽奖周期有未确认请求，请先核对抽奖历史后清理待确认状态')
						if not pending:
							status = await upstream_status(site, account)
							entry['last_upstream'] = {k: status.get(k) for k in ['today_draws', 'today_remaining', 'bonus_draws', 'free_balance', 'balance', 'quota_reset_hour', 'unavailable_reason', 'costs']}
							cost_type, reason = choose_cost(status, current)
							if not cost_type:
								entry.update(status='done' if entry['draws'] else 'skipped', message=reason)
								break
							pending = {'period': period, 'cost_type': cost_type, 'idempotency_key': uuid4().hex, 'created_at': datetime.now().isoformat(timespec='seconds')}
							entry['pending'] = pending
							entry['status'] = 'running'
							save_state(site, state)
						if state['stop_requested']:
							entry['pending'] = None
							entry.update(status='stopped', message='已停止抽奖')
							break
						resp = await sub2api.request_sub2api(site, account, 'POST', '/api/v1/lottery', json_body={
							'cost_type': pending['cost_type'], 'idempotency_key': pending['idempotency_key'], 'boost': False,
						})
						# 明确的请求拒绝没有扣费；超时、5xx 或无法解析的应答保留待确认请求。
						if 400 <= resp.status_code < 500:
							entry['pending'] = None
						elif resp.status_code == 200:
							try:
								if resp.json().get('code') not in (0, '0'):
									entry['pending'] = None
							except Exception:
								pass
						draw = _accept_draw(entry, sub2api.response_data(resp))
						_log(site, state, f'{account.name}: 第 {entry["draws"]} 抽，使用 {"赠券" if draw["cost_type"] == "bonus" else "免费额度"}，奖励 {draw.get("prize_type", "none")} {draw.get("prize_amount_actual", draw.get("prize_amount", 0))}')
						await asyncio.sleep(0.3)
					else:
						entry.update(status='done', message='已完成本轮抽奖')
				if entry['draws']:
					balance = await bs.query_balance_newapi(site, account)
					if balance.get('success'):
						bs.record_account_usage(site.id, account.name, balance['used'], balance['quota'])
			except Exception as e:
				entry.update(status='uncertain' if entry.get('pending') else 'failed', message=str(e)[:180])
				_log(site, state, f'{account.name}: {entry["message"]}')
				save_state(site, state)
	finally:
		state['running'] = False
		state['finished_at'] = datetime.now().isoformat(timespec='seconds')
		state['next_run_at'] = _next_run(site)
		if trigger == 'auto' and any(a['status'] in ('failed', 'uncertain') for a in state['accounts'].values()):
			state['retry_at'] = (datetime.now() + timedelta(minutes=15)).isoformat(timespec='seconds')
		if sub2api.is_mengma(site):
			_log(site, state, f'盲盒结束，累计开启 {sum(a["draws"] for a in state["accounts"].values())} 次，获得余额 {sum(a["paid_won"] for a in state["accounts"].values()):g}')
		else:
			_log(site, state, f'抽奖结束，累计抽 {sum(a["draws"] for a in state["accounts"].values())} 次，获得付费额度 {sum(a["paid_won"] for a in state["accounts"].values()):g}')


def start_lottery(site, trigger: str = 'manual') -> bool:
	import balance_server as bs

	state = load_state(site)
	if state['running']:
		return False
	state['running'] = True
	state['stop_requested'] = False
	try:
		save_state(site, state)
	except Exception:
		state['running'] = False
		raise
	bs._spawn(run_lottery(site, trigger))
	return True


async def _mengma_has_earned_chances(site, account, entry: dict) -> bool:
	"""Poll MengMa's free chance balance so custom account check-in times are supported."""
	if entry.get('pending') or int(entry.get('draws') or 0) >= site.lottery_max_draws:
		return False
	try:
		status = await upstream_status(site, account)
		config = status.get('config') or {}
		return bool(config.get('enabled') and config.get('lottery_enabled') and _mengma_chances(status) > 0)
	except Exception as e:
		print(f'[{site.id.upper()} LOTTERY] 盲盒次数检查失败: {type(e).__name__}: {str(e)[:160]}')
		return False


async def lottery_scheduler():
	import balance_server as bs

	await asyncio.sleep(5)
	while True:
		try:
			now = datetime.now()
			for site in bs.load_newapi_sites():
				if site.type != 'sub2api' or not site.lottery_supported or not site.auto_lottery:
					continue
				try:
					state = load_state(site)
					if sub2api.is_mengma(site):
						if state['running']:
							continue
						accounts = bs.load_newapi_accounts(site)
						period = _period(site.lottery_hour)
						state['accounts'] = {
							a.name: _account_state(state['accounts'].get(a.name), period) for a in accounts
						}
						checks = await asyncio.gather(*(
							_mengma_has_earned_chances(site, account, state['accounts'][account.name])
							for account in accounts
						))
						if any(checks):
							start_lottery(site, 'auto')
						continue
					scheduled = now.replace(hour=site.lottery_hour, minute=0, second=10, microsecond=0)
					retry = state.get('retry_at')
					due = (now >= scheduled and state.get('last_auto_date') != now.strftime('%Y-%m-%d')) or state.get('interrupted') or (retry and now >= datetime.fromisoformat(retry))
					if due:
						start_lottery(site, 'auto')
				except Exception as e:
					print(f'[{site.id.upper()} LOTTERY] 调度失败: {type(e).__name__}: {e}')
		except Exception as e:
			print(f'[LOTTERY] 调度失败: {type(e).__name__}: {e}')
		await asyncio.sleep(SCHEDULER_INTERVAL)


@lottery_router.get('/api/site/{site_id}/lottery/settings')
async def get_lottery_settings(site_id: str):
	return {'success': True, 'settings': _settings(_site(site_id))}


@lottery_router.post('/api/site/{site_id}/lottery/settings')
async def save_lottery_settings(site_id: str, req: LotterySettingsRequest):
	import balance_server as bs

	site = _site(site_id)
	fields = {'enabled': 'auto_lottery', 'max_daily_draws': 'lottery_max_draws', 'free_reserve': 'lottery_free_reserve', 'schedule_hour': 'lottery_hour'}
	for key, value in req.model_dump(exclude_none=True).items():
		setattr(site, fields[key], value)
	sites = bs.load_newapi_sites()
	bs.save_newapi_sites([site if s.id == site.id else s for s in sites])
	return {'success': True, 'settings': _settings(site)}


@lottery_router.get('/api/site/{site_id}/lottery/status')
async def lottery_status(site_id: str, live: bool = False):
	import balance_server as bs

	site = _site(site_id)
	state = load_state(site)
	result = {'success': True, 'settings': _settings(site), 'state': state, 'next_run_at': _next_run(site)}
	if live:
		upstream = []
		for account in bs.load_newapi_accounts(site):
			try:
				data = await upstream_status(site, account)
				upstream.append({'name': account.name, 'success': True, 'status': data})
			except Exception as e:
				upstream.append({'name': account.name, 'success': False, 'error': str(e)[:180]})
		result['upstream_accounts'] = upstream
	return result


@lottery_router.post('/api/site/{site_id}/lottery/start')
async def lottery_start(site_id: str):
	site = _site(site_id)
	started = start_lottery(site)
	return {'success': started, 'message': '抽奖已启动' if started else '抽奖正在运行中', 'state': load_state(site)}


@lottery_router.post('/api/site/{site_id}/lottery/stop')
async def lottery_stop(site_id: str):
	site = _site(site_id)
	state = load_state(site)
	state['stop_requested'] = True
	save_state(site, state)
	return {'success': True, 'message': '将于当前请求结束后停止抽奖', 'state': state}


@lottery_router.get('/api/site/{site_id}/lottery/history')
async def lottery_history(site_id: str, page: int = 1, page_size: int = 20):
	import balance_server as bs

	site = _site(site_id)
	if page < 1 or not 1 <= page_size <= 100:
		return {'success': False, 'error': 'page >= 1，page_size 必须为 1~100'}
	results = []
	for account in bs.load_newapi_accounts(site):
		try:
			results.append({'name': account.name, 'success': True, 'history': await upstream_history(site, account, page, page_size)})
		except Exception as e:
			results.append({'name': account.name, 'success': False, 'error': str(e)[:180]})
	return {'success': True, 'accounts': results}


@lottery_router.post('/api/site/{site_id}/lottery/pending/clear')
async def clear_lottery_pending(site_id: str, req: PendingClearRequest):
	"""核对上游抽奖历史后清理指定账号的待确认请求；此操作不发起抽奖。"""
	site = _site(site_id)
	state = load_state(site)
	if state['running']:
		raise HTTPException(409, '请先停止正在运行的抽奖')
	cleared = []
	for name in req.names:
		entry = state['accounts'].get(name)
		if entry and entry.get('pending'):
			entry['pending'] = None
			entry.update(status='resolved', message='待确认请求已由管理员清理')
			cleared.append(name)
	state['retry_at'] = None
	save_state(site, state)
	return {'success': True, 'cleared': cleared}
