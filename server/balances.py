"""最新余额快照域（latest_balances.json）：每个账号只留最后一次**成功**查询到的余额。

账号页的余额结果原来只活在浏览器里（组件 useState / localStorage，12 小时过期）：关掉
浏览器第二天再打开就显示空白，用户得把整轮查询重做一遍 —— Login 账号一轮要轮换出口、
跑 1~2 分钟，既慢又撞 WAF/登录限流。这里把结果落到服务端：打开页面直接铺出上次的数字，
换浏览器、换设备看到的也是同一份。

刻意**不存历史**：每次查询覆盖对应账号的条目，一个账号永远只有一条，文件大小只随账号数
增长。只记成功结果：一次失败（WAF/限流/网络）不该把上次已知的余额冲掉 —— 页面上继续显示
上次的数字，并带上查询时间，由用户自己判断要不要重查。

过渡期约定（同 server/usage.py）：本模块不做模块级 `import balance_server`，文件路径等
跨实体引用在函数体内晚绑定 `bs.<名字>` —— 测试对 bs 命名空间的 monkeypatch 原样生效。
所有写盘都在事件循环线程里同步读改写（中间没有 await），不会互相覆盖。
"""

import json
import time

from fastapi import APIRouter

balances_router = APIRouter()

# 条目超过这个时长不再保留：账号删了、许久没查过的残留条目会一直躺在文件里。
# 30 天前的余额对「打开页面看一眼」已经没有任何参考价值，和没有一样。
LATEST_BALANCE_MAX_AGE_MS = 30 * 24 * 3600 * 1000

# 读多写少（打开账号页读一次、每批查询写一次），按路径缓存解析结果，写穿后同步内存。
# 按路径做 key：测试把 LATEST_BALANCES_FILE 指到 tmp_path 时不会读到上一份缓存。
_balances_cache: dict | None = None
_balances_cache_path = None


def load_latest_balances() -> dict:
	"""读取 {`provider:账号名`: 条目}；文件不存在或损坏都返回空 dict。

	这是纯展示用的缓存，坏了不能影响账号页的主流程（账号列表、签到都照常）。
	"""
	import balance_server as bs

	global _balances_cache, _balances_cache_path
	path = bs.LATEST_BALANCES_FILE
	if _balances_cache is not None and _balances_cache_path == path:
		return _balances_cache
	try:
		data = json.loads(path.read_text(encoding='utf-8'))
	except FileNotFoundError:
		data = {}
	except Exception as e:
		print(f'[BALANCE] 读取 {path.name} 失败（按空处理）: {e}')
		data = {}
	balances = data.get('balances') if isinstance(data, dict) else None
	_balances_cache = balances if isinstance(balances, dict) else {}
	_balances_cache_path = path
	return _balances_cache


def _save_latest_balances(balances: dict):
	import balance_server as bs

	global _balances_cache, _balances_cache_path
	bs._atomic_write_json(bs.LATEST_BALANCES_FILE, {'balances': balances}, indent=2)
	_balances_cache = balances
	_balances_cache_path = bs.LATEST_BALANCES_FILE


def _upsert(balances: dict, provider: str, name: str, used, quota, username: str | None = None, now_ms: int | None = None) -> str:
	"""写入一个账号的最新余额，返回它的 key（与今日用量快照的 `provider:账号名` 同口径）。"""
	key = f'{provider}:{name}'
	prev = balances.get(key)
	prev = prev if isinstance(prev, dict) else {}
	balances[key] = {
		'name': name,
		'provider': provider,
		'success': True,
		'quota': quota,
		'used': used,
		# 签到流程只拿得到 used/quota（没有 username），此时保留上次查到的 username
		'username': username if username is not None else (prev.get('username') or ''),
		'saved_at': now_ms if now_ms is not None else int(time.time() * 1000),
	}
	return key


def _prune(balances: dict, now_ms: int) -> dict:
	"""丢掉超过 30 天没成功的条目（账号删了、再也不查的残留），让文件不会无限长。"""
	cutoff = now_ms - LATEST_BALANCE_MAX_AGE_MS
	return {
		key: entry
		for key, entry in balances.items()
		if isinstance(entry, dict) and int(entry.get('saved_at') or 0) >= cutoff
	}


def record_balance_results(provider: str, results: list[dict], now_ms: int | None = None) -> int:
	"""把一批查询结果里**成功**的条目写入最新余额，返回写入条数（失败条目直接跳过）。"""
	ok = [r for r in results if r.get('success') and r.get('name')]
	if not ok:
		return 0
	now = now_ms if now_ms is not None else int(time.time() * 1000)
	balances = _prune(load_latest_balances(), now)
	for r in ok:
		_upsert(balances, provider, r['name'], r.get('used', 0), r.get('quota', 0), r.get('username'), now)
	try:
		_save_latest_balances(balances)
	except Exception as e:
		# 展示缓存写失败不能拖垮签到/查询主流程
		print(f'[BALANCE] 保存最新余额失败: {e}')
		return 0
	return len(ok)


def record_balance_result(
	provider: str, name: str, used: float, quota: float, username: str | None = None, now_ms: int | None = None
) -> None:
	"""记录单个账号的余额（签到、0 点快照顺带拿到的真实读数）。username 未知时保留上次的值。"""
	now = now_ms if now_ms is not None else int(time.time() * 1000)
	balances = _prune(load_latest_balances(), now)
	_upsert(balances, provider, name, used, quota, username, now)
	try:
		_save_latest_balances(balances)
	except Exception as e:
		print(f'[BALANCE] 保存最新余额失败: {e}')


@balances_router.get('/api/balances/latest')
async def get_latest_balances():
	"""返回每个账号最后一次成功查询到的余额，供账号页打开时直接展示。

	`saved_at` 是条目自己的查询时间（毫秒），前端据此提示「x 前查的」。已删除账号的残留
	条目也可能仍在文件里（服务端不知道账号删没删），前端只按当前账号列表取数，
	不会把它们算进总余额；删除账号时前端会调 /api/balances/forget 顺手清掉，
	超过 30 天的条目也会在下一次写入时被清掉。
	"""
	balances = load_latest_balances()
	saved_at = max(
		(int(e.get('saved_at') or 0) for e in balances.values() if isinstance(e, dict)),
		default=0,
	)
	return {'success': True, 'saved_at': saved_at or None, 'balances': balances}


@balances_router.post('/api/balances/forget')
async def forget_latest_balances(req: dict):
	"""删掉指定 key 的最新余额条目（前端删除账号后调用；key 是 `provider:账号名`）。

	同名账号删了再加回来时，旧余额会直接顶着新账号显示 —— 那是最容易让人误判的场景，
	所以删除动作要把它一起清掉。key 不存在时静默跳过，接口保持幂等。
	"""
	keys = req.get('keys') or []
	if not isinstance(keys, list):
		return {'success': False, 'error': 'keys 必须是数组'}
	balances = load_latest_balances()
	removed = 0
	for key in keys:
		if isinstance(key, str) and key in balances:
			del balances[key]
			removed += 1
	if removed:
		try:
			_save_latest_balances(balances)
		except Exception as e:
			print(f'[BALANCE] 清理最新余额失败: {e}')
			return {'success': False, 'error': str(e)}
	return {'success': True, 'removed': removed}
