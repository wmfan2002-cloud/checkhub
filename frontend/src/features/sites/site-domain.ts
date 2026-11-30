/**
 * 站点域名的规范化。
 *
 * 后端 `POST /api/sites` 要求 domain 必须带 `http(s)://`（见 balance_server.py 的
 * save_sites，以及 tests/test_newapi_sites.py::test_保存站点拒绝非法id与裸域名），
 * 因为它是直接拼 `domain + path` 发请求的，裸域名拼出来不是合法 URL。
 *
 * 而站点管理页原来在提交前把协议头 **删掉** 了（`.replace(/^https?:\/\//, "")`），
 * 于是不管用户填 `api.foo.com` 还是 `https://api.foo.com`，POST 上去的都是裸域名，
 * 后端一律回「域名要带 http(s)://」——添加站点这个功能整个是坏的。
 *
 * 现在统一走这里：没写协议就补 `https://`，协议头大小写归一（后端用的是
 * 大小写敏感的 startswith('http')，`HTTPS://` 会被判成裸域名），去掉末尾斜杠
 * （否则拼出 `https://x.com//api/status`）。探测与添加共用同一个函数，避免两边再分叉。
 */

/** 把用户输入的域名规范成后端要求的形式。空输入原样返回空串，由调用方提示必填。 */
export function normalizeSiteDomain(input: string): string {
  const trimmed = input.trim();
  if (!trimmed) return "";
  const withScheme = /^https?:\/\//i.test(trimmed)
    ? trimmed.replace(/^(https?):\/\//i, (_m, scheme: string) => `${scheme.toLowerCase()}://`)
    : `https://${trimmed}`;
  return withScheme.replace(/\/+$/, "");
}

/** 从域名推导默认站点 id：取主机名第一段，只保留字母数字与连字符。 */
export function siteIdFromDomain(input: string): string {
  const host = normalizeSiteDomain(input)
    .replace(/^https?:\/\//, "")
    .split("/")[0] ?? "";
  return (host.split(".")[0] ?? "").replace(/[^a-z0-9-]/gi, "").toLowerCase();
}
