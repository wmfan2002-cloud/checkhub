/**
 * 服务端「最新余额快照」（frontend/src/features/accounts/latest-balances.ts）的离线测试。
 *
 * 存在理由：打开账号页时会把服务端保存的「上次成功查询结果」铺进表格。铺错的表现很隐蔽 ——
 * 不报错，只是数字不对：
 *   - 已删账号的余额被算进总余额（旧实现直接 Object.values(balances)）；
 *   - 本次刚查的实时值被服务端旧快照盖掉；
 *   - 昨天的 used 减今天的基线，今日用量显示成 $0.00 或负数。
 *   node tests/test_latest_balances.mjs
 */

import assert from "node:assert/strict";

const { latestSavedAt, mergeBalances, sameLocalDay, seedBalances, todayUsedFrom } = await import(
  new URL("../frontend/src/features/accounts/latest-balances.ts", import.meta.url).href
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

/** 后端 latest_balances.json 的真实形状：{saved_at, balances: {"站点:账号": 条目}} */
const latest = (balances, savedAt = 1_700_000_000_000) => ({ saved_at: savedAt, balances });

const entry = (name, provider, quota, used, savedAt = 1_700_000_000_000) => ({
  name,
  provider,
  success: true,
  quota,
  used,
  username: "",
  saved_at: savedAt,
});

const session = (balances, savedAtByKey = {}) => ({ balances, savedAtByKey });
const ok = (name, quota, used) => ({ name, success: true, quota, used, username: "" });

/** 本地时间的某一天中午 12 点，避开时区/夏令时边界 */
const noon = (y, m, d) => new Date(y, m - 1, d, 12, 0, 0).getTime();

console.log("最新余额快照");

test("只铺当前账号列表里的条目（已删账号的残留不算进总余额）", () => {
  const got = seedBalances(
    latest({
      "agentrouter:a": entry("a", "agentrouter", 12.5, 3.25),
      "agentrouter:deleted": entry("deleted", "agentrouter", 999, 0),
    }),
    new Set(["agentrouter:a"]),
  );
  assert.deepEqual(Object.keys(got.balances), ["agentrouter:a"]);
  assert.equal(got.balances["agentrouter:a"].quota, 12.5);
});

test("合并后仍只保留当前账号（两条来源的残留都过滤掉）", () => {
  const keys = new Set(["agentrouter:a"]);
  const merged = mergeBalances(
    session({ "agentrouter:old": ok("old", 1, 0) }, { "agentrouter:old": noon(2026, 11, 5) }),
    seedBalances(latest({ "agentrouter:gone": entry("gone", "agentrouter", 2, 0) }), keys),
    keys,
  );
  assert.deepEqual(Object.keys(merged.balances), []);
  assert.deepEqual(Object.keys(merged.savedAtByKey), []);
});

test("条目形状不对（quota/used 不是数字）时跳过，不让 NaN 污染合计", () => {
  const got = seedBalances(
    latest({ "agentrouter:a": { ...entry("a", "agentrouter", 1, 1), quota: "12.5" } }),
    new Set(["agentrouter:a"]),
  );
  assert.deepEqual(got.balances, {});
});

test("没有快照 / 空快照时返回空结果", () => {
  assert.deepEqual(seedBalances(undefined, new Set(["x:1"])), { balances: {}, savedAtByKey: {}, savedAt: null });
  assert.deepEqual(seedBalances(latest({}), new Set(["x:1"])), { balances: {}, savedAtByKey: {}, savedAt: null });
});

test("savedAt 取铺进来的条目里最新的那个", () => {
  const got = seedBalances(
    latest({
      "a:1": entry("1", "a", 1, 0, 1_700_000_000_000),
      "a:2": entry("2", "a", 1, 0, 1_700_000_500_000),
      "a:3": entry("3", "a", 1, 0, 1_600_000_000_000),
    }),
    new Set(["a:1", "a:2"]),
  );
  assert.equal(got.savedAt, 1_700_000_500_000, "被过滤掉的条目时间不能算进来");
});

test("本次会话刚查过的结果优先，不被服务端旧快照覆盖", () => {
  const keys = new Set(["agentrouter:a"]);
  const merged = mergeBalances(
    session({ "agentrouter:a": ok("a", 99, 1) }, { "agentrouter:a": noon(2026, 11, 5) }),
    seedBalances(latest({ "agentrouter:a": entry("a", "agentrouter", 1, 0) }), keys),
    keys,
  );
  assert.equal(merged.balances["agentrouter:a"].quota, 99);
  assert.equal(merged.savedAtByKey["agentrouter:a"], noon(2026, 11, 5), "时间也要跟着用会话里的");
});

test("本次没查过的账号才从快照补上", () => {
  const keys = new Set(["agentrouter:a", "agentrouter:b"]);
  const merged = mergeBalances(
    session({ "agentrouter:a": ok("a", 99, 1) }, { "agentrouter:a": noon(2026, 11, 5) }),
    seedBalances(latest({ "agentrouter:b": entry("b", "agentrouter", 5, 2, noon(2026, 11, 4)) }), keys),
    keys,
  );
  assert.equal(merged.balances["agentrouter:a"].quota, 99);
  assert.equal(merged.balances["agentrouter:b"].quota, 5);
  assert.equal(merged.savedAtByKey["agentrouter:b"], noon(2026, 11, 4));
});

test("latestSavedAt 取所有条目里最新的时间，空集合返回 null", () => {
  assert.equal(latestSavedAt({ balances: {}, savedAtByKey: {} }), null);
  assert.equal(
    latestSavedAt({ balances: {}, savedAtByKey: { a: 1000, b: 3000, c: 2000 } }),
    3000,
  );
});

test("sameLocalDay 按本地日期比较", () => {
  assert.equal(sameLocalDay(noon(2026, 11, 5), "2026-11-05"), true);
  assert.equal(sameLocalDay(noon(2026, 11, 5), "2026-11-04"), false);
  assert.equal(sameLocalDay(noon(2026, 11, 5), undefined), false);
});

test("昨天的读数不算今日用量（会显示 -- 而不是假的 $0.00）", () => {
  const timed = session({ "a:1": ok("1", 10, 500) }, { "a:1": noon(2026, 11, 4) });
  const baseline = { date: "2026-11-05", baseline: { "a:1": 480 } };
  assert.equal(
    todayUsedFrom(timed, "a:1", baseline),
    null,
    "昨天查的 used 减今天的基线，算出来的是跨天差值，不是今日用量",
  );
});

test("今天的读数照常算今日用量", () => {
  const timed = session({ "a:1": ok("1", 10, 500) }, { "a:1": noon(2026, 11, 5) });
  const baseline = { date: "2026-11-05", baseline: { "a:1": 480 } };
  assert.equal(todayUsedFrom(timed, "a:1", baseline), 20);
});

test("没有基线或没有该账号时返回 null", () => {
  const timed = session({ "a:1": ok("1", 10, 500) }, { "a:1": noon(2026, 11, 5) });
  assert.equal(todayUsedFrom(timed, "a:1", undefined), null);
  assert.equal(todayUsedFrom(timed, "a:1", { date: "2026-11-05", baseline: {} }), null);
  assert.equal(todayUsedFrom(timed, "nope", { date: "2026-11-05", baseline: { nope: 1 } }), null);
});

console.log(`\n${passed} 项通过${process.exitCode ? "，有失败" : ""}`);
