"""给 agent 使用的管理 API：功能发现、统一调用、账号管理与汇总状态。"""

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from server import lottery

admin_router = APIRouter()


class AdminRequest(BaseModel):
	model_config = ConfigDict(extra='forbid')


class ExecuteRequest(AdminRequest):
	action: str
	path_params: dict[str, str] = Field(default_factory=dict)
	query: dict = Field(default_factory=dict)
	body: dict | None = None


class AccountAddRequest(AdminRequest):
	kind: str
	site_id: str = ''
	account: dict


class AccountUpdateRequest(AdminRequest):
	ref: str
	account: dict
	expected_name: str | None = None


class AccountDeleteRequest(AdminRequest):
	refs: list[str]
	expected_names: dict[str, str] = Field(default_factory=dict)


class AccountImportRequest(AdminRequest):
	accounts: list[dict]
	mode: str = 'append'


class DedupeRequest(AdminRequest):
	apply: bool = False


class BalanceQueryRequest(AdminRequest):
	refs: list[str] | None = None


class CheckinStartRequest(AdminRequest):
	providers: list[str] | None = None
	login_mode: str = 'slow'


_ACTION_NAMES = {
	'admin_overview': 'overview.get', 'admin_accounts': 'accounts.list',
	'admin_accounts_export': 'accounts.export', 'admin_accounts_add': 'accounts.add',
	'admin_accounts_update': 'accounts.update', 'admin_accounts_delete': 'accounts.delete',
	'admin_accounts_import': 'accounts.import', 'admin_accounts_dedupe': 'accounts.dedupe',
	'admin_balances_query': 'balances.query', 'admin_checkin_status': 'checkin.status',
	'admin_checkin_start': 'checkin.start', 'admin_site_patrol': 'sites.patrol',
	'get_config': 'config.get', 'save_config': 'config.save',
	'get_sites': 'sites.list', 'save_sites': 'sites.save', 'probe_site': 'sites.probe',
	'get_site_accounts': 'sites.accounts.list', 'post_site_accounts': 'sites.accounts.save',
	'query_site': 'sites.balances.query', 'site_checkin_start': 'sites.checkin.start',
	'site_checkin_status': 'sites.checkin.status', 'site_checkin_sync': 'sites.checkin.sync',
	'site_checkin_info_all': 'sites.checkin.info', 'site_turnstile_status': 'sites.turnstile.get',
	'get_checkin_settings': 'checkin.settings.get', 'update_checkin_settings': 'checkin.settings.save',
	'get_token_accounts': 'token.accounts.list', 'save_token_accounts': 'token.accounts.save',
	'query_with_token': 'token.balances.query', 'checkin_with_token': 'token.checkin',
	'query': 'cookie.balances.query', 'checkin': 'cookie.checkin',
	'anyrouter_checkin_start': 'cookie.checkin.start', 'anyrouter_checkin_status': 'cookie.checkin.status',
	'anyrouter_cookie_status': 'cookie.status', 'anyrouter_renew': 'cookie.renew', 'waf_warmup': 'waf.warmup',
	'get_login_accounts': 'login.accounts.list', 'save_login_accounts': 'login.accounts.save',
	'query_login_accounts': 'login.balances.legacy', 'login_accounts_balances': 'login.balances.query',
	'login_checkin_fast': 'login.checkin.fast', 'login_checkin_start': 'login.checkin.start',
	'login_checkin_stop': 'login.checkin.stop', 'login_checkin_status': 'login.checkin.status',
	'get_latest_balances': 'balances.latest', 'forget_latest_balances': 'balances.forget',
	'get_today_usage': 'usage.today', 'get_usage_history': 'usage.history', 'manual_snapshot': 'usage.snapshot',
	'keys_list': 'keys.list', 'keys_create': 'keys.create', 'keys_delete': 'keys.delete',
	'monitor_start': 'monitor.start', 'monitor_stop': 'monitor.stop', 'monitor_status': 'monitor.status',
	'get_notify': 'notify.get', 'save_notify': 'notify.save', 'test_notify': 'notify.test',
	'turnstile_solver_status': 'solver.get', 'save_turnstile_solver': 'solver.save',
	'test_turnstile_solver': 'solver.test', 'solver_stats': 'solver.stats', 'solver_balance': 'solver.balance',
	'protection_test': 'protection.test', 'get_proxy_info': 'proxy.info',
	'collect_key': 'accounts.collect_key', 'collect_token': 'accounts.collect',
	'get_lottery_settings': 'lottery.settings.get', 'save_lottery_settings': 'lottery.settings.save',
	'lottery_status': 'lottery.status', 'lottery_start': 'lottery.start', 'lottery_stop': 'lottery.stop',
	'lottery_history': 'lottery.history',
	'clear_lottery_pending': 'lottery.pending.clear', 'site_checkin_script': 'sites.checkin.script',
	'admin_usage_report': 'usage.report',
}
_META_PATHS = {'/api/login', '/api/logout', '/api/check-auth', '/api/admin/execute', '/api/admin/capabilities', '/api/admin/schema', '/api/admin/guide'}


