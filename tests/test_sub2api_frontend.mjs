/** 执行生成的 Sub2API 浏览器脚本，并核实 Token 采集与 JSON 导入往返。 */
import assert from "node:assert/strict";
import vm from "node:vm";

const { buildBookmarklet } = await import(new URL("../frontend/src/features/sites/build-bookmarklet.ts", import.meta.url).href);
const { buildSiteScript } = await import(new URL("../frontend/src/features/checkin/build-site-script.ts", import.meta.url).href);
const { classifyJsonAccounts, serializeAccountsToJson } = await import(new URL("../frontend/src/features/accounts/account-json.ts", import.meta.url).href);
const { isFreeggSite, isMengmaSite, usesWebLogin, siteCheckinPage } = await import(new URL("../frontend/src/features/sites/site-protocol.ts", import.meta.url).href);
const { finishedSummary } = await import(new URL("../frontend/src/features/checkin/checkin-format.ts", import.meta.url).href);

let passed = 0;
async function test(name, body) {
  try { await body(); passed++; console.log("  ✓ " + name); }
  catch (error) { process.exitCode = 1; console.error("  ✗ " + name + ": " + error.message); }
}

async function collect(values, key = "collect-key") {
  const storage = new Map(Object.entries(values));
  const calls = [];
  vm.runInNewContext(buildBookmarklet(key, "https://manager.example").replace(/^javascript:/, ""), {
    localStorage: { getItem: (key) => storage.get(key) ?? null, key: (i) => [...storage.keys()][i], length: storage.size },
    location: { origin: "https://sub.example" }, alert() {},
    fetch: async (url, init) => { calls.push({ url, body: JSON.parse(init.body) }); return { json: async () => ({ success: true }) }; },
  });
  return calls;
}

await test("Sub2API 采集 auth_token、refresh_token 和 auth_user.id", async () => {
  const calls = await collect({ auth_token: "web-access-token", refresh_token: "web-refresh-token", auth_user: '{"id":7}' });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "https://manager.example/api/collect");
  assert.deepEqual(calls[0].body, { site_url: "https://sub.example", access_token: "web-access-token", refresh_token: "web-refresh-token", user_id: "7", key: "collect-key" });
});

await test("new-api 原有 Token 采集保持可用", async () => {
  const calls = await collect({ access_token: "newapi-access-token", user: '{"id":9}' });
  assert.equal(calls[0].body.access_token, "newapi-access-token");
  assert.equal(calls[0].body.user_id, "9");
});

await test("未登录时不发送采集请求", async () => assert.equal((await collect({})).length, 0));

await test("采集密钥中的引号不会破坏书签脚本", async () => {
  const key = 'key";globalThis.injected=true;//';
  const calls = await collect({ auth_token: "web-access-token" }, key);
  assert.equal(calls[0].body.key, key);
});

await test("JSON 导入导出保留刷新 Token，缺少 user_id 的账号仍可导入", () => {
  const sites = [{ id: "sub", type: "sub2api" }];
  const input = [{ name: "demo", provider: "sub", access_token: "web-token", refresh_token: "refresh-token" }];
  const { buckets } = classifyJsonAccounts(input, sites);
  assert.equal(buckets.site.sub[0].refresh_token, "refresh-token");
  assert.equal(buckets.site.sub[0].user_id, "");
  const output = JSON.parse(serializeAccountsToJson(buckets, sites));
  assert.equal(output[0].refresh_token, "refresh-token");
  assert.equal(output[0].provider, "sub");
});

await test("四类账号的独立签到时间都能通过 JSON 导入导出", () => {
  const sites = [{ id: "sub", type: "sub2api" }];
  const input = [
    { name: "token", access_token: "token-value", user_id: "", provider: "anyrouter", checkin_time: "01:05" },
    { name: "cookie", cookies: { session: "session-value" }, api_user: "2", checkin_time: "02:10" },
    { name: "login", username: "login-user", password: "password", checkin_time: "03:15" },
    { name: "site", provider: "sub", access_token: "site-token", user_id: "", checkin_time: "04:20" },
  ];
  const { buckets } = classifyJsonAccounts(input, sites);
  assert.equal(buckets.token[0].checkin_time, "01:05");
  assert.equal(buckets.cookie[0].checkin_time, "02:10");
  assert.equal(buckets.login[0].checkin_time, "03:15");
  assert.equal(buckets.site.sub[0].checkin_time, "04:20");
  assert.deepEqual(JSON.parse(serializeAccountsToJson(buckets, sites)), input);
});

