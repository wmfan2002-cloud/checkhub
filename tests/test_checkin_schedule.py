"""Per-account schedule times and automatic batch spacing."""

import asyncio
from datetime import datetime

from server.checkin_schedule import account_checkin_at, account_checkin_due, checkin_clock, staggered_gather


class Account:
	def __init__(self, checkin_time=''):
		self.checkin_time = checkin_time


def test_account_time_overrides_default_and_empty_uses_default():
	assert checkin_clock('08:25', 0).strftime('%H:%M') == '08:25'
	assert checkin_clock('', 12).strftime('%H:%M') == '12:00'
	assert checkin_clock('25:99', 3).strftime('%H:%M') == '03:00'


def test_noon_reset_accounts_with_morning_time_belong_to_next_cycle_day():
	account = Account('09:15')
	at = account_checkin_at(account, period_date='2026-12-02', default_hour=12, reset_hour=12)
	assert at.isoformat() == '2026-12-03T09:15:00+08:00'
	assert not account_checkin_due(
		account, datetime(2026, 12, 2, 22), period_date='2026-12-02', default_hour=12, reset_hour=12,
	)
	assert account_checkin_due(
		account, datetime(2026, 12, 3, 9, 15), period_date='2026-12-02', default_hour=12, reset_hour=12,
	)


def test_same_clock_minute_accounts_are_due_independently():
	now = datetime(2026, 12, 2, 18, 0)
	assert account_checkin_due(Account('17:30'), now, period_date='2026-12-02')
	assert not account_checkin_due(Account('20:00'), now, period_date='2026-12-02')


def test_reset_grace_delays_submission_until_the_configured_buffer_has_elapsed():
	account = Account('12:00')
	kwargs = {'period_date': '2026-12-02', 'default_hour': 12, 'reset_hour': 12, 'grace_seconds': 10}
	assert not account_checkin_due(account, datetime(2026, 12, 2, 12, 0, 9), **kwargs)
	assert account_checkin_due(account, datetime(2026, 12, 2, 12, 0, 10), **kwargs)


def test_automatic_batch_offsets_account_starts_and_splits_after_five():
	starts = []

	async def fake_sleep(seconds):
		starts.append(seconds)

	async def worker(item):
		starts.append(item)
		return item

	async def run():
		asyncio_sleep = asyncio.sleep
		asyncio.sleep = fake_sleep
		try:
			return await staggered_gather(list('abcdef'), worker, enabled=True, seed='test')
		finally:
			asyncio.sleep = asyncio_sleep

	assert asyncio.run(run()) == list('abcdef')
	assert starts[0] >= 0 and starts.count(5) >= 1 and starts.count(10) >= 1
	assert 20 in starts, 'the next batch should have a cooldown gap'
