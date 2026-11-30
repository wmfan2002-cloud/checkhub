/** 执行用于网页和 agent 的服务器脚本模板，验证签到协议。 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const template = readFileSync(new URL("../templates/site_checkin.js", import.meta.url), "utf8");
let passed = 0;
for (const type of ["newapi", "sub2api"]) {
  const calls = [], logs = [];
  let callback;
  const turnstile = {
    render(_box, options) { callback = options.callback; queueMicrotask(() => callback("verified")); return 1; },
    reset() { queueMicrotask(() => callback("verified")); }, remove() {},
  };
  const config = { type, path: "/custom/check-in", api_user_key: "custom-user", site_key: "dynamic-key", accounts: [{ name: 'quote"</script>', access_token: "fake-token", user_id: "7" }] };
  await vm.runInNewContext(template.replace("__NEWAPI_CHECKIN_CONFIG__", JSON.stringify(config)), {
    window: { turnstile }, turnstile, setTimeout() {},
    document: { createElement: () => ({ style: {}, remove() {} }), body: { appendChild() {} } },
    console: { log: (...args) => logs.push(args.join(" ")), warn() {}, error() {} },
    fetch: async (url, options) => { calls.push({ url, options }); return { ok: true, status: 200, json: async () => type === "sub2api" ? { code: 0, data: {} } : { success: true } }; },
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].options.credentials, "omit");
  assert.equal(calls[0].options.headers.Authorization, "Bearer fake-token");
  if (type === "sub2api") {
    assert.equal(calls[0].url, "/custom/check-in");
    assert.deepEqual(JSON.parse(calls[0].options.body), { turnstile_token: "verified" });
  } else {
    assert.equal(calls[0].url, "/custom/check-in?turnstile=verified");
    assert.equal(calls[0].options.headers["custom-user"], "7");
  }
  assert.ok(logs.some((line) => line.includes("新签 1 · 已签 0 · 失败 0")));
  passed++;
}
{
  const calls = [], logs = [], reads = new Map();
  const config = {
    type: "chatflows", path: "/api/checkin", site_key: "",
    accounts: ["new", "done", "race", "error"].map((name) => ({ name, access_token: "web-" + name, user_id: "" })),
  };
  await vm.runInNewContext(template.replace("__NEWAPI_CHECKIN_CONFIG__", JSON.stringify(config)), {
    console: { log: (...args) => logs.push(args.join(" ")), error: (...args) => logs.push(args.join(" ")) },
    fetch: async (url, options) => {
      calls.push({ url, options });
      const name = options.headers.Authorization.replace("Bearer web-", "");
      if (options.method !== "POST") {
        const count = (reads.get(name) ?? 0) + 1;
        reads.set(name, count);
        return { ok: true, status: 200, json: async () => ({ code: 0, data: { can_checkin: name !== "done" && !(name === "race" && count > 1) } }) };
      }
      return name === "new"
        ? { ok: true, status: 200, json: async () => ({ code: 0, data: { amount: 50 } }) }
        : name === "race"
        ? { ok: false, status: 409, json: async () => ({ code: 409, message: "本轮已签到" }) }
        : { ok: false, status: 500, json: async () => ({ code: 500, message: "failed" }) };
    },
  });
  const posts = calls.filter((c) => c.options.method === "POST");
  assert.equal(posts.length, 3);
  assert.equal(posts.filter((c) => c.options.headers.Authorization.endsWith("done")).length, 0);
  assert.ok(posts.every((c) => c.url === "/api/checkin" && c.options.body === undefined));
  assert.ok(calls.every((c) => c.options.credentials === "omit" && c.options.headers["new-api-user"] === undefined));
  assert.ok(logs.some((line) => line.includes("新签 1 · 已签 2 · 失败 1")));
  passed++;
}
{
  const calls = [], logs = [];
  const config = { type: "newapi", path: "/api/user/checkin", api_user_key: "", turnstile_enabled: false, site_key: "", accounts: [{ name: "jwt", access_token: "fresh-jwt", user_id: "" }] };
  await vm.runInNewContext(template.replace("__NEWAPI_CHECKIN_CONFIG__", JSON.stringify(config)), {
    window: {},
    document: { createElement: () => ({ style: {}, remove() {} }), body: { appendChild() {} } },
    console: { log: (...args) => logs.push(args.join(" ")), warn() {}, error: (...args) => logs.push(args.join(" ")) },
    fetch: async (url, options) => { calls.push({ url, options }); return { ok: true, status: 200, json: async () => ({ success: true }) }; },
  });
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, "/api/user/checkin");
  assert.equal(calls[0].options.headers.Authorization, "Bearer fresh-jwt");
  assert.equal(calls[0].options.headers[""], undefined);
  assert.ok(logs.some((line) => line.includes("新签 1 · 已签 0 · 失败 0")));
  passed++;
}
console.log(`${passed} 项通过`);
