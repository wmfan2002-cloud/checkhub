/**
 * 站点域名规范化的离线测试（frontend/src/features/sites/site-domain.ts）。
 *   node tests/test_site_domain.mjs
 *
 * 存在的理由：站点管理页原来在提交前把协议头删掉，而后端 save_sites 要求必须带
 * http(s)://，于是「添加站点」不管怎么填都报「域名要带 http(s)://：api.xxx.com/」，
 * 整个功能是坏的。这里把规范化规则钉死。
 */

import assert from "node:assert/strict";

const { normalizeSiteDomain, siteIdFromDomain } = await import(
  new URL("../frontend/src/features/sites/site-domain.ts", import.meta.url).href
);

let passed = 0;
function test(name, body) {
  try {
    body();
    passed++;
    console.log("  ✓ " + name);
  } catch (e) {
    console.error("  ✗ " + name + "\n    " + e.message);
    process.exitCode = 1;
  }
}

console.log("域名规范化");
test("裸域名补上 https://（用户实际踩到的那条输入）", () => {
  assert.equal(normalizeSiteDomain("api.justwoker.icu/"), "https://api.justwoker.icu");
  assert.equal(normalizeSiteDomain("api.example.com"), "https://api.example.com");
});

test("已经带协议的原样保留，不再被删掉", () => {
  assert.equal(normalizeSiteDomain("https://gorouter.app"), "https://gorouter.app");
  assert.equal(normalizeSiteDomain("http://192.168.1.9:3000"), "http://192.168.1.9:3000");
});

test("协议头大小写归一（后端 startswith('http') 大小写敏感）", () => {
  assert.equal(normalizeSiteDomain("HTTPS://X.com"), "https://X.com");
  assert.equal(normalizeSiteDomain("Http://x.com"), "http://x.com");
});

test("末尾斜杠全部去掉（否则拼出 //api/status）", () => {
  assert.equal(normalizeSiteDomain("https://a.com///"), "https://a.com");
  assert.equal(normalizeSiteDomain("a.com/"), "https://a.com");
});

test("前后空白不影响结果", () => {
  assert.equal(normalizeSiteDomain("  api.example.com/  "), "https://api.example.com");
});

test("子路径保留（少数站点不在根路径）", () => {
  assert.equal(normalizeSiteDomain("example.com/newapi/"), "https://example.com/newapi");
});

test("空输入返回空串，交给调用方提示必填", () => {
  assert.equal(normalizeSiteDomain(""), "");
  assert.equal(normalizeSiteDomain("   "), "");
});

console.log("站点 id 推导");
test("取主机名第一段并去掉非法字符", () => {
  assert.equal(siteIdFromDomain("api.justwoker.icu/"), "api");
  assert.equal(siteIdFromDomain("https://gorouter.app"), "gorouter");
  assert.equal(siteIdFromDomain("TaBiToken.com"), "tabitoken");
});

test("带端口或路径也不会把它们带进 id", () => {
  assert.equal(siteIdFromDomain("http://192.168.1.9:3000/newapi"), "192");
  assert.equal(siteIdFromDomain("my_site.example.com"), "mysite");
});

test("id 只含后端允许的字符（字母数字与连字符）", () => {
  for (const input of ["api.justwoker.icu/", "https://a-b.c.com", "x_y.z.com", "TaBiToken.com"]) {
    assert.match(siteIdFromDomain(input), /^[a-z0-9-]*$/, `${input} 推出的 id 含非法字符`);
  }
});

console.log(`\n${passed} 项通过${process.exitCode ? "，有失败" : ""}`);