def _routes() -> dict[str, tuple[APIRoute, str]]:
	import balance_server as bs

	result = {}
	for route in bs.app.routes:
		if not isinstance(route, APIRoute) or not route.path.startswith('/api/') or route.path in _META_PATHS:
			continue
		for method in sorted(route.methods & {'GET', 'POST', 'PUT', 'DELETE'}):
			name = _ACTION_NAMES.get(route.name, route.name)
			if name in result:
				name += '.' + method.lower()
			result[name] = (route, method)
	return result


def install_openapi(app):
	def schema():
		if app.openapi_schema is not None:
			return app.openapi_schema
		from server.sites import NewapiSite

		data = get_openapi(title=app.title, version=app.version, routes=app.routes)
		data.setdefault('components', {}).setdefault('schemas', {})['NewapiSite'] = NewapiSite.model_json_schema()
		data['paths']['/api/sites']['post']['requestBody']['content']['application/json']['schema'] = {
			'type': 'object', 'properties': {
				'sites': {'type': 'array', 'items': {'$ref': '#/components/schemas/NewapiSite'}, 'default': []},
			},
		}
		data.setdefault('components', {}).setdefault('securitySchemes', {}).update({
			'AdminBasic': {'type': 'http', 'scheme': 'basic', 'description': '与 Web UI 相同的管理员账号密码'},
			'BearerAuth': {'type': 'http', 'scheme': 'bearer', 'description': 'POST /api/login 返回的 token'},
		})
		for path, methods in data['paths'].items():
			for method, operation in methods.items():
				if method not in ('get', 'post', 'put', 'delete', 'options'):
					continue
				if path.startswith('/api/') and path not in ('/api/login', '/api/logout', '/api/check-auth', '/api/collect'):
					operation['security'] = [{'AdminBasic': []}, {'BearerAuth': []}]
		data['x-agent-capabilities'] = '/api/admin/capabilities'
		app.openapi_schema = data
		return data
	app.openapi = schema


def _buckets() -> tuple[dict[str, list[dict]], dict]:
	import balance_server as bs

	def read(path, default):
		try:
			return bs._read_json_cached(path) if path.exists() else default
		except Exception:
			raise HTTPException(409, f'{path.name} 无法读取，请先修复配置') from None
	try:
		sites = {s.id: s for s in [bs.NewapiSite(**raw) for raw in read(bs.NEWAPI_SITES_FILE, [])]}
	except (TypeError, ValidationError):
		raise HTTPException(409, '站点配置格式异常，拒绝修改账号') from None
	config = read(bs.CONFIG_FILE, {})
	buckets = {
		'token': read(bs.NEW_ACCOUNTS_FILE, []),
		'cookie': config.get('accounts', []) if isinstance(config, dict) else config,
		'login': read(bs.AGENTROUTER_ACCOUNTS_FILE, []),
	}
	for site in sites.values():
		buckets['site:' + site.id] = read(site.accounts_path(), [])
	for key, accounts in buckets.items():
		if not isinstance(accounts, list) or any(not isinstance(a, dict) for a in accounts):
			raise HTTPException(409, f'{key} 账号配置格式异常，拒绝修改账号')
		buckets[key] = [_normalize(key, a) for a in accounts]
	return buckets, sites


