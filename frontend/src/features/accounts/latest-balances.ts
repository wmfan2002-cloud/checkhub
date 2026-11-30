/**
 * 服务端「最新余额快照」（GET /api/balances/latest）到页面状态的纯转换层。
 *
 * 账号页的余额有两条来源：
 *   - 本次会话里点「查询余额」拿到的实时结果（内存 state，最可信）；
 *   - 服务端保存的上一次成功查询结果（关浏览器/隔天/换设备后打开页面时铺底）。
 *
 * 合并时有三件事必须做对，所以单独抽成纯函数并用离线测试钉住：
 *   1. **只认当前还存在的账号** —— 账号删掉、站点移除后，服务端文件里的残留条目
 *      不能再被算进「总余额」（旧实现直接 Object.values(balances)，会悄悄多算）；
 *   2. 本次会话刚查过的结果**优先**，不被服务端的旧快照盖掉；
 *   3. 每个条目带上自己的查询时间，过期的读数不能参与「今日用量」计算
 *      （昨天的 used 减今天的基线会算出一个假数字）。
 */

import type { LatestBalances, QueryResult, UsageBaseline } from "@/types";

/** 带查询时间的余额集合：key 是 `provider:账号名`，与今日用量基线同口径 */
export interface TimedBalances {
  balances: Record<string, QueryResult>;
  /** key → 该条目最后一次查询成功的时间（毫秒） */
  savedAtByKey: Record<string, number>;
}

export interface SeededBalances extends TimedBalances {
  /** 铺进来的条目里最新的查询时间（毫秒）；一条都没有时为 null */
  savedAt: number | null;
}

export const emptyTimedBalances: TimedBalances = { balances: {}, savedAtByKey: {} };

/**
 * 从服务端快照里取出属于 `validKeys` 的条目。
 *
 * `validKeys` 是当前账号列表对应的 key 集合，由调用方按 rows 拼出来。
 * 服务端不知道账号有没有被删，所以过滤必须在前端做。
 */
export function seedBalances(latest: LatestBalances | undefined, validKeys: ReadonlySet<string>): SeededBalances {
  const balances: Record<string, QueryResult> = {};
  const savedAtByKey: Record<string, number> = {};
  let savedAt: number | null = null;
  for (const [key, entry] of Object.entries(latest?.balances ?? {})) {
    if (!validKeys.has(key)) continue;
    if (typeof entry.quota !== "number" || typeof entry.used !== "number") continue;
    balances[key] = {
      name: entry.name,
      success: true,
      quota: entry.quota,
      used: entry.used,
      username: entry.username ?? "",
    };
    if (typeof entry.saved_at === "number" && Number.isFinite(entry.saved_at)) {
      savedAtByKey[key] = entry.saved_at;
      savedAt = savedAt === null ? entry.saved_at : Math.max(savedAt, entry.saved_at);
    }
  }
  return { balances, savedAtByKey, savedAt };
}

/**
 * 按当前账号列表合并两个来源：本次会话的结果优先，服务端快照只补空缺。
 *
 * 结果里只包含 `validKeys` 中的账号 —— 已删除账号的余额不会再被算进总余额。
 */
export function mergeBalances(
  session: TimedBalances,
  seeded: SeededBalances,
  validKeys: ReadonlySet<string>,
): TimedBalances {
  const balances: Record<string, QueryResult> = {};
  const savedAtByKey: Record<string, number> = {};
  for (const key of validKeys) {
    const result = session.balances[key] ?? seeded.balances[key];
    if (!result) continue;
    balances[key] = result;
    const at = session.savedAtByKey[key] ?? seeded.savedAtByKey[key];
    if (at !== undefined) savedAtByKey[key] = at;
  }
  return { balances, savedAtByKey };
}

/** 展示数据里最新的查询时间；没有任何带时间的条目时返回 null */
export function latestSavedAt(timed: TimedBalances): number | null {
  const times = Object.values(timed.savedAtByKey);
  return times.length > 0 ? Math.max(...times) : null;
}

/** 毫秒时间戳是否落在 `YYYY-MM-DD` 这个本地日期里（后端快照也按本地时间切日期） */
export function sameLocalDay(ms: number, date: string | undefined): boolean {
  if (!date) return false;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return false;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` === date;
}

/**
 * 拿一条余额读数算「今日用量」时，还要确认它是**今天的**读数。
 *
 * 今日用量 = 当前 used − 今天第一次记录到的 used。用它减今天的基线要求分子也是今天的：
 * 昨天查的 used 可能比今天的基线还小（签到加额度、跨天重置都会），减出来是负的，
 * 页面会显示 $0.00 —— 那不是「今天没消耗」，而是「测不出来」，应当显示 "--"。
 *
 * 没有查询时间的条目（外来数据）一律按「不知道是哪天的」处理。
 */
export function todayUsedFrom(
  timed: TimedBalances,
  key: string,
  baseline: UsageBaseline | undefined,
): number | null {
  const savedAt = timed.savedAtByKey[key];
  if (savedAt === undefined || !sameLocalDay(savedAt, baseline?.date)) return null;
  const result = timed.balances[key];
  const used0 = baseline?.baseline[key];
  if (!result || !result.success || used0 === undefined) return null;
  // 口径同 account-format.ts 的 computeTodayUsed：这里内联一份，是因为本模块要被
  // 离线测试用 node 直接 import（Node 不认 @/ 别名），不能再引别的 .ts
  const diff = result.used - used0;
  return diff > 0 ? Math.round(diff * 100) / 100 : 0;
}
