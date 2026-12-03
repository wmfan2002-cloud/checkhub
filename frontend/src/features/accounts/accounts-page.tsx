import { useMemo, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Coins, Filter, Globe2, Layers, Loader2, Pencil, Plus, RefreshCw, Search, Sparkles, Trash2, Users } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Checkbox } from "@/components/ui/checkbox";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { EmptyState, ErrorState, LoadingState } from "@/shared/components/data-state";
import { KpiCard } from "@/shared/components/kpi-card";
import { SortableTableHead } from "@/shared/components/sortable-table-head";
import { useDebouncedValue } from "@/shared/hooks/use-debounced-value";
import { siteDotClass } from "@/shared/lib/site-color";
import { cn } from "@/shared/lib/cn";
import { parseAccountRef, type AccountRef } from "@/shared/lib/account-ref";
import type { QueryResult, QueryResultSuccess, SiteAccount } from "@/types";

import {
  fetchLatestBalances,
  fetchLoginAccounts,
  fetchSavedConfig,
  fetchSiteAccounts,
  fetchSites,
  fetchTokenAccounts,
  fetchUsageBaseline,
  forgetLatestBalances,
  queryCookieBalances,
  queryLoginBalances,
  querySiteBalances,
  queryTokenBalances,
  saveCookieAccounts,
  saveLoginAccounts,
  saveSiteAccounts,
  saveTokenAccounts,
} from "@/features/accounts/accounts-api";
import { classifyJsonAccounts, exampleAccountsJson, serializeAccountsToJson } from "@/features/accounts/account-json";
import { planDedupe, type DedupeBuckets } from "@/features/accounts/account-dedupe";
import { describeCacheAge, cookieExpiryInfo, formatMoney, maskToken, type CookieExpiryLevel } from "@/features/accounts/account-format";
import { latestSavedAt, mergeBalances, seedBalances, todayUsedFrom, type TimedBalances } from "@/features/accounts/latest-balances";
import { errorMessage } from "@/features/checkin/checkin-format";
import { usesWebLogin } from "@/features/sites/site-protocol";

const ALL_SITES = "__all__";

interface AccountRow {
  ref: string;
  /** 用量基线/余额结果共用的 key 前缀：token/cookie → "anyrouter"（后端 record_usage_results 的 provider），login → "agentrouter"，站点 → site.id */
  keyPrefix: string;
  providerId: string;
  providerLabel: string;
  kindLabel: string;
  name: string;
  identifier: string;
  checkinTime: string;
  customCheckinTime: boolean;
  tokenMask?: string;
  cookieExpiry?: { level: CookieExpiryLevel; label: string } | null;
}

const expiryTextClass: Record<CookieExpiryLevel, string> = {
  expired: "text-checkin-failed",
  critical: "text-checkin-failed",
  warning: "text-checkin-pending",
  ok: "text-checkin-done",
};

type Kind = "token" | "cookie" | "login" | "site";

interface FormState {
  kind: Kind;
  siteId: string;
  name: string;
  checkinTime: string;
  accessToken: string;
  refreshToken: string;
  userId: string;
  session: string;
  apiUser: string;
  username: string;
  password: string;
  authMode: "token" | "personal_token" | "cookie" | "password";
}

const emptyForm: FormState = {
  kind: "token",
  siteId: "",
  name: "",
  checkinTime: "",
  accessToken: "",
  refreshToken: "",
  userId: "",
  session: "",
  apiUser: "",
  username: "",
  password: "",
  authMode: "token",
};