def _resolve(ref: str, buckets: dict) -> tuple[str, int]:
	try:
		bucket, index_str = ref.rsplit(':', 1)
		index = int(index_str)
		if bucket not in buckets or index < 0 or index >= len(buckets[bucket]):
			raise ValueError
		return bucket, index
	except (ValueError, KeyError):
		raise HTTPException(400, f'账号引用无效：{ref}') from None


def _provider(bucket: str) -> str:
	return bucket[5:] if bucket.startswith('site:') else ('agentrouter' if bucket == 'login' else 'anyrouter')


def _normalize(bucket: str, account: dict) -> dict:
	import balance_server as bs

	model = bs.NewapiAccountItem if bucket.startswith('site:') else {'token': bs.TokenAccountItem, 'cookie': bs.AccountItem, 'login': bs.LoginAccountItem}.get(bucket)
	if model is None:
		raise HTTPException(400, 'kind 必须为 token、cookie、login 或 site')
	account = dict(account)
	for field in ('user_id', 'api_user'):
		if field in account and account[field] is not None:
			account[field] = str(account[field])
	if bucket.startswith('site:'):
		site = bs.get_newapi_site(bucket[5:])
		if site is not None and site.auth_login_path and 'auth_mode' not in account:
			account['auth_mode'] = 'password' if account.get('username') and account.get('password') and not account.get('refresh_token') else 'cookie'
	try:
		result = model(**account).model_dump()
	except ValidationError as e:
		raise HTTPException(422, e.errors(include_input=False)) from None
	if not str(result.get('name') or '').strip():
		raise HTTPException(400, '账号名称不能为空')
	return result


def _commit(buckets: dict[str, list[dict]], sites: dict, changed: set[str]):
	"""只修改变动的账号桶，cookie 保存保留 SMTP、打码和通知配置。"""
	import balance_server as bs

	writes = []
	for bucket in sorted(changed):
		if bucket == 'cookie':
			config = bs._read_json_cached(bs.CONFIG_FILE) if bs.CONFIG_FILE.exists() else {}
			config = dict(config) if isinstance(config, dict) else {}
			config['accounts'] = buckets[bucket]
			writes.append((bs.CONFIG_FILE, config))
		elif bucket == 'token':
			writes.append((bs.NEW_ACCOUNTS_FILE, buckets[bucket]))
		elif bucket == 'login':
			writes.append((bs.AGENTROUTER_ACCOUNTS_FILE, buckets[bucket]))
		else:
			writes.append((sites[bucket[5:]].accounts_path(), buckets[bucket]))
	backups = {p: json.loads(p.read_text()) if p.exists() else None for p, _ in writes}
	completed = []
	try:
		for path, data in writes:
			bs._atomic_write_json(path, data, indent=2)
			completed.append(path)
	except Exception:
		for path in completed:
			if backups[path] is None:
				path.unlink(missing_ok=True)
			else:
				bs._atomic_write_json(path, backups[path], indent=2)
		raise


def _rows(buckets: dict, include_secrets: bool = False) -> list[dict]:
	rows = []
	for bucket, accounts in buckets.items():
		for index, account in enumerate(accounts):
			visible = dict(account) if include_secrets else {k: v for k, v in account.items() if k not in ('access_token', 'refresh_token', 'password', 'cookies')}
			rows.append({
				**visible, 'ref': f'{bucket}:{index}', 'kind': 'site' if bucket.startswith('site:') else bucket,
				'provider': _provider(bucket), 'site_id': bucket[5:] if bucket.startswith('site:') else None,
			})
	return rows


