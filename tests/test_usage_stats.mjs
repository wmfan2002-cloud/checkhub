/**
 * 新前端纯计算层（frontend/src/features/usage/usage-stats.ts）的离线测试。
 *
 * 直接 import .ts —— Node 22.6+ 的类型擦除能跑，模块里只有 `import type`，
 * 路径别名 @/types 会被整条擦掉，所以不需要 tsc / vite 参与。
 *   node tests/test_usage_stats.mjs
 *
 * 存在的理由：余额口径曾经写成 `quota - used`，把「剩余额度」减掉了「累计已用」，
 * 账号消耗越多总余额越离谱（实测 quota=-0.64 / used=3100.64 显示成 -3101.28）。
 * 这层是纯函数，没有任何测试兜着，所以错了很久没人发现。
 */

import assert from "node:assert/strict";

const { computeUsageStats, computeDailyGains, healthLevel, periodOverPeriod } = await import(
  new URL("../frontend/src/features/usage/usage-stats.ts", import.meta.url).href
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

/** 后端 daily_usage.json 的真实形状：{日期: {"站点:账号": {used, quota, used0}}} */
const history = (days) => ({ history: days });

console.log("余额口径");
test("余额取 quota 本身，不减 used（线上真实数据回归）", () => {
  // 这条就是线上那个账号：余额 -0.64、累计已用 3100.64。
  // 减法版本会算出 -3101.28，与「查询余额」页显示的 -0.64 自相矛盾。
  const stats = computeUsageStats(history({
    "2026-08-26": { "anyrouter:any": { used: 3100.64, quota: -0.64, used0: 3100.64 } },
  }));
  assert.equal(stats.days[0].balance, -0.64);
  assert.equal(stats.accounts[0].balance, -0.64);
  assert.equal(stats.providers[0].balance, -0.64);
});

test("多账号余额是各自 quota 的和", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": {
      "anyrouter:a": { used: 100, quota: 5.5, used0: 100 },
      "tabitoken:b": { used: 20, quota: 4.5, used0: 20 },
    },
  }));
  assert.equal(stats.days[0].balance, 10);
});

test("同站点多账号在 providers 里合并", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": {
      "anyrouter:a": { used: 0, quota: 3, used0: 0 },
      "anyrouter:b": { used: 0, quota: 4, used0: 0 },
    },
  }));
  assert.equal(stats.providers.length, 1);
  assert.equal(stats.providers[0].provider, "anyrouter");
  assert.equal(stats.providers[0].balance, 7);
});

console.log("每日消耗");
test("消耗 = used - used0，当天没动就是 0", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": { "anyrouter:any": { used: 3100.64, quota: -0.64, used0: 3100.64 } },
  }));
  assert.equal(stats.days[0].spend, 0);
});

test("消耗只取正值，快照回退不产生负消耗", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": { "anyrouter:any": { used: 90, quota: 10, used0: 100 } },
  }));
  assert.equal(stats.days[0].spend, 0);
});

test("消耗跨账号累加", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": {
      "anyrouter:a": { used: 12.5, quota: 1, used0: 10 },
      "anyrouter:b": { used: 8, quota: 1, used0: 5 },
    },
  }));
  assert.equal(stats.days[0].spend, 5.5);
});

console.log("签到/充值入账（Δquota + Δused，上游 9f140d7 的精确口径）");
test("入账 = 余额增量 + 消耗回补；纯消耗的一天不算入账", () => {
  const days = {
    "2026-08-24": { "anyrouter:a": { used: 10, quota: 5, used0: 10 } },
    // 签到 +5、当天花了 2 → 余额只涨 3，但真实入账是 5
    "2026-08-25": { "anyrouter:a": { used: 12, quota: 8, used0: 10 } },
    // 只花 3、余额掉 3 → 入账 0
    "2026-08-26": { "anyrouter:a": { used: 15, quota: 5, used0: 12 } },
  };
  const gains = computeDailyGains(days, Object.keys(days).sort());
  assert.equal(gains.get("2026-08-24"), 0, "首日没有前一日可比，不算入账");
  assert.equal(gains.get("2026-08-25"), 5);
  assert.equal(gains.get("2026-08-26"), 0, "纯消耗不是入账");
  const stat = computeUsageStats(history(days)).accounts[0];
  assert.deepEqual([...stat.signedDays], ["2026-08-25"]);
  assert.equal(stat.lastDelta, -3, "lastDelta 是余额变动，与入账分开");
});

test("账号中途断档时不把新基线算成收益", () => {
  const days = {
    "2026-08-24": { "anyrouter:a": { used: 10, quota: 5, used0: 10 } },
    "2026-08-25": {},
    "2026-08-26": { "anyrouter:a": { used: 12, quota: 50, used0: 12 } },
  };
  // computeUsageStats 的按账号循环遇到缺失条目会重置 prevQuota，断档后不计增量
  assert.equal(computeUsageStats(history(days)).accounts[0].gain, 0);
});

console.log("健康度与推算");
test("余额耗尽判定用修正后的余额", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": { "anyrouter:any": { used: 3100.64, quota: -0.64, used0: 3100.64 } },
  }));
  assert.equal(healthLevel(stats.accounts[0]), "exhausted");
});

test("余额充足且有消耗记为正常", () => {
  const days = {};
  for (let d = 1; d <= 30; d++) {
    const date = `2026-08-${String(d).padStart(2, "0")}`;
    days[date] = { "anyrouter:a": { used: 100 + d, quota: 50, used0: 100 + d - 1 } };
  }
  const stat = computeUsageStats(history(days)).accounts[0];
  assert.equal(healthLevel(stat), "ok");
  assert.equal(stat.burnRate7, 1);
  assert.equal(stat.daysLeft, 50, "剩余天数 = 余额 / 近 7 日均耗");
});

test("没有消耗时不给出剩余天数（避免除零得 Infinity）", () => {
  const stats = computeUsageStats(history({
    "2026-08-26": { "anyrouter:a": { used: 10, quota: 20, used0: 10 } },
  }));
  assert.equal(stats.accounts[0].daysLeft, null);
});

test("空历史不抛异常", () => {
  const stats = computeUsageStats(history({}));
  assert.deepEqual(stats.days, []);
  assert.equal(stats.dateRange, null);
});

test("环比数据不足时返回 null", () => {
  assert.equal(periodOverPeriod([{ date: "d", balance: 0, spend: 1, gain: 0 }], 7), null);
});

console.log(`\n${passed} 项通过${process.exitCode ? "，有失败" : ""}`);