await test("分批自动签到状态不会把未到时间的账号误报为整轮已完成", () => {
  const state = { trigger: "auto", finished_at: "2026-12-02 09:00:00", done: 5, total: 8 };
  assert.equal(finishedSummary(state), "本批完成于 2026-12-02 09:00:00（已处理 5/8 个账号）");
  assert.equal(finishedSummary({ ...state, done: 8 }), "完成于 2026-12-02 09:00:00（自动触发）");
});

await test("Sub2API 和 ChatflowsAI 只填写账号密码也会按站点账号导入导出", () => {
  const sites = [
    { id: "linxi", type: "sub2api" },
    { id: "chatflows", type: "chatflows" },
  ];
  const input = [
    { name: "linxi-user", provider: "linxi", access_token: "", refresh_token: "", username: "linxi@example.com", password: "linxi-password" },
    { name: "chatflows-user", provider: "chatflows", access_token: "", username: "chatflows@example.com", password: "chatflows-password" },
  ];
  const { buckets } = classifyJsonAccounts(input, sites);
  assert.equal(buckets.login.length, 0);
  assert.equal(buckets.site.linxi[0].username, "linxi@example.com");
  assert.equal(buckets.site.chatflows[0].password, "chatflows-password");
  const exported = JSON.parse(serializeAccountsToJson(buckets, sites));
  assert.equal(exported.length, 2);
  assert.equal(exported[0].provider, "linxi");
  assert.equal(exported[0].username, "linxi@example.com");
  assert.equal(exported[1].provider, "chatflows");
  assert.equal(exported[1].password, "chatflows-password");
  assert.equal(exported[0].auth_mode, "password");
  assert.equal(exported[1].auth_mode, "password");
});

await test("浏览器签到使用 JSON 验证码，并区分新签、已签和错误", async () => {
  const site = { id: "sub", type: "sub2api", sign_in_path: "/api/v1/check-in" };
  const accounts = ["demo", "already", 'quote\"</script>'].map((name) => ({ name, access_token: "web-" + name, user_id: "" }));
  const script = buildSiteScript(site, accounts, { enabled: true, site_key: "site-key" });
  const calls = [], logs = [];
  let callback;
  const turnstile = {
    render(_box, options) { callback = options.callback; queueMicrotask(() => callback("challenge-token")); return 1; },
    reset() { queueMicrotask(() => callback("challenge-token")); }, remove() {},
  };
  await vm.runInNewContext(script, {
    window: { turnstile }, turnstile,
    document: { getElementById: () => null, createElement: () => ({ style: {}, remove() {} }), body: { appendChild() {} } },
    setTimeout() {}, console: { log: (...args) => logs.push(args.join(" ")), warn: (...args) => logs.push(args.join(" ")), error: (...args) => logs.push(args.join(" ")) },
    fetch: async (url, init) => {
      calls.push({ url, init });
      const data = calls.length === 1 ? { code: 0, data: { reward_amount: 1 } } : calls.length === 2 ? { code: 0, data: { already_checked_in: true } } : { code: "DENIED", message: "denied" };
      return { ok: true, status: 200, json: async () => data };
    },
  });
  assert.equal(calls.length, 3);
  for (const call of calls) {
    assert.equal(call.url, "/api/v1/check-in");
    assert.equal(call.init.credentials, "omit");
    assert.equal(call.init.headers["Content-Type"], "application/json");
    assert.deepEqual(JSON.parse(call.init.body), { turnstile_token: "challenge-token" });
    assert.equal(call.init.headers["new-api-user"], undefined);
  }
  assert.ok(logs.some((line) => line.includes("新签 1 · 已签 1 · 失败 1")));
});

await test("ChatflowsAI 账号导入保留网页凭据并使用独立签到页", () => {
  const site = { id: "chatflows", type: "chatflows", domain: "https://ai.chatflowsai.com" };
  const { buckets } = classifyJsonAccounts([{ name: "demo", provider: "chatflows", access_token: "web-token", refresh_token: "refresh-token" }], [site]);
  assert.equal(buckets.site.chatflows[0].refresh_token, "refresh-token");
  assert.equal(buckets.site.chatflows[0].user_id, "");
  assert.equal(usesWebLogin(site), true);
  assert.equal(usesWebLogin({ type: "newapi" }), false);
  assert.equal(usesWebLogin(undefined), false);
  assert.equal(siteCheckinPage(site), "https://ai.chatflowsai.com/checkin/");
  assert.equal(siteCheckinPage({ domain: "https://sub.example/", type: "sub2api" }), "https://sub.example/check-in");
});