@admin_router.get('/api/admin/capabilities')
async def admin_capabilities():
	"""完整业务动作列表；所有动作也可经原 REST 路径调用。"""
	import balance_server as bs

	schema = bs.app.openapi()
	actions = []
	for name, (route, method) in sorted(_routes().items()):
		operation = schema['paths'][route.path][method.lower()]
		actions.append({
			'action': name, 'method': method, 'path': route.path,
			'summary': operation.get('description') or operation.get('summary'),
			'parameters': operation.get('parameters', []), 'request_body': operation.get('requestBody'),
		})
	return {'success': True, 'authentication': ['HTTP Basic（管理员账号密码）', 'Bearer（/api/login）'], 'execute_url': '/api/admin/execute', 'schema_url': '/api/admin/schema', 'guide_url': '/api/admin/guide', 'actions': actions}


@admin_router.post('/api/admin/execute')
async def admin_execute(req: ExecuteRequest, request: Request):
	"""按功能清单中的 action 调用同一业务路由，复用参数校验与现有任务锁。"""
	pair = _routes().get(req.action)
	if pair is None:
		raise HTTPException(400, '未知 action，请先查询 /api/admin/capabilities')
	route, method = pair
	if set(req.path_params) != set(route.param_convertors):
		raise HTTPException(400, f'path_params 需要这些字段：{list(route.param_convertors)}')
	path, converted = route.path_format, {}
	for key, converter in route.param_convertors.items():
		value = req.path_params[key]
		if any(c in value for c in '/\\?#'):
			raise HTTPException(400, '路径参数不能包含 /、\\、? 或 #')
		try:
			converted[key] = converter.convert(value)
		except ValueError:
			raise HTTPException(422, f'路径参数格式无效：{key}') from None
		path = path.replace('{' + key + '}', value)
	body = json.dumps(req.body, ensure_ascii=False).encode() if req.body is not None else b''
	headers = [(k, v) for k, v in request.scope['headers'] if k.lower() not in (b'content-length', b'content-type')]
	headers += [(b'content-type', b'application/json'), (b'content-length', str(len(body)).encode())]
	scope = {**request.scope, 'method': method, 'path': path, 'raw_path': path.encode(), 'path_params': converted, 'query_string': urlencode(req.query, doseq=True).encode(), 'headers': headers, 'route': route}

	async def receive():
		return {'type': 'http.request', 'body': body, 'more_body': False}

	try:
		response = await route.get_route_handler()(Request(scope, receive))
		payload = json.loads(response.body)
		if response.background is not None:
			await response.background()
	except RequestValidationError as e:
		return JSONResponse({'success': False, 'action': req.action, 'error': '请求参数校验失败', 'details': [{k: v for k, v in error.items() if k in ('loc', 'msg', 'type')} for error in e.errors()]}, status_code=422)
	return JSONResponse(jsonable_encoder({
		'success': response.status_code < 400 and (not isinstance(payload, dict) or payload.get('success') is not False),
		'action': req.action, 'http_status': response.status_code, 'result': payload,
	}), status_code=response.status_code)


@admin_router.get('/api/admin/schema')
async def admin_schema():
	import balance_server as bs

	return bs.app.openapi()


@admin_router.get('/api/admin/guide')
async def admin_guide():
	import balance_server as bs

	path = Path(bs.__file__).parent / 'docs' / 'agent-api.md'
	return {'success': True, 'markdown': path.read_text(encoding='utf-8')}


@admin_router.get('/api/admin/accounts')
async def admin_accounts(include_secrets: bool = False, provider: str = '', search: str = ''):
	"""聚合账号与 ref；默认省略凭据，include_secrets=true 返回完整管理信息。"""
	buckets, _ = _buckets()
	rows = _rows(buckets, include_secrets)
	if provider:
		rows = [r for r in rows if r['provider'] == provider or r['kind'] == provider]
	if search:
		rows = [r for r in rows if search.lower() in r['name'].lower()]
	return {'success': True, 'accounts': rows, 'total': len(rows)}


@admin_router.get('/api/admin/accounts/export')
async def admin_accounts_export():
	"""导出可重新导入的四类账号 JSON，包含凭据。"""
	buckets, _ = _buckets()
	return {'success': True, 'accounts': _rows(buckets, True)}


