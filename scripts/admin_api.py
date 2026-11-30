#!/usr/bin/env python3
"""管理员 API 的标准库客户端，可供 agent 直接运行或 import。"""

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


class AdminClient:
	def __init__(self, base_url: str, username: str, password: str, timeout: float = 300):
		self.base_url = base_url.rstrip('/')
		self.timeout = timeout
		self.authorization = 'Basic ' + base64.b64encode(f'{username}:{password}'.encode()).decode()
		self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

	def request(self, method: str, path: str, body=None):
		if not path.startswith('/api/'):
			raise ValueError('path 必须以 /api/ 开头')
		req = urllib.request.Request(
			self.base_url + path,
			data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
			headers={'Authorization': self.authorization, 'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0'},
			method=method,
		)
		try:
			response = self.opener.open(req, timeout=self.timeout)
		except urllib.error.HTTPError as e:
			response = e
		with response:
			result = json.loads(response.read())
			if response.status >= 400 or (isinstance(result, dict) and result.get('success') is False):
				inner = result.get('result') or {}
				message = result.get('error') or result.get('message') or result.get('detail') or inner.get('error') or inner.get('message') or f'HTTP {response.status}'
				raise RuntimeError(str(message))
		return result

	def execute(self, action: str, *, path_params=None, query=None, body=None):
		return self.request('POST', '/api/admin/execute', {
			'action': action, 'path_params': path_params or {}, 'query': query or {}, 'body': body,
		})


def _env_file(path: str) -> dict:
	values = {}
	if not path:
		return values
	for line in Path(path).read_text(encoding='utf-8').splitlines():
		line = line.strip()
		if not line or line.startswith('#') or '=' not in line:
			continue
		key, _, value = line.partition('=')
		if key.strip() in ('AUTH_USERNAME', 'AUTH_PASSWORD'):
			values[key.strip()] = value.strip().strip('\'"')
	return values


def main():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument('--url', default=os.environ.get('NEWAPI_API_URL', 'http://127.0.0.1:8003'))
	parser.add_argument('--env-file', default='', help='从指定 .env 读取 AUTH_USERNAME/AUTH_PASSWORD')
	parser.add_argument('--timeout', type=float, default=300)
	parser.add_argument('--path-params', default='{}', help='JSON 对象')
	parser.add_argument('--query', default='{}', help='JSON 对象')
	parser.add_argument('--body-file', default='', help='请求 body 的 JSON 文件；- 表示 stdin')
	parser.add_argument('command', choices=['capabilities', 'overview', 'accounts', 'execute', 'request'])
	parser.add_argument('arguments', nargs='*')
	args = parser.parse_args()
	try:
		config = _env_file(args.env_file)
		username = os.environ.get('NEWAPI_ADMIN_USERNAME') or config.get('AUTH_USERNAME') or 'admin'
		password = os.environ.get('NEWAPI_ADMIN_PASSWORD') or config.get('AUTH_PASSWORD')
		if not password:
			raise ValueError('设置 NEWAPI_ADMIN_PASSWORD，或用 --env-file 指定项目 .env')
		client = AdminClient(args.url, username, password, args.timeout)
		body = None
		if args.body_file:
			body = json.loads(sys.stdin.read() if args.body_file == '-' else Path(args.body_file).read_text())
		if args.command in ('capabilities', 'overview', 'accounts'):
			result = client.request('GET', '/api/admin/' + args.command)
		elif args.command == 'execute' and len(args.arguments) == 1:
			result = client.execute(args.arguments[0], path_params=json.loads(args.path_params), query=json.loads(args.query), body=body)
		elif args.command == 'request' and len(args.arguments) == 2:
			result = client.request(args.arguments[0].upper(), args.arguments[1], body)
		else:
			raise ValueError('execute 需要 action；request 需要 METHOD 和 /api/PATH')
		print(json.dumps(result, ensure_ascii=False, indent=2))
	except Exception as e:
		print(f'API 调用失败：{e}', file=sys.stderr)
		return 1
	return 0


if __name__ == '__main__':
	raise SystemExit(main())