await test("SuperAPI 只填写续期 Cookie 也能导入站点账号", () => {
  const site = { id: "superapi", type: "newapi", auth_refresh_path: "/api/user/auth/refresh" };
  const { buckets } = classifyJsonAccounts([{ name: "demo", provider: "superapi", access_token: "", refresh_token: "refresh-cookie" }], [site]);
  assert.equal(buckets.cookie.length, 0);
  assert.equal(buckets.site.superapi.length, 1);
  assert.equal(buckets.site.superapi[0].refresh_token, "refresh-cookie");
  assert.equal(usesWebLogin(site), true);
  const exported = JSON.parse(serializeAccountsToJson(buckets, [site]));
  assert.equal(exported[0].provider, "superapi");
  assert.equal(exported[0].access_token, "");
  assert.equal(exported[0].refresh_token, "refresh-cookie");
});

await test("FreeGG Cookie 账号支持空 JWT 导入、导出且归属站点", () => {
  const site = { id: "freegg", type: "newapi", domain: "https://freegg.app", checkin_page_path: "/profile", auth_login_path: "", auth_refresh_path: "/api/user/auth/refresh" };
  const input = [{ name: "demo", provider: "freegg", access_token: "", user_id: "", refresh_token: "refresh-cookie" }];
  const { buckets } = classifyJsonAccounts(input, [site]);
  assert.equal(buckets.cookie.length, 0);
  assert.deepEqual(buckets.site.freegg[0], { name: "demo", access_token: "", user_id: "", refresh_token: "refresh-cookie" });
  assert.equal(usesWebLogin(site), true);
  assert.equal(isFreeggSite(site), true);
  assert.equal(siteCheckinPage(site), "https://freegg.app/profile");
  assert.deepEqual(JSON.parse(serializeAccountsToJson(buckets, [site])), [input[0]]);
});

await test("MengMa AI 站点使用自定义签到页且仍按 Sub2API 网页账号处理", () => {
  const site = { id: "mengmaai", type: "sub2api", domain: "https://mengmaai.pro", checkin_page_path: "/checkin" };
  assert.equal(isMengmaSite(site), true);
  assert.equal(usesWebLogin(site), true);
  assert.equal(siteCheckinPage(site), "https://mengmaai.pro/checkin");
  assert.equal(isMengmaSite({ domain: "https://example.com" }), false);
});

await test("SuperAPI 账号密码方式仍按站点账号导入和导出", () => {
  const site = { id: "superapi", type: "newapi", auth_refresh_path: "/api/user/auth/refresh" };
  const input = { name: "demo@example.com", provider: "superapi", access_token: "", user_id: "", auth_mode: "password", username: "demo@example.com", password: "secret" };
  const { buckets } = classifyJsonAccounts([input], [site]);
  assert.equal(buckets.login.length, 0);
  const account = { ...input };
  delete account.provider;
  assert.deepEqual(buckets.site.superapi[0], account);
  assert.deepEqual(JSON.parse(serializeAccountsToJson(buckets, [site]))[0], { ...input, provider: "superapi" });
  const inferred = classifyJsonAccounts([{ name: "demo", provider: "superapi", username: "demo", password: "secret" }], [site]);
  assert.equal(inferred.buckets.site.superapi[0].auth_mode, "password");
});

await test("New API nap_ 个人令牌与 Cookie 中的网页登录 Token 分开标识", () => {
  const site = { id: "wzw", type: "newapi" };
  const input = [
    { name: "browser-session", provider: "wzw", access_token: "jwt-from-browser-cookie", user_id: "12" },
    { name: "new-api-pat", provider: "wzw", access_token: "nap_personal-token", user_id: "" },
  ];
  const { buckets } = classifyJsonAccounts(input, [site]);
  assert.equal(buckets.site.wzw[0].auth_mode, undefined);
  assert.equal(buckets.site.wzw[1].auth_mode, "personal_token");
  assert.deepEqual(JSON.parse(serializeAccountsToJson(buckets, [site])), input.map((row, i) => ({
    ...row, ...(i === 1 ? { auth_mode: "personal_token" } : {}),
  })));
});

console.log(`\n${passed} 项通过${process.exitCode ? "，有失败" : ""}`);