@admin_router.post('/api/admin/accounts/add')
async def admin_accounts_add(req: AccountAddRequest):
	buckets, sites = _buckets()
	bucket = 'site:' + req.site_id if req.kind == 'site' else req.kind
	if bucket not in buckets:
		raise HTTPException(400, '账号类型或站点无效')
	account = _normalize(bucket, req.account)
	if any(a['name'] == account['name'] for a in buckets[bucket]):
		raise HTTPException(409, '该来源已有同名账号，请使用 accounts.update')
	buckets[bucket].append(account)
	_commit(buckets, sites, {bucket})
	return {'success': True, 'ref': f'{bucket}:{len(buckets[bucket]) - 1}', 'name': account['name']}


@admin_router.post('/api/admin/accounts/update')
async def admin_accounts_update(req: AccountUpdateRequest):
	buckets, sites = _buckets()
	bucket, index = _resolve(req.ref, buckets)
	if req.expected_name is not None and buckets[bucket][index]['name'] != req.expected_name:
		raise HTTPException(409, '账号引用已改变，请重新查询 accounts.list')
	account = _normalize(bucket, {**buckets[bucket][index], **req.account})
	if any(i != index and a['name'] == account['name'] for i, a in enumerate(buckets[bucket])):
		raise HTTPException(409, '该来源已有同名账号')
	buckets[bucket][index] = account
	_commit(buckets, sites, {bucket})
	return {'success': True, 'ref': req.ref, 'name': account['name']}


@admin_router.post('/api/admin/accounts/delete')
async def admin_accounts_delete(req: AccountDeleteRequest):
	import balance_server as bs

	buckets, sites = _buckets()
	resolved = []
	for ref in set(req.refs):
		bucket, index = _resolve(ref, buckets)
		if ref in req.expected_names and buckets[bucket][index]['name'] != req.expected_names[ref]:
			raise HTTPException(409, '账号引用已改变，请重新查询 accounts.list')
		resolved.append((bucket, index))
	removed = []
	for bucket, index in sorted(resolved, reverse=True):
		account = buckets[bucket].pop(index)
		removed.append(f'{_provider(bucket)}:{account["name"]}')
	_commit(buckets, sites, {bucket for bucket, _ in resolved})
	remaining = {f'{_provider(bucket)}:{account["name"]}' for bucket, accounts in buckets.items() for account in accounts}
	await bs.forget_latest_balances({'keys': [key for key in removed if key not in remaining]})
	return {'success': True, 'removed': len(resolved)}


@admin_router.post('/api/admin/accounts/import')
async def admin_accounts_import(req: AccountImportRequest):
	buckets, sites = _buckets()
	if req.mode not in ('append', 'replace'):
		raise HTTPException(400, 'mode 必须为 append 或 replace')
	next_buckets = {k: list(v) if req.mode == 'append' else [] for k, v in buckets.items()}
	for raw in req.accounts:
		kind = raw.get('kind')
		provider = raw.get('site_id') or raw.get('provider') or ''
		login_supported = provider in sites and (
			sites[provider].auth_login_path or sites[provider].type in ('sub2api', 'chatflows')
		)
		if kind == 'site' or (provider in sites and (
			raw.get('access_token') or raw.get('refresh_token') or (
				login_supported and raw.get('username') and raw.get('password')
			)
		)):
			bucket = 'site:' + provider
		elif kind in ('token', 'cookie', 'login'):
			bucket = kind
		elif raw.get('access_token'):
			bucket = 'token'
		elif raw.get('username') and raw.get('password'):
			bucket = 'login'
		else:
			bucket = 'cookie'
		if bucket not in next_buckets:
			raise HTTPException(400, f'未接入站点：{provider}')
		next_buckets[bucket].append(_normalize(bucket, raw))
	changed = {k for k in buckets if buckets[k] != next_buckets[k]}
	_commit(next_buckets, sites, changed)
	return {'success': True, 'imported': len(req.accounts), 'total': sum(map(len, next_buckets.values()))}


def _dedupe_key(bucket: str, account: dict) -> str:
	if bucket == 'cookie':
		return 'anyrouter:' + account['api_user']
	if bucket == 'token':
		return 'anyrouter:' + account['user_id']
	if bucket == 'login':
		return 'agentrouter:' + account['username'].lower()
	return bucket[5:] + ':' + (account.get('user_id') or account['name'])