export function AccountsPage() {
  const queryClient = useQueryClient();
  const [siteFilter, setSiteFilter] = useState(ALL_SITES);
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 250);
  const [mode, setMode] = useState<"visual" | "json">("visual");
  const [jsonText, setJsonText] = useState("");
  const [applyingJson, setApplyingJson] = useState(false);
  const [querying, setQuerying] = useState(false);
  const [sortBy, setSortBy] = useState<string | null>(null);
  const [sortOrder, setSortOrder] = useState<"asc" | "desc">("desc");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [typeFilter, setTypeFilter] = useState<string>("all");
  // 本次会话里查到的实时余额（含每条各自的查询时间）。服务端还存着「上次成功查询」的快照，
  // 打开页面时由下面的 latestQ 拉回来铺底 —— 关浏览器/隔天/换设备都不用重查。
  const [sessionBalances, setSessionBalances] = useState<TimedBalances>({ balances: {}, savedAtByKey: {} });
  const [form, setForm] = useState<FormState | null>(null);
  const [editingRef, setEditingRef] = useState<AccountRef | null>(null);

  const sitesQ = useQuery({ queryKey: ["accounts", "sites"], queryFn: fetchSites });
  const cookieQ = useQuery({ queryKey: ["accounts", "cookie"], queryFn: fetchSavedConfig });
  const tokenQ = useQuery({ queryKey: ["accounts", "token"], queryFn: fetchTokenAccounts });
  const loginQ = useQuery({ queryKey: ["accounts", "login"], queryFn: fetchLoginAccounts });
  // useMemo 稳定引用：data 未就绪时的兜底空数组若每次渲染都新建，下游 useMemo/useQuery 的
  // 结构化依赖会被判为「每次都变」，引发无意义的重算与请求重建
  const sites = useMemo(() => sitesQ.data ?? [], [sitesQ.data]);
  const siteAccountsQ = useQuery({
    queryKey: ["accounts", "site-accounts", sites.map((s) => s.id)] as const,
    queryFn: async () => {
      const entries = await Promise.all(sites.map(async (s) => [s.id, await fetchSiteAccounts(s.id)] as const));
      return Object.fromEntries(entries) as Record<string, SiteAccount[]>;
    },
    enabled: sitesQ.isSuccess && sites.length > 0,
  });
  const baselineQ = useQuery({ queryKey: ["accounts", "baseline"], queryFn: fetchUsageBaseline });
  // 服务端保存的「每个账号最后一次成功查到的余额」：页面打开即铺，不用把整轮查询重做一遍
  const latestQ = useQuery({ queryKey: ["accounts", "latest-balances"], queryFn: fetchLatestBalances });

  const buckets: DedupeBuckets = useMemo(
    () => ({
      token: tokenQ.data ?? [],
      cookie: cookieQ.data?.accounts ?? [],
      login: loginQ.data ?? [],
      site: Object.fromEntries(sites.map((s) => [s.id, siteAccountsQ.data?.[s.id] ?? []])),
    }),
    [tokenQ.data, cookieQ.data, loginQ.data, siteAccountsQ.data, sites],
  );

  const rows: AccountRow[] = useMemo(() => {
    const out: AccountRow[] = [];
    buckets.cookie.forEach((a, i) =>
      out.push({
        ref: `cookie:${i}`,
        keyPrefix: "anyrouter",
        providerId: "cookie",
        providerLabel: "AnyRouter · Cookie",
        kindLabel: "Cookie",
        name: a.name,
        identifier: a.api_user,
        checkinTime: a.checkin_time || "00:00",
        customCheckinTime: Boolean(a.checkin_time),
        cookieExpiry: cookieExpiryInfo(a.cookies?.session),
      }),
    );
    buckets.token.forEach((a, i) =>
      out.push({
        ref: `token:${i}`,
        keyPrefix: "anyrouter",
        providerId: "token",
        providerLabel: a.access_token.startsWith("nap_") ? "AnyRouter · New API 个人令牌" : "AnyRouter · Token",
        kindLabel: a.access_token.startsWith("nap_") ? "个人访问令牌" : "Token",
        name: a.name,
        identifier: a.user_id,
        checkinTime: a.checkin_time || "00:00",
        customCheckinTime: Boolean(a.checkin_time),
        tokenMask: maskToken(a.access_token),
      }),
    );
    buckets.login.forEach((a, i) =>
      out.push({
        ref: `login:${i}`,
        keyPrefix: "agentrouter",
        providerId: "agentrouter",
        providerLabel: "AgentRouter",
        kindLabel: "Login",
        name: a.name,
        identifier: a.username,
        checkinTime: a.checkin_time || "00:00",
        customCheckinTime: Boolean(a.checkin_time),
      }),
    );
    for (const s of sites) {
      for (const [i, a] of (buckets.site[s.id] ?? []).entries()) {
        out.push({
          ref: `site:${s.id}:${i}`,
          keyPrefix: s.id,
          providerId: s.id,
          providerLabel: s.label,
          kindLabel: a.access_token.startsWith("nap_")
            ? "个人访问令牌"
            : a.auth_mode === "cookie"
              ? "长期续期 Cookie"
              : a.auth_mode === "password"
                ? "账号密码"
                : a.access_token
                  ? "网页登录 Token"
                  : s.label,
          name: a.name,
          identifier: a.user_id || a.username || a.name,
          checkinTime: a.checkin_time || `${String(s.checkin_hour ?? 0).padStart(2, "0")}:00`,
          customCheckinTime: Boolean(a.checkin_time),
          tokenMask: maskToken(a.access_token),
        });
      }
    }
    return out;
  }, [buckets, sites]);

  /** 当前账号列表对应的余额 key 集合：服务端快照里已删账号的残留条目靠它过滤掉 */
  const balanceKeys = useMemo(() => new Set(rows.map((r) => `${r.keyPrefix}:${r.name}`)), [rows]);
  /** 本次会话结果优先，服务端快照补空缺；两者都只保留当前存在的账号 */
  const timedBalances = useMemo(
    () => mergeBalances(sessionBalances, seedBalances(latestQ.data, balanceKeys), balanceKeys),
    [sessionBalances, latestQ.data, balanceKeys],
  );

  const filtered = useMemo(() => {
    const q = debouncedSearch.trim().toLowerCase();
    const list = rows.filter((r) => {
      if (siteFilter !== ALL_SITES && r.providerId !== siteFilter) return false;
      if (typeFilter !== "all" && r.kindLabel !== typeFilter && !(typeFilter === "site" && r.providerId !== "cookie" && r.providerId !== "token" && r.providerId !== "agentrouter")) return false;
      if (!q) return true;
      return r.name.toLowerCase().includes(q) || r.identifier.toLowerCase().includes(q);
    });
    if (!sortBy) return list;
    const bal = (r: AccountRow) => timedBalances.balances[`${r.keyPrefix}:${r.name}`];
    const val = (r: AccountRow) => {
      if (sortBy === "quota") {
        const b = bal(r);
        // 余额就是 quota；不减 used（used 是累计已消耗的独立字段，口径见 usage-stats.ts 文件头）
        return b?.success ? (b as QueryResultSuccess).quota : -1;
      }
      if (sortBy === "used") {
        const b = bal(r);
        return b?.success ? (b as QueryResultSuccess).used : -1;
      }
      if (sortBy === "today") {
        const t = todayUsedFrom(timedBalances, `${r.keyPrefix}:${r.name}`, baselineQ.data);
        return t ?? -1;
      }
      return r.name.toLowerCase();
    };
    const sorted = [...list].sort((a, b) => {
      const av = val(a);
      const bv = val(b);
      const c = typeof av === "string" || typeof bv === "string" ? String(av).localeCompare(String(bv)) : (av as number) - (bv as number);
      return sortOrder === "asc" ? c : -c;
    });
    return sorted;
  }, [rows, siteFilter, typeFilter, debouncedSearch, sortBy, sortOrder, timedBalances, baselineQ.data]);

  /**
   * 查询给定行（不传 = 表格当前可见的全部行）的余额。
   *
   * 账号页以前把「查询选中余额」也接到了全量查询上，点一下等于把所有站点重查一遍；
   * 现在按传入的行收敛到对应来源，并且只发真正需要的那几次请求。
   */
  async function queryRows(target: AccountRow[]) {
    if (querying || target.length === 0) return;
    const rowsBy = (providerId: string) => target.filter((r) => r.providerId === providerId);

    // 各来源的账号对象要带凭据，从 buckets 按行名取回（同名账号在同一来源内唯一）
    const pickToken = (list: AccountRow[]) => {
      const names = new Set(list.map((r) => r.name));
      return buckets.token.filter((a) => names.has(a.name));
    };
    const pickCookie = (list: AccountRow[]) => {
      const names = new Set(list.map((r) => r.name));
      return buckets.cookie.filter((a) => names.has(a.name));
    };

    const tokenRows = rowsBy("token");
    const cookieRows = rowsBy("cookie");
    const loginRows = rowsBy("agentrouter");
    const siteRows = target.filter((r) => r.providerId !== "token" && r.providerId !== "cookie" && r.providerId !== "agentrouter");
    const siteGroups = new Map<string, AccountRow[]>();
    for (const row of siteRows) {
      const group = siteGroups.get(row.providerId);
      if (group) group.push(row);
      else siteGroups.set(row.providerId, [row]);
    }

    setQuerying(true);
    const merged: Record<string, QueryResult>[] = [];
    const failedSources: string[] = [];
    /** 某个来源整体请求失败（网络错误 / 后端直接报错）时，记下来源名用于提示 */
    const onSourceError = (label: string) => (err: unknown) => {
      failedSources.push(`${label}：${errorMessage(err, "查询失败")}`);
    };
    const tasks: Promise<void>[] = [];
    if (tokenRows.length > 0) {
      tasks.push(
        queryTokenBalances(pickToken(tokenRows))
          .then((rs) => rs.forEach((r) => merged.push({ [`anyrouter:${r.name}`]: r })))
          .catch(onSourceError("Token")),
      );
    }
    if (cookieRows.length > 0) {
      tasks.push(
        queryCookieBalances(pickCookie(cookieRows))
          .then((rs) => rs.forEach((r) => merged.push({ [`anyrouter:${r.name}`]: r })))
          .catch(onSourceError("Cookie")),
      );
    }
    // Login 账号一次请求查全部被选中的名字：后端会按出口 IP 分批轮换，逐个发请求
    // 会瞬间打满登录限流。WAF/限流失败会作为每个账号的 results 项返回，不会抛出。
    if (loginRows.length > 0) {
      tasks.push(
        queryLoginBalances(loginRows.map((r) => r.name))
          .then((rs) => rs.forEach((r) => merged.push({ [`agentrouter:${r.name}`]: r })))
          .catch(onSourceError("AgentRouter")),
      );
    }
    for (const [siteId, group] of siteGroups) {
      const label = group[0]?.providerLabel ?? siteId;
      tasks.push(
        querySiteBalances(siteId, group.map((r) => r.name))
          .then((rs) => rs.forEach((r) => merged.push({ [`${siteId}:${r.name}`]: r })))
          .catch(onSourceError(label)),
      );
    }
    await Promise.all(tasks);
    // 本次查询结果留在会话 state 里（优先于服务端快照），并记下查询时间：
    // 「今日用量」只在读数确实是今天的情况下才算，否则会拿昨天的 used 减今天的基线
    const now = Date.now();
    const fresh: Record<string, QueryResult> = Object.assign({}, ...merged);
    setSessionBalances((prev) => ({
      balances: { ...prev.balances, ...fresh },
      savedAtByKey: { ...prev.savedAtByKey, ...Object.fromEntries(Object.keys(fresh).map((key) => [key, now])) },
    }));
    // 后端在 return 之前已经把成功结果写进最新余额快照；这里让铺底数据跟着更新，
    // 否则切走页面再回来（会话 state 已卸载）会读到查询前拉的那份缓存
    void queryClient.invalidateQueries({ queryKey: ["accounts", "latest-balances"] });
    // login-accounts/balances 会顺手写今日用量快照，查询后基线要重新取
    void queryClient.invalidateQueries({ queryKey: ["accounts", "baseline"] });
    void queryClient.invalidateQueries({ queryKey: ["accounts", "site-accounts"] });
    setQuerying(false);
    const resultCount = merged.length;
    const failedAccounts = merged.filter((m) => Object.values(m).some((r) => !r.success)).length;
    if (failedSources.length > 0) {
      // 来源整体失败（网络断了 / 后端 500）：必须说出来，否则表格上只是继续显示 "--"，看起来像没点
      toast.error(`部分来源查询失败：${failedSources.join("；")}`);
    } else if (failedAccounts > 0) {
      toast.warning(`余额查询完成，${failedAccounts} 个账号失败（表格中标红）`);
    } else {
      toast.success(`余额查询完成（${resultCount} 个账号）`);
    }
  }

  async function onQueryBalances() {
    // 主按钮保持「查全部」：筛选/搜索只影响表格展示，不悄悄缩小查询范围
    await queryRows(rows);
  }

  /** 单行查询：只查这一个账号，失败不影响其它行，也不会把整站重打一遍 */
  const [rowQuerying, setRowQuerying] = useState<Set<string>>(new Set());
  async function onQueryRow(row: AccountRow) {
    if (querying || rowQuerying.has(row.ref)) return;
    setRowQuerying((prev) => new Set(prev).add(row.ref));
    try {
      await queryRows([row]);
    } finally {
      setRowQuerying((prev) => {
        const next = new Set(prev);
        next.delete(row.ref);
        return next;
      });
    }
  }

  const filterOptions = useMemo(
    () => [
      { id: "cookie", label: "Handle Cookie" },
      { id: "token", label: "Handle Token" },
      { id: "agentrouter", label: "AgentRouter" },
      ...sites.map((s) => ({ id: s.id, label: s.label })),
    ],
    [sites],
  );

  function onSort(field: string, initialOrder: "asc" | "desc") {
    if (sortBy === field) setSortOrder((o) => (o === "asc" ? "desc" : "asc"));
    else {
      setSortBy(field);
      setSortOrder(initialOrder);
    }
  }

  function onBatchDelete() {
    if (selected.size === 0) return;
    const names = rows.filter((r) => selected.has(r.ref)).map((r) => r.name);
    if (!window.confirm(`删除选中的 ${names.length} 个账号？\n\n${names.slice(0, 8).join("、")}${names.length > 8 ? ` 等 ${names.length} 个` : ""}\n\n此操作不可撤销。`)) return;
    const next: DedupeBuckets = {
      token: buckets.token.filter((_, i) => !selected.has(`token:${i}`)),
      cookie: buckets.cookie.filter((_, i) => !selected.has(`cookie:${i}`)),
      login: buckets.login.filter((_, i) => !selected.has(`login:${i}`)),
      site: copySiteBuckets(),
    };
    for (const s of sites) next.site[s.id] = (buckets.site[s.id] ?? []).filter((_, i) => !selected.has(`site:${s.id}:${i}`));
    const kinds: Kind[] = [];
    if (selected.size > 0) {
      if (["token"].some((t) => selected.has(`${t}:0`) || buckets.token.some((_, i) => selected.has(`${t}:${i}`)))) kinds.push("token");
      if (buckets.cookie.some((_, i) => selected.has(`cookie:${i}`))) kinds.push("cookie");
      if (buckets.login.some((_, i) => selected.has(`login:${i}`))) kinds.push("login");
      if (sites.some((s) => (buckets.site[s.id] ?? []).some((_, i) => selected.has(`site:${s.id}:${i}`)))) kinds.push("site");
    }
    void persist(next, kinds).then(
      () => {
        toast.success(`已删除 ${names.length} 个账号`);
        setSelected(new Set());
      },
      (err) => toast.error(errorMessage(err, "删除失败")),
    );
  }

  function invalidateAll() {
    void queryClient.invalidateQueries({ queryKey: ["accounts"] });
  }

  function copySiteBuckets(): Record<string, SiteAccount[]> {
    const copy: Record<string, SiteAccount[]> = {};
    for (const s of sites) copy[s.id] = [...(buckets.site[s.id] ?? [])];
    return copy;
  }

  async function persist(next: DedupeBuckets, kinds: Kind[]) {
    const jobs: Promise<unknown>[] = [];
    if (kinds.includes("token")) jobs.push(saveTokenAccounts(next.token));
    if (kinds.includes("cookie")) jobs.push(saveCookieAccounts(next.cookie));
    if (kinds.includes("login")) jobs.push(saveLoginAccounts(next.login));
    if (kinds.includes("site")) {
      for (const s of sites) jobs.push(saveSiteAccounts(s.id, next.site[s.id] ?? []));
    }
    await Promise.all(jobs);
    invalidateAll();
  }

  function onOpenDedupe() {
    const plan = planDedupe(buckets, sites);
    if (plan.removals.length === 0) {
      toast.info("没有发现重复账号");
      return;
    }
    const detail = plan.removals.map((r) => `· ${r.name}（${r.identifier}）`).join("\n");
    if (!window.confirm(`将删除 ${plan.removals.length} 个重复账号：\n\n${detail}\n\n保留策略：优先保留有效期最长的 cookie。确认删除？`)) return;
    void persist(plan.next, ["token", "cookie", "login", "site"]).then(
      () => toast.success(`已去重：删除 ${plan.removals.length} 个重复账号`),
      (err) => toast.error(errorMessage(err, "去重保存失败")),
    );
  }

  function onSwitchMode(next: string) {
    if (next === "json") setJsonText(serializeAccountsToJson(buckets, sites));
    setMode(next as "visual" | "json");
  }

  async function onApplyJson() {
    if (applyingJson) return;
    let parsed: unknown;
    try {
      parsed = JSON.parse(jsonText);
    } catch (err) {
      toast.error(`JSON 解析失败：${errorMessage(err, "格式错误")}`);
      return;
    }
    if (!Array.isArray(parsed)) {
      toast.error("JSON 顶层必须是数组");
      return;
    }
    const { buckets: next, skipped } = classifyJsonAccounts(parsed, sites);
    setApplyingJson(true);
    try {
      await persist(next, ["token", "cookie", "login", "site"]);
      setMode("visual");
      toast.success(`已应用：token ${next.token.length} · cookie ${next.cookie.length} · login ${next.login.length} · 站点 ${Object.values(next.site).reduce((n, a) => n + a.length, 0)}${skipped ? `，忽略无法识别 ${skipped} 条` : ""}`);
    } catch (err) {
      toast.error(errorMessage(err, "应用失败"));
    } finally {
      setApplyingJson(false);
    }
  }

  function onSubmitForm(event: FormEvent) {
    event.preventDefault();
    if (!form) return;
    const selectedSite = sites.find((site) => site.id === form.siteId);
    const sub2apiLogin = form.kind === "site" && (selectedSite?.type === "sub2api" || selectedSite?.type === "chatflows");
    const genericNewapi = form.kind === "site" && selectedSite?.type === "newapi";
    const refreshAuthAvailable = Boolean(selectedSite?.auth_refresh_path && (selectedSite.auth_refresh_cookie || selectedSite.auth_refresh_header));
    const siteAuthModeForm = Boolean(genericNewapi);
    const hasLoginName = Boolean(form.username.trim());
    const hasLoginPassword = Boolean(form.password);
    if (sub2apiLogin && hasLoginName !== hasLoginPassword) {
      toast.error("账号邮箱和密码需要同时填写");
      return;
    }
    if (sub2apiLogin && !form.accessToken && !form.refreshToken && !hasLoginName) {
      toast.error("请至少填写网页登录 Token、refresh_token 或完整的账号密码");
      return;
    }
    if (siteAuthModeForm && (form.authMode === "token" || form.authMode === "personal_token") && !form.accessToken) {
      toast.error("请填写网页登录 Token 或 New API 个人访问令牌");
      return;
    }
    if (siteAuthModeForm && form.authMode === "personal_token" && !form.accessToken.startsWith("nap_")) {
      toast.error("New API 个人访问令牌应以 nap_ 开头；普通网页登录 Token 请切换登录方式");
      return;
    }
    if (siteAuthModeForm && form.authMode === "cookie" && (!refreshAuthAvailable || !form.refreshToken.trim())) {
      toast.error("请填写站点探测到的长期续期凭据");
      return;
    }
    if (siteAuthModeForm && form.authMode === "password" && (!hasLoginName || !hasLoginPassword)) {
      toast.error("账号密码登录需要同时填写用户名和密码");
      return;
    }
    const next: DedupeBuckets = {
      token: [...buckets.token],
      cookie: [...buckets.cookie],
      login: [...buckets.login],
      site: copySiteBuckets(),
    };
    const siteAccount: SiteAccount = {
      name: form.name,
      ...(form.checkinTime ? { checkin_time: form.checkinTime } : {}),
      access_token: form.accessToken,
      user_id: form.userId,
      ...(usesWebLogin(selectedSite) && form.refreshToken ? { refresh_token: form.refreshToken } : {}),
      ...(sub2apiLogin && hasLoginName && hasLoginPassword ? { username: form.username.trim(), password: form.password } : {}),
      ...(siteAuthModeForm ? { auth_mode: form.accessToken.startsWith("nap_") ? "personal_token" : form.authMode } : {}),
      ...(siteAuthModeForm && form.authMode === "password" ? { username: form.username.trim(), password: form.password } : {}),
    };

    if (editingRef) {
      if (editingRef.type !== form.kind || (editingRef.type === "site" && editingRef.siteId !== form.siteId)) {
        toast.error("编辑时不能更改账号类型或所属站点");
        return;
      }
      switch (editingRef.type) {
        case "token": {
          const existing = buckets.token[editingRef.index];
          if (!existing) return toast.error("账号列表已变化，请刷新后重试");
          next.token[editingRef.index] = { ...existing, name: form.name, access_token: form.accessToken, user_id: form.userId, ...(form.checkinTime ? { checkin_time: form.checkinTime } : { checkin_time: undefined }) };
          break;
        }
        case "cookie": {
          const existing = buckets.cookie[editingRef.index];
          if (!existing) return toast.error("账号列表已变化，请刷新后重试");
          next.cookie[editingRef.index] = { ...existing, name: form.name, cookies: { ...existing.cookies, session: form.session }, api_user: form.apiUser, ...(form.checkinTime ? { checkin_time: form.checkinTime } : { checkin_time: undefined }) };
          break;
        }
        case "login": {
          if (!buckets.login[editingRef.index]) return toast.error("账号列表已变化，请刷新后重试");
          next.login[editingRef.index] = { name: form.name, username: form.username, password: form.password, ...(form.checkinTime ? { checkin_time: form.checkinTime } : {}) };
          break;
        }
        case "site": {
          if (!buckets.site[editingRef.siteId]?.[editingRef.index]) return toast.error("账号列表已变化，请刷新后重试");
          next.site[editingRef.siteId][editingRef.index] = siteAccount;
          break;
        }
      }
    } else {
      switch (form.kind) {
        case "token": next.token.push({ name: form.name, access_token: form.accessToken, user_id: form.userId, provider: "anyrouter", ...(form.checkinTime ? { checkin_time: form.checkinTime } : {}) }); break;
        case "cookie": next.cookie.push({ name: form.name, cookies: { session: form.session }, api_user: form.apiUser, ...(form.checkinTime ? { checkin_time: form.checkinTime } : {}) }); break;
        case "login": next.login.push({ name: form.name, username: form.username, password: form.password, ...(form.checkinTime ? { checkin_time: form.checkinTime } : {}) }); break;
        case "site": (next.site[form.siteId] ??= []).push(siteAccount); break;
      }
    }
    void persist(next, [form.kind]).then(
      () => {
        toast.success(`已${editingRef ? "更新" : "添加"}账号 ${form.name}`);
        setForm(null);
        setEditingRef(null);
      },
      (err) => toast.error(errorMessage(err, "保存失败")),
    );
  }

  function onEditRow(row: AccountRow) {
    const ref = parseAccountRef(row.ref);
    if (!ref) {
      toast.error("账号引用无效，请刷新后重试");
      return;
    }
    let nextForm: FormState;
    if (ref.type === "token") {
      const account = buckets.token[ref.index];
      if (!account) return toast.error("账号列表已变化，请刷新后重试");
      nextForm = { ...emptyForm, kind: "token", name: account.name, checkinTime: account.checkin_time ?? "", accessToken: account.access_token, userId: account.user_id };
    } else if (ref.type === "cookie") {
      const account = buckets.cookie[ref.index];
      if (!account) return toast.error("账号列表已变化，请刷新后重试");
      nextForm = { ...emptyForm, kind: "cookie", name: account.name, checkinTime: account.checkin_time ?? "", session: account.cookies?.session ?? "", apiUser: account.api_user };
    } else if (ref.type === "login") {
      const account = buckets.login[ref.index];
      if (!account) return toast.error("账号列表已变化，请刷新后重试");
      nextForm = { ...emptyForm, kind: "login", name: account.name, checkinTime: account.checkin_time ?? "", username: account.username, password: account.password };
    } else {
      const account = buckets.site[ref.siteId]?.[ref.index];
      if (!account) return toast.error("账号列表已变化，请刷新后重试");
      nextForm = {
        ...emptyForm, kind: "site", siteId: ref.siteId, name: account.name, checkinTime: account.checkin_time ?? "",
        accessToken: account.access_token, refreshToken: account.refresh_token ?? "", userId: account.user_id,
        username: account.username ?? "", password: account.password ?? "",
        authMode: account.auth_mode === "personal_token" || account.access_token.startsWith("nap_")
          ? "personal_token"
          : account.auth_mode ?? (account.refresh_token ? "cookie" : account.username && account.password ? "password" : "token"),
      };
    }
    setEditingRef(ref);
    setForm(nextForm);
  }

  function onDeleteRow(row: AccountRow) {
    if (!window.confirm(`删除账号 ${row.name}？此操作不可撤销。`)) return;
    const next: DedupeBuckets = {
      token: [...buckets.token],
      cookie: [...buckets.cookie],
      login: [...buckets.login],
      site: copySiteBuckets(),
    };
    if (row.providerId === "cookie") next.cookie = next.cookie.filter((a) => a.name !== row.name || a.api_user !== row.identifier);
    else if (row.providerId === "token") next.token = next.token.filter((a) => a.name !== row.name || a.user_id !== row.identifier);
    else if (row.providerId === "agentrouter") next.login = next.login.filter((a) => a.name !== row.name);
    else next.site[row.providerId] = (next.site[row.providerId] ?? []).filter((a) => a.name !== row.name);
    const kind: Kind = row.providerId === "cookie" ? "cookie" : row.providerId === "token" ? "token" : row.providerId === "agentrouter" ? "login" : "site";
    void persist(next, [kind]).then(
      () => {
        toast.success(`已删除 ${row.name}`);
        // 快照里残留已删账号的结果会让「总余额」一直算着它（同名账号重新添加时还会
        // 直接显示旧余额），删完顺手从服务端和会话里摘掉
        dropBalance(row.keyPrefix, row.name);
      },
      (err) => toast.error(errorMessage(err, "删除失败")),
    );
  }

  /** 从会话状态与服务端最新余额快照里移除一个账号（删除账号时用） */
  function dropBalance(keyPrefix: string, name: string) {
    const key = `${keyPrefix}:${name}`;
    setSessionBalances((prev) => {
      if (!(key in prev.balances) && !(key in prev.savedAtByKey)) return prev;
      const balances = { ...prev.balances };
      const savedAtByKey = { ...prev.savedAtByKey };
      delete balances[key];
      delete savedAtByKey[key];
      return { balances, savedAtByKey };
    });
    // 服务端失败不影响页面：前端本来就按当前账号列表过滤，只是文件里少一条残留
    void forgetLatestBalances([key]).catch(() => undefined);
  }

  if (sitesQ.isError) return <ErrorState message={errorMessage(sitesQ.error, "站点列表加载失败")} onRetry={() => void sitesQ.refetch()} />;

  const queried = Object.values(timedBalances.balances);
  // 与后端 /api/query 的 summary.total_quota 同口径：直接累加 quota，不减 used。
  // balances 已经按当前账号列表过滤过（mergeBalances），已删账号的残留不会算进来
  const totalBalance = queried
    .map((r) => (r.success ? r.quota : 0))
    .reduce((a, b) => a + b, 0);
  const totalToday = rows
    .map((row) => todayUsedFrom(timedBalances, `${row.keyPrefix}:${row.name}`, baselineQ.data))
    .reduce<number>((sum, v) => sum + (v ?? 0), 0);
  const balancesSavedAt = latestSavedAt(timedBalances);
  const formSite = form?.kind === "site" ? sites.find((s) => s.id === form.siteId) : undefined;
  const personalAccessToken = Boolean(form && (
    form.authMode === "personal_token" ||
    ((form.kind === "token" || (form.kind === "site" && formSite?.type === "newapi")) && form.accessToken.startsWith("nap_"))
  ));
  const sub2apiForm = form?.kind === "site" && (formSite?.type === "sub2api" || formSite?.type === "chatflows");
  const cookieRefreshForm = form?.kind === "site" && Boolean(formSite?.auth_refresh_path && (formSite.auth_refresh_cookie || formSite.auth_refresh_header));
  const cookieLoginAvailable = Boolean(formSite?.auth_login_path);
  const siteAuthModeForm = form?.kind === "site" && formSite?.type === "newapi";
  const tokenLoginForm = Boolean(siteAuthModeForm && (form?.authMode === "token" || form?.authMode === "personal_token"));
  const passwordLoginForm = Boolean(siteAuthModeForm && form?.authMode === "password");
  const formDefaultCheckinTime = `${String(formSite?.checkin_hour ?? 0).padStart(2, "0")}:00`;
  const providerValue = form
    ? form.kind === "token" || form.kind === "cookie"
      ? "anyrouter"
      : form.kind === "login"
        ? "agentrouter"
        : `site:${form.siteId}`
    : "anyrouter";

  function onProviderChange(value: string) {
    if (!form || editingRef) return;
    const common = { ...emptyForm, name: form.name };
    if (value === "anyrouter") {
      setForm({ ...common, kind: "token" });
    } else if (value === "agentrouter") {
      setForm({ ...common, kind: "login" });
    } else if (value.startsWith("site:")) {
      setForm({ ...common, kind: "site", siteId: value.slice("site:".length) });
    }
  }

  function onAnyRouterCredentialChange(value: string) {
    if (!form || editingRef || (value !== "token" && value !== "cookie")) return;
    setForm({ ...emptyForm, name: form.name, kind: value });
  }

  return (
    <div className="space-y-6">
      {/* Flagship Accounts Hero Stage */}
      <section className="apple-card motion-plasma-ring relative overflow-hidden p-7 sm:p-10">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-20 -top-24 h-72 w-72 rounded-full opacity-35 blur-[90px] dark:opacity-30"
          style={{ background: "radial-gradient(circle, #7c5cff 0%, #38bdf8 48%, transparent 72%)" }}
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-4 top-1/2 hidden -translate-y-1/2 select-none font-display text-[132px] font-bold leading-none tracking-[-0.04em] text-foreground/[0.035] dark:text-[#d0b2ff]/[0.055] lg:block"
        >
          ACCOUNTS
        </div>

        <div className="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <span className="motion-plasma-ring inline-flex items-center gap-2 rounded-full bg-panel/90 px-3 py-1 text-[11px] font-semibold tracking-[0.04em] text-foreground">
              <span className="size-1.5 rounded-full bg-[#3b82f6] shadow-[0_0_8px_#3b82f6]" />
              CHECKHUB · 核心账号工作台
            </span>
            <h1 className="font-display apple-performance-text mt-2 text-[44px] font-semibold leading-[1.04] tracking-[-0.015em] tabular-nums sm:text-[58px]">
              {formatMoney(totalBalance)}
            </h1>
            <p className="font-display mt-3 text-[16px] font-medium leading-[1.45] text-muted-foreground sm:text-[18px]">
              统一管理{" "}
              <span className="font-semibold text-foreground tabular-nums">{rows.length}</span> 个账号与{" "}
              <span className="font-semibold text-foreground tabular-nums">{sites.length}</span> 个站点，今日已消耗{" "}
              <span className="font-semibold text-foreground tabular-nums">{formatMoney(totalToday)}</span>。
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-2.5">
            <Button size="lg" onClick={() => void onQueryBalances()} disabled={querying || rows.length === 0}>
              {querying ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <RefreshCw className="size-4" aria-hidden="true" />}
              {querying ? "查询中…" : "查询全部余额"}
            </Button>
            <Button
              variant="secondary"
              size="lg"
              onClick={() => {
                setForm({ ...emptyForm });
                setEditingRef(null);
              }}
            >
              <Plus className="size-4" aria-hidden="true" />
              添加账号
            </Button>
            <Button variant="outline" size="lg" onClick={onOpenDedupe}>
              ID 去重
            </Button>
          </div>
        </div>

        <div className="relative z-10 mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <KpiCard
            variant="tile"
            label="总余额"
            value={formatMoney(totalBalance)}
            sub={
              queried.length > 0
                ? `已查询 ${queried.filter((r) => r.success).length} 个账号${balancesSavedAt !== null ? ` · ${describeCacheAge(balancesSavedAt)}` : ""}`
                : "点「查询全部余额」后显示"
            }
            icon={Coins}
            iconClass="text-site-0"
            delay={0}
          />
          <KpiCard variant="tile" label="今日用量" value={formatMoney(totalToday)} sub="相对当日首次快照的增量" icon={Layers} iconClass="text-site-1" delay={60} />
          <KpiCard variant="tile" label="账号总数" value={rows.length} sub={`Token ${buckets.token.length} · Cookie ${buckets.cookie.length} · Login ${buckets.login.length}`} icon={Users} iconClass="text-site-2" delay={120} />
          <KpiCard variant="tile" label="站点数" value={sites.length} sub={sites.length > 0 ? sites.map((s) => s.label).join(" · ") : "未接入站点"} icon={Globe2} iconClass="text-site-3" delay={180} />
        </div>
      </section>

      {selected.size > 0 ? (
        <div className="apple-card flex animate-in fade-in slide-in-from-top-1 items-center justify-between gap-3 border border-border/70 px-5 py-3 duration-200">
          <p className="text-xs text-muted-foreground">
            已选 <span className="font-medium text-foreground">{selected.size}</span> 个账号
          </p>
          <div className="flex items-center gap-1.5">
            <Button variant="secondary" size="sm" disabled={querying} onClick={() => void queryRows(rows.filter((r) => selected.has(r.ref)))}>
              {querying ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : null}
              查询选中余额
            </Button>
            <Button size="sm" className="bg-destructive/10 text-destructive hover:bg-destructive/15 hover:text-destructive" onClick={onBatchDelete}>
              <Trash2 className="size-3.5" aria-hidden="true" />
              批量删除
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>取消</Button>
          </div>
        </div>
      ) : null}

      <Tabs value={mode} onValueChange={onSwitchMode}>
        <div className="apple-card flex flex-wrap items-center gap-2.5 px-5 py-3.5">
          <TabsList>
            <TabsTrigger value="visual">可视化</TabsTrigger>
            <TabsTrigger value="json">JSON</TabsTrigger>
          </TabsList>
          {mode === "visual" ? (
            <>
              <Select value={siteFilter} onValueChange={setSiteFilter}>
                <SelectTrigger className="w-44">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={ALL_SITES}>全部站点（{rows.length}）</SelectItem>
                  {filterOptions.map((o) => (
                    <SelectItem key={o.id} value={o.id}>
                      {o.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <div className="relative">
                <Search className="absolute left-3.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
                <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="搜索账号名 / ID" className="h-9 w-56 rounded-full pl-9 text-xs" />
              </div>
              <Popover>
                <PopoverTrigger asChild>
                  <Button variant="secondary" size="default" className="gap-1.5 text-xs" aria-label="筛选">
                    <Filter className="size-3.5" aria-hidden="true" />
                    筛选
                    {typeFilter !== "all" ? <span className="rounded-full bg-[#0071e3] px-1.5 text-[10px] text-white">{typeFilter}</span> : null}
                  </Button>
                </PopoverTrigger>
                <PopoverContent align="start" className="w-44 p-1.5">
                  <p className="px-2 py-1 text-[11px] font-medium text-muted-foreground">账号类型</p>
                  {[
                    { id: "all", label: "全部" },
                    { id: "Cookie", label: "Cookie" },
                    { id: "Token", label: "Token" },
                    { id: "网页登录 Token", label: "网页登录 Token" },
                    { id: "个人访问令牌", label: "个人访问令牌" },
                    { id: "长期续期 Cookie", label: "续期 Cookie" },
                    { id: "账号密码", label: "账号密码" },
                    { id: "Login", label: "Login" },
                    { id: "site", label: "站点账号" },
                  ].map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setTypeFilter(t.id)}
                      className={cn(
                        "flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-xs transition-colors hover:bg-secondary",
                        typeFilter === t.id && "bg-secondary font-medium text-foreground",
                      )}
                    >
                      {t.label}
                      {typeFilter === t.id ? <span className="size-1.5 rounded-full bg-[#0071e3]" aria-hidden="true" /> : null}
                    </button>
                  ))}
                </PopoverContent>
              </Popover>
            </>
          ) : null}
        </div>

        <TabsContent value="visual" className="mt-4">
          <div className="apple-card overflow-hidden">
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead className="w-10">
                    <Checkbox
                      checked={filtered.length > 0 && filtered.every((r) => selected.has(r.ref))}
                      onCheckedChange={(checked) => {
                        if (checked === true) setSelected(new Set(filtered.map((r) => r.ref)));
                        else setSelected(new Set());
                      }}
                      aria-label="全选本页"
                    />
                  </TableHead>
                  <TableHead>站点</TableHead>
                  <TableHead>账号</TableHead>
                  <TableHead>类型</TableHead>
                  <SortableTableHead field="quota" sortBy={sortBy ?? ""} sortOrder={sortOrder} align="right" onSort={onSort}>余额</SortableTableHead>
                  <SortableTableHead field="used" sortBy={sortBy ?? ""} sortOrder={sortOrder} align="right" onSort={onSort}>已用</SortableTableHead>
                  <SortableTableHead field="today" sortBy={sortBy ?? ""} sortOrder={sortOrder} align="right" onSort={onSort}>今日</SortableTableHead>
                  <TableHead>Cookie 有效期</TableHead>
                  <TableHead className="w-24 text-right">操作</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filtered.map((row, i) => {
                  const result = timedBalances.balances[`${row.keyPrefix}:${row.name}`];
                  const today = todayUsedFrom(timedBalances, `${row.keyPrefix}:${row.name}`, baselineQ.data);
                  return (
                    <TableRow
                      key={row.ref}
                      className={cn("animate-in fade-in slide-in-from-bottom-1 fill-mode-both duration-300", selected.has(row.ref) && "bg-accent/40")}
                      style={{ animationDelay: `${Math.min(i, 12) * 35}ms` }}
                    >
                      <TableCell className="w-10">
                        <Checkbox
                          checked={selected.has(row.ref)}
                          onCheckedChange={(c) => {
                            const next = new Set(selected);
                            if (c === true) next.add(row.ref);
                            else next.delete(row.ref);
                            setSelected(next);
                          }}
                          aria-label={`选择 ${row.name}`}
                        />
                      </TableCell>
                      <TableCell>
                        <span className="flex items-center gap-1.5 text-xs">
                          <span className={siteDotClass(row.providerId)} aria-hidden="true" />
                          {row.providerLabel}
                        </span>
                      </TableCell>
                      <TableCell>
                        <div className="text-xs font-medium">{row.name}</div>
                        <div className="font-data text-[11px] text-muted-foreground">{row.identifier}</div>
                        <div className="font-data text-[10px] text-muted-foreground">签到 {row.checkinTime}{row.customCheckinTime ? " · 自定义" : " · 默认"}</div>
                        {row.tokenMask ? <div className="font-data text-[11px] text-muted-foreground">{row.tokenMask}</div> : null}
                      </TableCell>
                      <TableCell>
                        <Badge variant="secondary" className="text-[11px]">
                          {row.kindLabel}
                        </Badge>
                      </TableCell>
                      <TableCell className={cn("text-right font-data text-xs", result?.success === false && "text-checkin-failed")}>
                        {result ? (result.success ? formatMoney(result.quota) : "失败") : "--"}
                      </TableCell>
                      <TableCell className="text-right font-data text-xs">{result?.success ? formatMoney(result.used) : "--"}</TableCell>
                      <TableCell className="text-right font-data text-xs">{today === null ? "--" : formatMoney(today)}</TableCell>
                      <TableCell className="text-xs">
                        {row.cookieExpiry ? <span className={expiryTextClass[row.cookieExpiry.level]}>{row.cookieExpiry.label}</span> : "--"}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex items-center justify-end gap-0.5">
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7"
                            disabled={querying || rowQuerying.has(row.ref)}
                            onClick={() => void onQueryRow(row)}
                            aria-label={`查询 ${row.name} 的余额`}
                            title="只查询这个账号"
                          >
                            {rowQuerying.has(row.ref) ? (
                              <Loader2 className="size-3.5 animate-spin" aria-hidden="true" />
                            ) : (
                              <RefreshCw className="size-3.5" aria-hidden="true" />
                            )}
                          </Button>
                          <Button variant="ghost" size="icon" className="size-7" onClick={() => onEditRow(row)} aria-label={`编辑 ${row.name}`} title="编辑账号">
                            <Pencil className="size-3.5" aria-hidden="true" />
                          </Button>
                          <Button variant="ghost" size="icon" className="size-7" onClick={() => onDeleteRow(row)} aria-label={`删除 ${row.name}`}>
                            <Trash2 className="size-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
            {tokenQ.isLoading || cookieQ.isLoading || loginQ.isLoading || siteAccountsQ.isLoading ? (
              <LoadingState className="min-h-32" />
            ) : filtered.length === 0 ? (
              <EmptyState
                message={rows.length === 0 ? "还没有账号" : "没有匹配的账号"}
                action={
                  rows.length === 0 ? (
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setForm({ ...emptyForm });
                        setEditingRef(null);
                      }}
                    >
                      <Plus className="size-3.5" aria-hidden="true" />
                      添加账号
                    </Button>
                  ) : undefined
                }
              />
            ) : null}
          </div>
        </TabsContent>

        <TabsContent value="json" className="mt-4">
          <section className="apple-card space-y-4 p-6 sm:p-8">
            <div>
              <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">JSON 批量编辑</h2>
              <p className="mt-1 text-xs text-muted-foreground">
                按字段特征分流：有 access_token 且 provider 命中站点 → 该站点；有 access_token → Token；有 username+password → Login；其余 → Cookie。站点被删后其账号落回 Token 桶，不会丢失。
              </p>
            </div>
            <Textarea value={jsonText} onChange={(e) => setJsonText(e.target.value)} rows={16} className="font-data text-xs" spellCheck={false} />
            <div className="flex items-center gap-2.5">
              <Button size="lg" onClick={() => void onApplyJson()} disabled={applyingJson}>
                {applyingJson ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <Sparkles className="size-4" aria-hidden="true" />}
                应用 JSON
              </Button>
              <Button variant="secondary" size="lg" onClick={() => setJsonText(exampleAccountsJson)}>
                加载示例
              </Button>
            </div>
          </section>
        </TabsContent>
      </Tabs>

      {form ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs" role="dialog" aria-modal="true">
          <form onSubmit={onSubmitForm} className="apple-card max-h-[90vh] w-full max-w-4xl animate-in fade-in zoom-in-95 space-y-4 overflow-y-auto border border-border p-6 sm:p-7">
            <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">{editingRef ? "编辑账号" : "添加账号"}</h2>
            <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(270px,.82fr)]">
              <div className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="acc-provider">网站 / 站点</Label>
              <Select value={providerValue} disabled={Boolean(editingRef)} onValueChange={onProviderChange}>
                <SelectTrigger id="acc-provider" className="w-full"><SelectValue placeholder="选择网站或站点" /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectLabel>内置网站</SelectLabel>
                    <SelectItem value="anyrouter">AnyRouter</SelectItem>
                    <SelectItem value="agentrouter">AgentRouter</SelectItem>
                  </SelectGroup>
                  {sites.length > 0 ? (
                    <SelectGroup>
                      <SelectLabel>已接入站点</SelectLabel>
                      {sites.map((site) => <SelectItem key={site.id} value={`site:${site.id}`}>{site.label}</SelectItem>)}
                    </SelectGroup>
                  ) : null}
                </SelectContent>
              </Select>
            </div>

            {form.kind === "token" || form.kind === "cookie" ? (
              <div className="space-y-1.5">
                <Label htmlFor="acc-anyrouter-credential">AnyRouter 凭据类型</Label>
                <Select value={form.kind} disabled={Boolean(editingRef)} onValueChange={onAnyRouterCredentialChange}>
                  <SelectTrigger id="acc-anyrouter-credential" className="w-full"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="token">网页登录/API Token（Bearer）</SelectItem>
                    <SelectItem value="cookie">浏览器 Session Cookie</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            <div className="space-y-1.5">
              <Label htmlFor="acc-name">账号名称</Label>
              <Input id="acc-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="text-xs" required />
            </div>

            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <Label htmlFor="acc-checkin-time">每日自动签到时间（北京时间）</Label>
                {form.checkinTime ? (
                  <button type="button" className="text-[11px] text-muted-foreground underline underline-offset-2" onClick={() => setForm({ ...form, checkinTime: "" })}>
                    使用默认 {formDefaultCheckinTime}
                  </button>
                ) : null}
              </div>
              <Input
                id="acc-checkin-time"
                type="time"
                value={form.checkinTime || formDefaultCheckinTime}
                onChange={(e) => setForm({ ...form, checkinTime: e.target.value })}
                className="font-data text-xs"
              />
              <p className="text-[11px] text-muted-foreground">
                {form.checkinTime ? "使用此账号单独时间；相同时间的账号会自动错开分批执行。" : `沿用当前默认时间 ${formDefaultCheckinTime}；相同时间的账号会自动错开分批执行。`}
              </p>
            </div>

            {siteAuthModeForm ? (
              <div className="space-y-1.5">
                <Label htmlFor="acc-auth-mode">登录方式</Label>
                <Select value={form.authMode} onValueChange={(value) => setForm({ ...form, authMode: value as FormState["authMode"] })}>
                  <SelectTrigger id="acc-auth-mode" className="h-9"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="token">网页登录 Token（access_token / auth_token）</SelectItem>
                    <SelectItem value="personal_token">New API 个人访问令牌（nap_）</SelectItem>
                    {cookieRefreshForm ? <SelectItem value="cookie">长期会话凭据（自动续期）</SelectItem> : null}
                    {cookieLoginAvailable ? <SelectItem value="password">账号和密码</SelectItem> : null}
                  </SelectContent>
                </Select>
                {form.authMode === "token" ? (
                  <p className="text-xs text-muted-foreground">这是原站网页登录会话里的 Token（常见字段为 access_token/auth_token）；可能会过期。不要把浏览器整段 Cookie 请求头粘贴到这里。</p>
                ) : null}
                {form.authMode === "personal_token" ? (
                  <p className="text-xs text-muted-foreground">这是原站「个人访问令牌 / Access Token」页面创建的 nap_ 令牌，和 Cookie 中的网页登录 Token 是两类凭据；New API 会按所授权限限制 API 操作。</p>
                ) : null}
                {form.authMode === "cookie" && cookieRefreshForm ? (
                  <p className="text-xs text-muted-foreground">保存长期会话凭据；服务端会在短期 JWT 过期后自动续期。</p>
                ) : null}
                {form.authMode === "password" && !cookieRefreshForm ? (
                  <p className="text-xs text-muted-foreground">站点允许密码登录；该站未识别到长期续期凭据，JWT 过期时会重新登录。</p>
                ) : null}
              </div>
            ) : null}

            {form.kind === "token" || form.kind === "site" ? (
              <>
                {!siteAuthModeForm || tokenLoginForm ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="acc-token">{sub2apiForm ? "网页登录 Token（auth_token，可选）" : personalAccessToken ? "New API 个人访问令牌（nap_）" : siteAuthModeForm ? "网页登录 Token（access_token）" : "access_token"}</Label>
                    <Input
                      id="acc-token"
                      value={form.accessToken}
                      onChange={(e) => {
                        const accessToken = e.target.value;
                        setForm({
                          ...form,
                          accessToken,
                          ...(siteAuthModeForm && accessToken.startsWith("nap_") ? { authMode: "personal_token" as const } : {}),
                          ...(siteAuthModeForm && form.authMode === "personal_token" && !accessToken.startsWith("nap_") ? { authMode: "token" as const } : {}),
                        });
                      }}
                      className="font-data text-xs"
                      placeholder={form.authMode === "personal_token" ? "nap_…" : "从原站已登录会话中复制 Token"}
                      required={!sub2apiForm && (!siteAuthModeForm || tokenLoginForm)}
                    />
                  </div>
                ) : null}
                {sub2apiForm && !cookieRefreshForm ? (
                  <>
                    <div className="space-y-1.5">
                      <Label htmlFor="acc-refresh-token">refresh_token（推荐，失效时优先续期）</Label>
                      <Input id="acc-refresh-token" type="password" autoComplete="off" value={form.refreshToken} onChange={(e) => setForm({ ...form, refreshToken: e.target.value })} className="font-data text-xs" />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="acc-login-username">网页登录邮箱（refresh_token 失效时备用）</Label>
                      <Input id="acc-login-username" autoComplete="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} className="text-xs" />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="acc-login-password">网页登录密码</Label>
                      <Input id="acc-login-password" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className="text-xs" />
                    </div>
                    <p className="text-xs text-muted-foreground">refresh_token 续期失败时，系统会使用已保存的账号密码重新登录并保存新 Token。开启登录 Turnstile 的站点还需在设置页配置打码平台。</p>
                  </>
                ) : null}
                {cookieRefreshForm && form.authMode === "cookie" ? (
                  <div className="space-y-1.5">
                    <Label htmlFor="acc-refresh-token">{formSite?.auth_refresh_header ? `长期会话凭据（${formSite.auth_refresh_header}）` : `续期 Cookie（${formSite?.auth_refresh_cookie}）`}</Label>
                    <Input id="acc-refresh-token" type="password" autoComplete="off" value={form.refreshToken} onChange={(e) => setForm({ ...form, refreshToken: e.target.value })} className="font-data text-xs" required />
                    <p className="text-xs text-muted-foreground">{formSite?.auth_refresh_header
                      ? `登录原站后，从认证会话中取得长期 SID，并只填写 ${formSite.auth_refresh_header} 对应的值。`
                      : `登录原站后，按 F12 → Application → Cookies，复制 ${formSite?.auth_refresh_cookie} 的值。`}</p>
                  </div>
                ) : null}
                {passwordLoginForm ? (
                  <>
                    <div className="space-y-1.5">
                      <Label htmlFor="acc-login-username">站点用户名或邮箱</Label>
                      <Input id="acc-login-username" autoComplete="username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} className="text-xs" required />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="acc-login-password">站点密码</Label>
                      <Input id="acc-login-password" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className="text-xs" required />
                    </div>
                    <p className="text-xs text-muted-foreground">若站点要求二次验证，后台无法代填验证码；改用长期会话凭据或有效 access_token。</p>
                  </>
                ) : null}
                {!cookieRefreshForm || tokenLoginForm ? <div className="space-y-1.5">
                  <Label htmlFor="acc-uid">user_id{sub2apiForm || personalAccessToken || !formSite?.api_user_key ? "（可选）" : ""}</Label>
                  <Input id="acc-uid" value={form.userId} onChange={(e) => setForm({ ...form, userId: e.target.value })} className="font-data text-xs" required={!sub2apiForm && !personalAccessToken && Boolean(formSite?.api_user_key)} />
                  {personalAccessToken ? <p className="text-xs text-muted-foreground">New API 个人访问令牌（nap_）自带用户身份，user_id 留空即可；签到需要 wallet:write 权限，余额查询还需 profile:read。</p> : null}
                </div> : null}
              </>
            ) : null}
            {form.kind === "cookie" ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="acc-session">session cookie</Label>
                  <Textarea id="acc-session" value={form.session} onChange={(e) => setForm({ ...form, session: e.target.value })} rows={3} className="font-data text-xs" required />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="acc-apiuser">api_user</Label>
                  <Input id="acc-apiuser" value={form.apiUser} onChange={(e) => setForm({ ...form, apiUser: e.target.value })} className="font-data text-xs" required />
                </div>
              </>
            ) : null}
            {form.kind === "login" ? (
              <>
                <div className="space-y-1.5">
                  <Label htmlFor="acc-username">用户名</Label>
                  <Input id="acc-username" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} className="text-xs" required />
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor="acc-password">密码</Label>
                  <Input id="acc-password" type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} className="text-xs" required />
                </div>
              </>
            ) : null}

              </div>

              <aside className="rounded-2xl border border-border/70 bg-secondary/35 p-4 text-xs leading-relaxed text-muted-foreground lg:sticky lg:top-0 lg:self-start">
                <div className="mb-3 flex items-center gap-2 font-medium text-foreground">
                  <BookOpen className="size-4" aria-hidden="true" />
                  {editingRef ? "登录凭据获取与更新" : "登录凭据获取说明"}
                </div>
                {form.kind === "token" && personalAccessToken ? (
                  <div className="space-y-2">
                    <p>在 AnyRouter 原站的个人访问令牌页面创建以 <code>nap_</code> 开头的令牌，将其选中的权限按签到/查询需求授予。个人令牌自带用户身份，user_id 留空。</p>
                    <p>签到需要 <code>wallet:write</code>；余额查询需要 <code>profile:read</code>。这不是浏览器 Cookie 中的网页登录 Token。</p>
                  </div>
                ) : null}
                {form.kind === "token" && !personalAccessToken ? (
                  <div className="space-y-2">
                    <p>这是 AnyRouter 兼容 Token。登录原站后从浏览器开发者工具的 Application / Local Storage 或 Network 请求中复制 access_token，并填写对应 user_id。</p>
                    <p>如果凭据以 <code>nap_</code> 开头，它属于个人访问令牌，请切换为 nap_ 方式；普通 API Key/网页登录 Token 与个人令牌的权限规则不同。</p>
                  </div>
                ) : null}
                {form.kind === "cookie" ? (
                  <div className="space-y-2">
                    <p>在原站登录后，从开发者工具 Application / Cookies 复制 <code>session</code> Cookie；再从当前账号资料取得 <code>api_user</code>（用户 ID）。只粘贴 Cookie 值，不要粘整行请求头。</p>
                    <p>这是浏览器 Session Cookie 方式，与 Authorization Bearer Token 不同。</p>
                  </div>
                ) : null}
                {form.kind === "login" ? (
                  <div className="space-y-2">
                    <p>填写 AgentRouter 用户名和密码。该站登录本身会触发当日签到，因此查询余额或获取密钥也会先建立登录 Session。</p>
                    <p>若站点要求滑块验证或限流，需等待恢复后再试。</p>
                  </div>
                ) : null}
                {sub2apiForm ? (
                  <div className="space-y-2">
                    <p>先登录 {formSite?.label} 原站，再打开开发者工具 Application / Local Storage：</p>
                    <ul className="list-disc space-y-1 pl-4">
                      <li><code>auth_token</code> 填到网页登录 Token。</li>
                      <li><code>refresh_token</code> 填到 refresh_token，供自动续期。</li>
                      <li><code>auth_user</code> 里的 <code>id</code> 填到 user_id（若需要）。</li>
                    </ul>
                    <p>也可填写账号密码作为 refresh token 失效后的恢复方式。</p>
                  </div>
                ) : null}
                {siteAuthModeForm && form.authMode === "token" ? (
                  <div className="space-y-2">
                    <p>登录 {formSite?.label} 原站后，在开发者工具 Application / Local Storage 找到 <code>access_token</code>；也可在 Network 请求的 Authorization Bearer 值中复制。</p>
                    <p>这通常是原站网页登录 Token，会过期。若站点要求用户 ID，再从 <code>auth_user.id</code>、账号资料页或 <code>/api/user/self</code> 取得。</p>
                    <p>Cookie 里某个名为 access_token 的值仍属于网页登录 Token；它不是 <code>nap_</code> 个人访问令牌。</p>
                  </div>
                ) : null}
                {siteAuthModeForm && form.authMode === "personal_token" ? (
                  <div className="space-y-2">
                    <p>在 {formSite?.label} 站点的用户菜单中打开「个人访问令牌 / Access Tokens」创建令牌。通常以 <code>nap_</code> 开头，自带用户身份，user_id 留空。</p>
                    <p>New API 源码将密钥列表读取权限命名为 <code>api_key:read</code>，显示完整密钥需 <code>api_key:reveal</code>；创建/删除密钥另需 <code>api_key:write</code>。只授予你实际需要的权限。</p>
                    <p>站点自定义版本可能采用不同权限目录；若该权限无法选择或服务器拒绝，以站点的权限目录和报错为准。</p>
                  </div>
                ) : null}
                {siteAuthModeForm && form.authMode === "cookie" ? (
                  <div className="space-y-2">
                    <p>先在原站登录，再取得长期会话凭据：
                      {formSite?.auth_refresh_header ? <>从浏览器请求的 <code>{formSite.auth_refresh_header}</code> 复制 SID。</> : <>从 Application / Cookies 复制 <code>{formSite?.auth_refresh_cookie}</code>。</>}
                    </p>
                    <p>这项长期凭据在短期 JWT 过期时用于续期，和网页登录 Token 及 New API 个人访问令牌都不同。</p>
                  </div>
                ) : null}
                {siteAuthModeForm && form.authMode === "password" ? (
                  <div className="space-y-2">
                    <p>填写 {formSite?.label} 原站的用户名和密码。服务会在需要时重新登录；若站点要求验证码、Passkey 或二次验证，自动登录可能无法完成。</p>
                    {cookieRefreshForm ? <p>该站还支持长期会话凭据；若登录需要额外验证，可切回 Cookie/SID 方式。</p> : null}
                  </div>
                ) : null}
              </aside>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <Button type="button" variant="ghost" onClick={() => setForm(null)}>取消</Button>
              <Button type="submit">保存</Button>
            </div>
          </form>
        </div>
      ) : null}
    </div>
  );
}
