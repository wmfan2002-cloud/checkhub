/**
 * react-query 的 queryKey ↔ queryFn 一致性检查。
 *
 * react-query 只按 key 认缓存，不管数据是谁写进去的。所以同一个 key 配上两个返回不同
 * 形状的 queryFn，就是一颗定时炸弹：谁先挂载谁定形状，另一边读到错的类型。
 * 站点账号映射真的踩过——站点页用同一个 key 存计数、其余页面存账号数组，导致
 * 「点 tab 时好时坏、刷新就恢复」的 `forEach is not a function` 与 React #31。
 *
 * 这里的规则很简单：**同一个 queryKey 字面量只允许对应一个 queryFn 写法**。多个页面
 * 要共享同一份数据就复用同一个 fetcher；要换形状就换 key（上游站点页最终改用独立的
 * ["sites","manage"]、账号数由后端 with_counts=1 顺带返回，就是这么解的）。
 *   node tests/test_query_keys.mjs
 */

import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";

const ROOT = new URL("../frontend/src/", import.meta.url).pathname;

function walk(dir) {
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) return walk(full);
    return /\.tsx?$/.test(entry) ? [full] : [];
  });
}

/** 从 `queryFn:` 起，按括号深度扫到本层的下一个 `,` 或对象结尾，取出 queryFn 的完整文本 */
function readValue(source, from) {
  let i = from;
  let depth = 0;
  let out = "";
  while (i < source.length) {
    const c = source[i];
    if ("([{".includes(c)) depth++;
    else if (")]}".includes(c)) {
      if (depth === 0) break; // 对象字面量结束
      depth--;
    } else if (c === "," && depth === 0) break;
    out += c;
    i++;
  }
  return out.replace(/\s+/g, " ").trim();
}

/** 抓 useQuery({ queryKey: <key>, queryFn: <fn> ...}) 里的 key 与 fn 文本 */
function extractPairs(source, file) {
  const out = [];
  for (const m of source.matchAll(/queryKey:\s*(\[[^\]]*\]|[A-Za-z_$][\w$.]*(?:\([^)]*\))?)/g)) {
    // queryFn 必须在同一个对象字面量里：只在 key 之后、下一个 queryKey 之前找
    const after = source.slice(m.index + m[0].length);
    const nextKey = after.search(/queryKey:/);
    const window = nextKey === -1 ? after : after.slice(0, nextKey);
    const fnAt = window.search(/queryFn:\s*/);
    if (fnAt === -1) continue;
    const fn = readValue(window, fnAt + window.slice(fnAt).match(/queryFn:\s*/)[0].length);
    out.push({ key: m[1].replace(/\s+/g, " ").trim(), fn, file: file.slice(ROOT.length) });
  }
  return out;
}

const pairs = walk(ROOT).flatMap((f) => extractPairs(readFileSync(f, "utf8"), f));

const byKey = new Map();
for (const p of pairs) {
  if (!byKey.has(p.key)) byKey.set(p.key, []);
  byKey.get(p.key).push(p);
}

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

console.log(`queryKey 一致性（扫到 ${pairs.length} 个 useQuery 调用点，${byKey.size} 个不同的 key）`);

test("同一个 queryKey 不会对应多种 queryFn", () => {
  const conflicts = [];
  for (const [key, list] of byKey) {
    const fns = new Set(list.map((p) => p.fn));
    if (fns.size > 1) {
      conflicts.push(`${key}\n      ${[...fns].map((f, i) => `${i + 1}) ${f}  ← ${list.find((p) => p.fn === f).file}`).join("\n      ")}`);
    }
  }
  assert.equal(
    conflicts.length,
    0,
    `以下 queryKey 被不同的 queryFn 共用，缓存形状会互相污染（改成共享 hook）：\n    ${conflicts.join("\n    ")}`,
  );
});

console.log(`\n${passed} 项通过${process.exitCode ? "，有失败" : ""}`);