@admin_router.post('/api/admin/accounts/dedupe')
async def admin_accounts_dedupe(req: DedupeRequest):
	"""预览或应用 ID 去重；token/cookie 共享身份，优先保留有效期最长的 cookie。"""
	import balance_server as bs

	buckets, sites = _buckets()
	groups = {}
	for bucket, accounts in buckets.items():
		for index, account in enumerate(accounts):
			groups.setdefault(_dedupe_key(bucket, account), []).append((bucket, index, account))
	removals = []
	for group in groups.values():
		if len(group) < 2:
			continue
		cookies = [entry for entry in group if entry[0] == 'cookie']
		def expiry(entry):
			info = bs._session_expiry_info(entry[2].get('cookies', {}).get('session', ''))
			return info['expires_at'] if info else ''
		keep = max(cookies, key=expiry) if cookies else group[0]
		removals.extend((bucket, index, account['name']) for bucket, index, account in group if (bucket, index) != keep[:2])
	if req.apply:
		for bucket, index, _ in sorted(removals, reverse=True):
			buckets[bucket].pop(index)
		_commit(buckets, sites, {bucket for bucket, _, _ in removals})
	return {'success': True, 'applied': req.apply, 'removals': [{'ref': f'{bucket}:{index}', 'name': name} for bucket, index, name in removals], 'removed': len(removals)}


@admin_router.post('/api/admin/balances/query')
async def admin_balances_query(req: BalanceQueryRequest):
	import asyncio

	import balance_server as bs

	buckets, sites = _buckets()
	refs = req.refs if req.refs is not None else [row['ref'] for row in _rows(buckets)]
	selected = {}
	for ref in refs:
		bucket, index = _resolve(ref, buckets)
		selected.setdefault(bucket, []).append((ref, buckets[bucket][index]))

	async def query_bucket(bucket, rows):
		try:
			if bucket == 'cookie':
				out = await bs.query(bs.QueryRequest(accounts=[account for _, account in rows]))
			elif bucket == 'token':
				out = await bs.query_with_token(bs.TokenQueryRequest(accounts=[account for _, account in rows]))
			elif bucket == 'login':
				out = await bs.login_accounts_balances(names=','.join(account['name'] for _, account in rows))
			else:
				out = await bs.query_site(sites[bucket[5:]].id, names=','.join(account['name'] for _, account in rows))
			if out.get('success') is False:
				raise ValueError(out.get('error') or out.get('message') or '查询失败')
			by_name = {r['name']: r for r in out['results']}
			return [{'ref': ref, 'provider': _provider(bucket), **by_name.get(account['name'], {'name': account['name'], 'success': False, 'error': '上游未返回该账号'})} for ref, account in rows]
		except Exception as e:
			return [{'ref': ref, 'provider': _provider(bucket), 'name': account['name'], 'success': False, 'error': str(e)[:180]} for ref, account in rows]
	results = [result for batch in await asyncio.gather(*(query_bucket(bucket, rows) for bucket, rows in selected.items())) for result in batch]
	return {'success': True, 'results': results, 'summary': {'total': len(results), 'success': sum(bool(r['success']) for r in results), 'total_quota': round(sum(r.get('quota', 0) for r in results if r['success']), 2)}}


@admin_router.get('/api/admin/checkin/status')
async def admin_checkin_status():
	import balance_server as bs

	return {
		'success': True, 'settings': bs._all_checkin_settings(),
		'next_auto_at': (datetime.now().astimezone() + timedelta(seconds=bs.seconds_until_midnight() + 10)).isoformat(timespec='seconds'),
		'cookie': (await bs.anyrouter_checkin_status())['status'],
		'agentrouter': (await bs.login_checkin_status())['status'],
		'sites': {s.id: bs._newapi_checkin_status_payload(s) for s in bs.load_newapi_sites()},
	}


