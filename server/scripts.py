"""供网页与 agent 获取的浏览器签到脚本。"""

import json
from pathlib import Path


def build_checkin_script(site, accounts, turnstile: dict) -> str:
	import balance_server as bs

	template = (Path(bs.__file__).parent / 'templates' / 'site_checkin.js').read_text(encoding='utf-8')
	config = {
		'type': site.type, 'path': site.sign_in_path, 'api_user_key': site.api_user_key,
		'site_key': turnstile.get('site_key') or '',
		'turnstile_enabled': turnstile.get('enabled', True),
		'accounts': [{'name': a.name, 'access_token': a.access_token, 'user_id': a.user_id} for a in accounts],
	}
	payload = json.dumps(config, ensure_ascii=False).replace('<', '\\u003c').replace('>', '\\u003e')
	return template.replace('__NEWAPI_CHECKIN_CONFIG__', payload, 1)
