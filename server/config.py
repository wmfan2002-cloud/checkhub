"""配置常量与环境（.env 加载、代理、UA、全部文件路径、并发上限）。

设计约定：本模块是唯一的常量住所，业务域一律 `from server.config import <名字>`；
测试要改写某个路径常量时 patch **被测模块**的绑定（如 `server.usage.USAGE_FILE`），
与此前 patch `bs.USAGE_FILE` 的语义一致（bs 过渡期重导出同一批名字）。

import 本模块即自动加载 .env（已存在的环境变量优先），保证独立导入 server.* 时
env 派生值依然正确。
"""

import os
import re
from pathlib import Path

# ── .env 加载 ────────────────────────────────────────────────────────────────


def _load_dotenv() -> None:
	"""极简 .env 加载：KEY=VALUE 每行一条，# 开头是注释；已存在的环境变量优先于 .env。"""
	env_file = Path(__file__).parent.parent / '.env'
	try:
		for line in env_file.read_text(encoding='utf-8').splitlines():
			line = line.strip()
			if not line or line.startswith('#') or '=' not in line:
				continue
			key, _, value = line.partition('=')
			key, value = key.strip(), value.strip().strip('\'"')
			if key and key not in os.environ:
				os.environ[key] = value
	except OSError:
		pass  # 没有 .env 就全靠环境变量


_load_dotenv()

# ── 代理与出口 ───────────────────────────────────────────────────────────────
# .env 已在上面加载完毕，env 派生值在此之后计算（原先 _PROXY 在 _load_dotenv 之前
# 求值，.env 里的 HTTPS_PROXY 实际不生效 —— 迁移顺带修正了这个顺序问题）。
#
# 出口必须可配，且 anyrouter 与 agentrouter 要能分开配——两者的要求恰好相反：
# - anyrouter.top：curl_cffi 的 impersonate 叠加本地代理在部分节点上会直接栽在 TLS
#   握手上（curl (35) TLS connect error: error:00000000:invalid library，BoringSSL
#   内部错误），出口本身在墙外时直连反而是唯一能用的路径
# - agentrouter.org：前面是阿里云 WAF，对机房 IP 直连一律回一张 challenge 页（HTTP 200
#   但 content-type 是 text/html，余额查询报「登录响应不是 JSON」），必须经代理
#
# 两个开关都用 `in os.environ` 判断而非 `.get() or 默认值`：显式设成空值表达的是
# 「直连」这个有效意图，用 or 会把它短路回默认代理。空值最终落成 proxies={'https': ''}
# 即 CURLOPT_PROXY=''——这一步不能省：proxies 传 None 时 libcurl 会自己去读
# HTTPS_PROXY/HTTP_PROXY 环境变量，「直连」就又悄悄走回代理了。

_DEFAULT_LOCAL_PROXY = 'http://127.0.0.1:7890'
if 'UPSTREAM_PROXY' in os.environ:
	_LOCAL_PROXY = os.environ['UPSTREAM_PROXY'].strip()
else:
	_LOCAL_PROXY = os.environ.get('HTTPS_PROXY') or os.environ.get('HTTP_PROXY') or _DEFAULT_LOCAL_PROXY
# 与 _LOCAL_PROXY 同源：_PROXY 只喂给 /api/system/proxy-info 展示，而真正发请求的调用点
# 全用 _LOCAL_PROXY，两者不同源的话诊断页显示的出口可能压根不是实际出口
_PROXY = _LOCAL_PROXY
# agentrouter 默认恒走本地代理，不跟随 UPSTREAM_PROXY（理由见上）
_AGENTROUTER_PROXY = (
	os.environ['AGENTROUTER_PROXY'].strip() if 'AGENTROUTER_PROXY' in os.environ else _DEFAULT_LOCAL_PROXY
)
print(f'[PROXY] 上游出口: {_LOCAL_PROXY or "直连"} · agentrouter 出口: {_AGENTROUTER_PROXY or "直连"}')

