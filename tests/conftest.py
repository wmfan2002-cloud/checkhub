"""测试的全局隔离。

最新余额快照（latest_balances.json）会被几乎每个「写今日用量」的测试间接触发
（record_usage_results / record_account_usage 都会同步写它）。单个测试只 patch 了
USAGE_FILE，不 patch 这个路径的话，跑一遍测试就会把仓库根目录下的真实文件写脏。

这里统一指到 tmp_path：测试各写各的，真实数据文件完全不动。需要断言内容的测试
（tests/test_balances.py）自己再 patch 一次即可。
"""

import asyncio
import json
from urllib.parse import urlsplit

import pytest

import balance_server as bs
from server import balances


@pytest.fixture(autouse=True)
def _isolate_latest_balances(tmp_path, monkeypatch):
	monkeypatch.setattr(bs, 'LATEST_BALANCES_FILE', tmp_path / 'latest_balances.json')
	monkeypatch.setattr(balances, '_balances_cache', None)
	monkeypatch.setattr(balances, '_balances_cache_path', None)


@pytest.fixture
def api_client():
	"""直接执行 ASGI HTTP 链路，不启动 lifespan，不需要额外 HTTP 客户端依赖。"""
	def call(method, path, body=None, headers=None):
		async def request():
			url = urlsplit(path)
			payload = json.dumps(body).encode() if body is not None else b''
			request_headers = {'content-type': 'application/json', **(headers or {})}
			scope = {
				'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
				'method': method, 'scheme': 'http', 'path': url.path, 'raw_path': url.path.encode(),
				'query_string': url.query.encode(), 'root_path': '', 'server': ('testserver', 80),
				'client': ('127.0.0.1', 1234),
				'headers': [(k.lower().encode(), v.encode()) for k, v in request_headers.items()],
			}
			sent_body = False
			finished = asyncio.Event()
			events = []

			async def receive():
				nonlocal sent_body
				if not sent_body:
					sent_body = True
					return {'type': 'http.request', 'body': payload, 'more_body': False}
				await finished.wait()
				return {'type': 'http.disconnect'}

			async def send(message):
				events.append(message)
				if message['type'] == 'http.response.body' and not message.get('more_body', False):
					finished.set()

			await asyncio.wait_for(bs.app(scope, receive, send), timeout=10)
			start = next(e for e in events if e['type'] == 'http.response.start')
			data = b''.join(e.get('body', b'') for e in events if e['type'] == 'http.response.body')
			return start['status'], json.loads(data), {k.decode(): v.decode() for k, v in start['headers']}
		return asyncio.run(request())
	return call