@admin_router.post('/api/admin/checkin/start')
async def admin_checkin_start(req: CheckinStartRequest):
	import balance_server as bs

	sites = {s.id: s for s in bs.load_newapi_sites()}
	providers = req.providers if req.providers is not None else ['cookie', 'agentrouter', *[s.id for s in sites.values() if s.auto_checkin]]
	if req.login_mode not in ('slow', 'fast') or any(p not in ('cookie', 'agentrouter', 'token') and p not in sites for p in providers):
		raise HTTPException(400, 'providers 或 login_mode 无效')
	results = {}
	for provider in dict.fromkeys(providers):
		if provider == 'cookie':
			results[provider] = await bs.anyrouter_checkin_start()
		elif provider == 'agentrouter':
			results[provider] = await (bs.login_checkin_fast() if req.login_mode == 'fast' else bs.login_checkin_start())
		elif provider == 'token':
			results[provider] = await bs.checkin_with_token()
		else:
			results[provider] = await bs.site_checkin_start(provider)
	return {'success': True, 'providers': results}


@admin_router.post('/api/admin/sites/patrol')
async def admin_site_patrol():
	import balance_server as bs

	await bs.run_site_patrol()
	return {'success': True, 'sites': (await bs.get_sites())['sites']}


@admin_router.get('/api/admin/usage/report')
async def admin_usage_report(days: Annotated[int, Query(ge=1, le=90)] = 30):
	"""每日余额、实际 API 消耗和相邻日净入账汇总；原始历史继续由 usage.history 提供。"""
	import balance_server as bs

	data = bs.load_usage_data()
	dates = sorted(data)[-days:]
	series, previous = [], {}
	for date in dates:
		balance, spend, credits = 0.0, 0.0, 0.0
		for key, entry in data[date].items():
			quota = float(entry.get('quota') or 0)
			used = float(entry.get('used') or 0)
			balance += quota
			spend += max(used - float(entry.get('used0', used)), 0)
			prev = previous.get(key)
			if prev and (datetime.fromisoformat(date) - datetime.fromisoformat(prev['date'])).days == 1:
				credits += max(quota - prev['quota'] + used - prev['used'], 0)
			previous[key] = {'date': date, 'quota': quota, 'used': used}
		series.append({'date': date, 'balance': round(balance, 2), 'spend': round(spend, 2), 'net_credits': round(credits, 2)})
	return {'success': True, 'days': series, 'total_spend': round(sum(day['spend'] for day in series), 2), 'total_net_credits': round(sum(day['net_credits'] for day in series), 2)}


def _redact(value):
	if isinstance(value, dict):
		return {key: '[configured]' if key in ('password', 'email_pass', 'access_token', 'refresh_token', 'cookies', 'api_key') and item else _redact(item) for key, item in value.items()}
	if isinstance(value, list):
		return [_redact(item) for item in value]
	return value


@admin_router.get('/api/admin/overview')
async def admin_overview():
	"""不触发上游查询的运行概览；余额来自最近成功快照。"""
	import balance_server as bs
	from server.monitor import monitor_status

	buckets, sites = _buckets()
	balances = bs.load_latest_balances()
	valid_keys = {f'{row["provider"]}:{row["name"]}' for row in _rows(buckets)}
	latest = {key: value for key, value in balances.items() if key in valid_keys}
	lotteries = {}
	for site in sites.values():
		if site.type == 'sub2api' and site.lottery_supported:
			lotteries[site.id] = {'settings': lottery._settings(site), 'state': lottery.load_state(site), 'next_run_at': lottery._next_run(site)}
	return {
		'success': True, 'time': datetime.now().astimezone().isoformat(timespec='seconds'),
		'account_count': sum(map(len, buckets.values())), 'account_counts': {key: len(value) for key, value in buckets.items()},
		'sites': (await bs.get_sites(with_counts=True))['sites'],
		'balances': {'total_quota': round(sum(v.get('quota', 0) for v in latest.values()), 2), 'count': len(latest), 'source': 'latest_successful_snapshot'},
		'checkin': await admin_checkin_status(), 'lottery': lotteries, 'monitor': _redact(await monitor_status()),
	}
