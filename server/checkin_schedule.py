"""Per-account automatic check-in time and staggered batch helpers."""

import asyncio
import hashlib
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CHECKIN_TZ = ZoneInfo('Asia/Shanghai')
AUTO_CHECKIN_BATCH_SIZE = 5
AUTO_CHECKIN_START_GAP_SECONDS = 5
AUTO_CHECKIN_BATCH_GAP_SECONDS = 20

_TIME_RE = re.compile(r'^(\d{2}):(\d{2})$')


def checkin_clock(value: str | None, default_hour: int = 0) -> time:
	"""Parse HH:MM; an empty or legacy-invalid value inherits the provider default."""
	match = _TIME_RE.fullmatch(str(value or ''))
	if match:
		hour, minute = map(int, match.groups())
		if 0 <= hour <= 23 and 0 <= minute <= 59:
			return time(hour, minute)
	return time(min(max(int(default_hour), 0), 23), 0)


def account_checkin_at(
	account,
	*,
	period_date: str,
	default_hour: int = 0,
	reset_hour: int = 0,
) -> datetime:
	"""Get this account's scheduled instant within a provider's current reset cycle.

	For a site that resets at noon, a configured 09:00 belongs to the day after that
	cycle starts; this avoids scheduling it before the site's daily check-in reset.
	"""
	clock = checkin_clock(getattr(account, 'checkin_time', ''), default_hour)
	cycle_day = date.fromisoformat(period_date)
	day_offset = 1 if clock.hour < reset_hour else 0
	target_day = cycle_day + timedelta(days=day_offset)
	return datetime.combine(target_day, clock, tzinfo=CHECKIN_TZ)


def account_checkin_due(
	account,
	now: datetime,
	*,
	period_date: str,
	default_hour: int = 0,
	reset_hour: int = 0,
	grace_seconds: int = 0,
) -> bool:
	if now.tzinfo is None:
		now = now.replace(tzinfo=CHECKIN_TZ)
	else:
		now = now.astimezone(CHECKIN_TZ)
	grace = max(0, int(grace_seconds))
	return account_checkin_at(
		account, period_date=period_date, default_hour=default_hour, reset_hour=reset_hour,
	) + timedelta(seconds=grace) <= now


def source_start_delay(seed: str) -> int:
	"""Stable cross-provider offset so independent site jobs do not all start together."""
	digest = hashlib.sha256(seed.encode('utf-8')).digest()
	return int.from_bytes(digest[:2], 'big') % 25


async def staggered_gather(items, worker, *, enabled: bool, seed: str = ''):
	"""Run automatic work in small waves with offset starts to avoid synchronized bursts."""
	items = list(items)
	if not enabled or not items:
		return await asyncio.gather(*(worker(item) for item in items))
	base_delay = source_start_delay(seed) if len(items) > 1 else 0
	if base_delay:
		await asyncio.sleep(base_delay)

	results = []
	for offset in range(0, len(items), AUTO_CHECKIN_BATCH_SIZE):
		batch = items[offset:offset + AUTO_CHECKIN_BATCH_SIZE]

		async def _delayed(index, item):
			if index:
				await asyncio.sleep(index * AUTO_CHECKIN_START_GAP_SECONDS)
			return await worker(item)

		results.extend(await asyncio.gather(*(
			_delayed(index, item) for index, item in enumerate(batch)
		)))
		if offset + len(batch) < len(items):
			await asyncio.sleep(AUTO_CHECKIN_BATCH_GAP_SECONDS)
	return results
