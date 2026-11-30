"""管理员认证：网页登录 Bearer 与 agent 使用的 HTTP Basic 共用管理员凭据。"""

import base64
import binascii
import hmac
import time


def is_admin_request(request) -> bool:
	import balance_server as bs

	header = request.headers.get('Authorization', '')
	scheme, _, value = header.partition(' ')
	if scheme.lower() == 'basic':
		try:
			decoded = base64.b64decode(value, validate=True).decode('utf-8')
			username, password = decoded.split(':', 1)
		except (ValueError, UnicodeError, binascii.Error):
			return False
		return hmac.compare_digest(username.encode(), bs.AUTH_USERNAME.encode()) and hmac.compare_digest(
			password.encode(), bs.AUTH_PASSWORD.encode(),
		)
	if scheme.lower() == 'bearer':
		expires = bs.active_tokens.get(value)
		if expires and time.time() <= expires:
			return True
		bs.active_tokens.pop(value, None)
	return False