# AgentRouter 的可用域名：第一个是主域，其余是备用域，按顺序故障转移。
# ps.air-outer.com 与 agentrouter.org 是同一套 new-api 后端（实测 /api/user/login
# 的响应体、状态码完全一致，只是解析到不同 IP），主域不可达 / 被 WAF 拦截 / 5xx 时
# 依次尝试后面的域名。cookie 与域名绑定，所以登录和读余额必须在同一个域名上完成
# （见 server/agentrouter.py）。环境变量用逗号分隔，第一个即主域。
_AGENTROUTER_DOMAIN_ENV = (
	os.environ.get('AGENTROUTER_DOMAINS') or 'https://agentrouter.org,https://ps.air-outer.com'
)
AGENTROUTER_DOMAINS = [
	d.strip().rstrip('/') for d in _AGENTROUTER_DOMAIN_ENV.split(',') if d.strip()
] or ['https://agentrouter.org']

# 上游请求统一的浏览器 UA
USER_AGENT = (
	'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36'
)

# ── 文件路径（都在服务目录下；测试会改写它们指向 tmp_path）──────────────────
_BASE_DIR = Path(__file__).parent.parent

CONFIG_FILE = _BASE_DIR / 'saved_config.json'
NEW_ACCOUNTS_FILE = _BASE_DIR / 'new_accounts_config.json'
USAGE_FILE = _BASE_DIR / 'daily_usage.json'
AGENTROUTER_ACCOUNTS_FILE = _BASE_DIR / 'agentrouter_accounts.json'
CHECKIN_STATE_FILE = _BASE_DIR / 'checkin_state.json'
ANYROUTER_CHECKIN_STATE_FILE = _BASE_DIR / 'anyrouter_checkin_state.json'
CHECKIN_SETTINGS_FILE = _BASE_DIR / 'checkin_settings.json'
NEWAPI_SITES_FILE = _BASE_DIR / 'newapi_sites.json'
KEYS_CACHE_FILE = _BASE_DIR / 'keys_cache.json'
AGENTROUTER_SESSION_FILE = _BASE_DIR / 'agentrouter_sessions.json'
# 每个账号最后一次成功查询到的余额（只留最新一条，不存历史；见 server/balances.py）
LATEST_BALANCES_FILE = _BASE_DIR / 'latest_balances.json'

# ── mihomo 出口轮换 ─────────────────────────────────────────────────────────

MIHOMO_CONFIG_FILE = Path(os.environ.get('MIHOMO_CONFIG') or Path.home() / 'mihomo' / 'config.yaml')
MIHOMO_GROUP = os.environ.get('MIHOMO_GROUP', '')  # mihomo 代理组名，出口轮换用；空 = 不轮换（行为安全降级）
# 组里混着信息项（剩余流量/官网）和子分组（自动选择/故障转移），还有全部不可达的 V6 节点，都跳过
MIHOMO_NODE_SKIP = re.compile(r'剩余流量|重置|到期|建议|官网|自动选择|故障转移|V6')

# ── 速率与间隔 ───────────────────────────────────────────────────────────────

# Login 账号签到节奏：每个账号之间随机等待 30~60 分钟，避免登录接口按 IP 限流（429）
CHECKIN_MIN_DELAY = 1800  # 30 分钟（默认；实际间隔以 checkin_settings 的 agentrouter_gap_min/max 为准）
CHECKIN_MAX_DELAY = 3600  # 60 分钟

# 防护 cookies 缓存 TTL（秒）
WAF_CACHE_TTL = 300  # 5 分钟

# 单站并发上限。总并发受线程池 32 约束；AgentRouter 的 token 与 cookie 两类账号会同时
# 查询，因此 12 × 2 = 24 仍在池容量内。Login（agentrouter.org）不在此列——登录接口按 IP 限流。
ANYROUTER_CONCURRENCY = 12
# 通用 new-api 站点的默认并发，可被单个站点配置里的 concurrency 覆盖
NEWAPI_CONCURRENCY = 10

# ── new-api 令牌接口 ─────────────────────────────────────────────────────────

TOKEN_LIST_PATH = '/api/token/'
TOKEN_PAGE_SIZE = 100
KEYS_CACHE_MAX_AGE = 30 * 24 * 3600  # 保存时清掉一个月没碰过的条目，防无限增长
AGENTROUTER_SESSION_TTL = 6 * 3600
