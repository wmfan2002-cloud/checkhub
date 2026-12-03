import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, Copy, Loader2, Play, RefreshCw, Sparkles, Square, Terminal } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ErrorState, LoadingState } from "@/shared/components/data-state";
import { KpiCard } from "@/shared/components/kpi-card";
import { cn } from "@/shared/lib/cn";
import { siteDotClass } from "@/shared/lib/site-color";
import { isFreeggSite, isMengmaSite, siteCheckinPage } from "@/features/sites/site-protocol";
import type { CheckinAccountStatus, CheckinResult, NewapiSite, SiteAccount } from "@/types";

import { LotteryPanel } from "@/features/checkin/lottery-panel";
import {
  checkinKeys,
  checkinTokenAccounts,
  getCheckinSettings,
  getAnyrouterCheckinStatus,
  getLoginCheckinStatus,
  getSiteCheckinStatus,
  getSiteCheckinScript,
  getSiteTurnstile,
  getTurnstileSolver,
  listLoginAccounts,
  listSiteAccounts,
  listSites,
  listTokenAccounts,
  renewCookieAccounts,
  startAnyrouterCheckin,
  startLoginCheckinFast,
  startLoginCheckinSlow,
  startSiteCheckin,
  stopLoginCheckin,
  syncSiteCheckin,
  updateCheckinSettings,
} from "@/features/checkin/checkin-api";
import { AnimatedNumber, AutoCheckinRow, CheckinCard, CollapsibleLogs, StatusChip } from "@/features/checkin/checkin-card";
import { errorMessage, finishedSummary, hasRunHistory, isCheckedStatus, runningSummary } from "@/features/checkin/checkin-format";

type Filter = "all" | "signed" | "unsigned";
type Chip = { name: string; status: CheckinAccountStatus["status"]; message: string };

function visibleChips(items: Chip[], filter: Filter): Chip[] {
  if (filter === "signed") return items.filter((i) => isCheckedStatus(i.status));
  if (filter === "unsigned") return items.filter((i) => !isCheckedStatus(i.status));
  return items;
}

export function CheckinPage() {
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<Filter>("all");
  const [busy, setBusy] = useState<string | null>(null);
  const [tokenResults, setTokenResults] = useState<CheckinResult[] | null>(null);
  const [scriptDialog, setScriptDialog] = useState<{ site: NewapiSite; script: string; pending: number; total: number } | null>(null);
  const [renewNotice, setRenewNotice] = useState<string | null>(null);

  const sitesQ = useQuery({ queryKey: checkinKeys.sites, queryFn: listSites });
  const settingsQ = useQuery({ queryKey: checkinKeys.settings, queryFn: getCheckinSettings });
  const cookieStatusQ = useQuery({
    queryKey: ["checkin", "cookie-status"],
    queryFn: getAnyrouterCheckinStatus,
    refetchInterval: (query) => query.state.data?.status.running
      ? 3000
      : settingsQ.data?.settings.anyrouter_auto ? 15000 : false,
  });
  const loginStatusQ = useQuery({
    queryKey: checkinKeys.loginStatus,
    queryFn: getLoginCheckinStatus,
    refetchInterval: (query) => query.state.data?.status.running
      ? 5000
      : settingsQ.data?.settings.agentrouter_auto ? 15000 : false,
  });
  const tokenAccountsQ = useQuery({ queryKey: checkinKeys.tokenAccounts, queryFn: listTokenAccounts });
  const loginAccountsQ = useQuery({ queryKey: checkinKeys.loginAccounts, queryFn: listLoginAccounts });
  const solverQ = useQuery({ queryKey: ["checkin", "turnstile-solver"], queryFn: getTurnstileSolver });

  const sites = sitesQ.data?.sites ?? [];
  const siteAccountsQ = useQuery({
    queryKey: ["checkin", "site-accounts-map", sites.map((s) => s.id)] as const,
    queryFn: async () => {
      const entries = await Promise.all(sites.map(async (s) => [s.id, (await listSiteAccounts(s.id)).accounts] as const));
      return Object.fromEntries(entries) as Record<string, SiteAccount[]>;
    },
    enabled: sitesQ.isSuccess,
  });
  const siteStatusesQ = useQuery({
    queryKey: ["checkin", "site-statuses", sites.map((s) => s.id)] as const,
    queryFn: async () => {
      const entries = await Promise.all(sites.map(async (s) => [s.id, (await getSiteCheckinStatus(s.id)).status] as const));
      return Object.fromEntries(entries);
    },
    enabled: sitesQ.isSuccess && sites.length > 0,
    refetchInterval: (query) => {
      const states = query.state.data as Record<string, { running: boolean }> | undefined;
      if (sites.some((site) => states?.[site.id]?.running)) return 5000;
      return sites.some((site) => settingsQ.data?.settings[`${site.id}_auto`]) ? 15000 : false;
    },
  });

  const settings = settingsQ.data?.settings;
  const tokenAccounts = tokenAccountsQ.data?.accounts ?? [];
  const loginAccounts = loginAccountsQ.data?.accounts ?? [];
  const cookieState = cookieStatusQ.data?.status;
  const loginState = loginStatusQ.data?.status;

  if (sitesQ.isError) return <ErrorState message={errorMessage(sitesQ.error, "站点加载失败")} onRetry={() => void sitesQ.refetch()} />;

  async function toggleSetting(patch: Parameters<typeof updateCheckinSettings>[0], successMsg: string) {
    try {
      await updateCheckinSettings(patch);
      await queryClient.invalidateQueries({ queryKey: checkinKeys.settings });
      toast.success(successMsg);
    } catch {
      toast.error("保存失败，界面已回滚");
    }
  }

  async function guard(name: string, fn: () => Promise<unknown>, doneMsg?: (r: unknown) => string) {
    if (busy) return;
    setBusy(name);
    try {
      const r = await fn();
      if (doneMsg) toast.success(doneMsg(r));
      await queryClient.invalidateQueries({ queryKey: ["checkin"] });
    } catch (err) {
      toast.error(errorMessage(err, "操作失败"));
    } finally {
      setBusy(null);
    }
  }

  async function onTokenCheckin() {
    if (busy) return;
    setBusy("token");
    try {
      const res = await checkinTokenAccounts();
      setTokenResults(res.results);
      toast.success(`签到完成：新签 ${res.summary.new_signed} · 成功 ${res.summary.success} / ${res.summary.total}`);
    } catch (err) {
      toast.error(errorMessage(err, "签到失败"));
    } finally {
      setBusy(null);
    }
  }

  async function onSiteCheckin(site: NewapiSite) {
    if (busy) return;
    setBusy(`site:${site.id}`);
    try {
      const ts = (await getSiteTurnstile(site.id)).turnstile;
      const accs = siteAccountsQ.data?.[site.id] ?? [];
      if (accs.length === 0) {
        toast.info(`没有 ${site.label} 账号`);
        return;
      }
      if (!ts.enabled) {
        if (window.confirm(`在 ${site.label} 执行服务器端签到？`)) {
          await startSiteCheckin(site.id);
          toast.success(`${site.label} 签到已启动`);
        }
        return;
      }
      // Turnstile 站点：配了打码平台就走服务器端（每日自动签到也是这条路径）；没配才用浏览器脚本
      if (solverQ.data?.solver.configured) {
        if (window.confirm(`${site.label} 已开启 Turnstile，将通过打码平台自动过验并在服务器端签到（每个账号消耗一次打码费用）。继续？`)) {
          await startSiteCheckin(site.id);
          toast.success(`${site.label} 签到已启动`);
        }
        return;
      }
      // 浏览器脚本：先跑 sync 剔除今日已签——token 一次性，替已签的取 token 是纯浪费
      const generated = await getSiteCheckinScript(site.id);
      if (generated.pending === 0) {
        toast.success(`${accs.length} 个账号今日都已签到，不用跑脚本 ✓`);
        await queryClient.invalidateQueries({ queryKey: ["checkin"] });
        return;
      }
      setScriptDialog({ site, script: generated.script, pending: generated.pending, total: generated.total });
    } catch (err) {
      toast.error(errorMessage(err, "签到失败"));
    } finally {
      setBusy(null);
      await queryClient.invalidateQueries({ queryKey: ["checkin"] });
    }
  }

  function progressBar(state: { running: boolean; total: number; done: number } | undefined) {
    if (!state?.running) return null;
    return (
      <div className="space-y-1.5">
        <div className="h-2 overflow-hidden rounded-full bg-secondary">
          <div className="h-full rounded-full bg-gradient-to-r from-[#3b82f6] via-[#a855f7] to-[#38bdf8] transition-all duration-500" style={{ width: `${state.total > 0 ? (state.done / state.total) * 100 : 0}%` }} />
        </div>
        <p className="font-data text-xs text-muted-foreground tabular-nums">{state.done} / {state.total}</p>
      </div>
    );
  }

  function chipList(accounts: Chip[]) {
    const shown = visibleChips(accounts, filter);
    if (shown.length === 0) {
      return (
        <div className="rounded-2xl border border-dashed border-border/80 px-4 py-5 text-center text-xs text-muted-foreground">
          {filter === "all" ? "暂无账号状态记录" : "当前筛选条件下没有匹配账号"}
        </div>
      );
    }
    const failedAccounts = shown.filter((a) => a.status === "failed" && a.message);
    return (
      <div className="space-y-2.5">
        <div className="flex flex-wrap gap-1.5">
          {shown.map((a, i) => (
            <span key={`${a.name}-${a.status}`} className="animate-in fade-in zoom-in-95 duration-300 fill-mode-both" style={{ animationDelay: `${Math.min(i, 12) * 30}ms` }}>
              <StatusChip name={a.name} status={a.status} message={a.message} />
            </span>
          ))}
        </div>
        {failedAccounts.length > 0 ? (
          <div className="space-y-1 rounded-2xl border border-checkin-failed/25 bg-checkin-failed/8 px-3.5 py-2.5">
            {failedAccounts.slice(0, 3).map((a) => (
              <p key={`err-${a.name}`} className="truncate text-[11px] text-checkin-failed" title={a.message}>
                <span className="font-semibold">{a.name}</span>：{a.message}
              </p>
            ))}
            {failedAccounts.length > 3 ? (
              <p className="text-[11px] text-checkin-failed/80">另有 {failedAccounts.length - 3} 个失败项，展开下方日志查看详情</p>
            ) : null}
          </div>
        ) : null}
      </div>
    );
  }

  const allTracked: Chip[] = [
    ...(cookieState?.accounts ?? []).map((a) => ({ name: a.name, status: a.status, message: a.message })),
    ...(loginState?.accounts ?? []).map((a) => ({ name: a.name, status: a.status, message: a.message })),
    ...sites.flatMap((site) => (siteStatusesQ.data?.[site.id]?.accounts ?? []).map((a) => ({ name: a.name, status: a.status, message: a.message }))),
  ];
  const signedTotal = allTracked.filter((a) => a.status === "signed" || a.status === "already").length;
  const failedTotal = allTracked.filter((a) => a.status === "failed").length;
  const pendingTotal = Math.max(0, allTracked.length - signedTotal - failedTotal);
  const autoEnabledCount = settings
    ? [Boolean(settings.anyrouter_auto), Boolean(settings.agentrouter_auto), ...sites.map((s) => Boolean(settings[`${s.id}_auto`]))].filter(Boolean).length
    : 0;
  const totalProviders = 2 + sites.length;
  const completionRate = allTracked.length > 0 ? Math.round((signedTotal / allTracked.length) * 100) : 0;
  const ringRadius = 42;
  const ringCircumference = 2 * Math.PI * ringRadius;
  const ringOffset = ringCircumference * (1 - completionRate / 100);

  function countStats(accounts: { status: Chip["status"] }[] | undefined) {
    const list = accounts ?? [];
    const signed = list.filter((a) => a.status === "signed" || a.status === "already").length;
    const failed = list.filter((a) => a.status === "failed").length;
    return { signed, failed, total: list.length };
  }

  const cookieStats = countStats(cookieState?.accounts);
  const loginStats = countStats(loginState?.accounts);

  const sitePulseItems = [
    { id: "card-anyrouter", label: "AnyRouter", dot: siteDotClass("cookie"), ...cookieStats, running: Boolean(cookieState?.running) },
    { id: "card-agentrouter", label: "AgentRouter", dot: siteDotClass("agentrouter"), ...loginStats, running: Boolean(loginState?.running) },
    ...sites.map((site) => {
      const st = siteStatusesQ.data?.[site.id];
      return { id: `card-site-${site.id}`, label: site.label, dot: siteDotClass(site.id), ...countStats(st?.accounts), running: Boolean(st?.running) };
    }),
  ];

  return (
    <div className="space-y-6">
      {/* Flagship Checkin Hero Stage */}
      <section className="apple-card motion-plasma-ring relative overflow-hidden p-7 sm:p-10">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-20 -top-24 h-72 w-72 rounded-full opacity-35 blur-[90px] dark:opacity-30"
          style={{ background: "radial-gradient(circle, #e8400d 0%, #d0b2ff 48%, transparent 72%)" }}
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-4 top-1/2 hidden -translate-y-1/2 select-none font-display text-[132px] font-bold leading-none tracking-[-0.04em] text-foreground/[0.035] dark:text-[#ffeed8]/[0.05] lg:block"
        >
          CHECKIN
        </div>

        <div className="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex flex-col gap-5 sm:flex-row sm:items-center">
            {/* Luminous Completion Ring */}
            <div className="relative flex size-[104px] shrink-0 items-center justify-center">
              <svg viewBox="0 0 100 100" className="size-full -rotate-90" aria-hidden="true">
                <defs>
                  <linearGradient id="checkin-ring-grad" x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0%" stopColor="#00d959" />
                    <stop offset="55%" stopColor="#38bdf8" />
                    <stop offset="100%" stopColor="#a855f7" />
                  </linearGradient>
                </defs>
                <circle cx="50" cy="50" r={ringRadius} fill="none" stroke="currentColor" strokeWidth="7" className="text-secondary" />
                <circle
                  cx="50"
                  cy="50"
                  r={ringRadius}
                  fill="none"
                  stroke="url(#checkin-ring-grad)"
                  strokeWidth="7"
                  strokeLinecap="round"
                  strokeDasharray={ringCircumference}
                  strokeDashoffset={ringOffset}
                  className="transition-[stroke-dashoffset] duration-700 ease-out"
                />
              </svg>
              <div className="absolute inset-0 flex flex-col items-center justify-center">
                <span className="font-display text-[22px] font-semibold tracking-[-0.02em] text-foreground tabular-nums">
                  <AnimatedNumber value={completionRate} />%
                </span>
                <span className="text-[10px] font-medium text-muted-foreground">完成率</span>
              </div>
            </div>

            <div className="max-w-xl">
              <span className="motion-plasma-ring inline-flex items-center gap-2 rounded-full bg-panel/90 px-3 py-1 text-[11px] font-semibold tracking-[0.04em] text-foreground">
                <span className="size-1.5 rounded-full bg-[#00d959] shadow-[0_0_8px_#00d959]" />
                CHECKHUB · 全站签到中枢
              </span>
              <h1 className="font-display apple-performance-text mt-2 text-[40px] font-semibold leading-[1.04] tracking-[-0.015em] tabular-nums sm:text-[52px]">
                {allTracked.length > 0 ? (
                  <>
                    <AnimatedNumber value={signedTotal} /> / {allTracked.length}
                  </>
                ) : (
                  "准备就绪"
                )}
              </h1>
              <p className="font-display mt-2.5 text-[15px] font-medium leading-[1.45] text-muted-foreground sm:text-[17px]">
                覆盖{" "}
                <span className="font-semibold text-foreground tabular-nums">{totalProviders}</span> 个站点分组，
                已开启{" "}
                <span className="font-semibold text-foreground tabular-nums">{autoEnabledCount}</span> 项每日自动签到
                {failedTotal > 0 ? (
                  <>
                    ，当前有 <span className="font-semibold text-checkin-failed tabular-nums">{failedTotal}</span> 个异常需关注
                  </>
                ) : (
                  "。"
                )}
              </p>
            </div>
          </div>

          <div className="flex shrink-0 flex-col items-start gap-2 lg:items-end">
            <Tabs value={filter} onValueChange={(v) => setFilter(v as Filter)}>
              <TabsList>
                <TabsTrigger value="all">全部 ({allTracked.length})</TabsTrigger>
                <TabsTrigger value="signed">已签 ({signedTotal})</TabsTrigger>
                <TabsTrigger value="unsigned">未签 ({pendingTotal + failedTotal})</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
        </div>

        <div className="relative z-10 mt-7 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <KpiCard variant="tile" label="今日已签" value={<AnimatedNumber value={signedTotal} />} sub="成功或已签账号" icon={CheckCircle2} iconClass="text-checkin-done" delay={0} />
          <KpiCard variant="tile" label="待签到" value={<AnimatedNumber value={pendingTotal} />} sub="尚未执行或进行中" icon={Clock} iconClass="text-checkin-pending" delay={60} />
          <KpiCard variant="tile" label="签到失败" value={<AnimatedNumber value={failedTotal} />} sub={failedTotal > 0 ? "卡片内已标出错误原因" : "全部运行正常"} icon={AlertTriangle} iconClass={failedTotal > 0 ? "text-checkin-failed" : "text-muted-foreground"} delay={120} />
          <KpiCard variant="tile" label="自动签到" value={`${autoEnabledCount} / ${totalProviders}`} sub="已启用定时任务分组" icon={Sparkles} iconClass="text-site-0" delay={180} />
        </div>

        {/* Quick-Jump Site Pulse Strip */}
        <div className="relative z-10 mt-5 flex flex-wrap items-center gap-2 border-t border-border/60 pt-5">
          <span className="mr-1 text-[11px] font-semibold tracking-[0.02em] text-muted-foreground">站点速览</span>
          {sitePulseItems.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => document.getElementById(item.id)?.scrollIntoView({ behavior: "smooth", block: "center" })}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border border-border/70 bg-panel/80 px-3 py-1 text-xs font-medium text-foreground transition-all duration-150 hover:-translate-y-px hover:border-foreground/25 hover:bg-secondary",
                item.running && "border-[#3b82f6]/40 bg-[#3b82f6]/10",
              )}
            >
              <span className={cn("size-1.5 rounded-full", item.dot, item.running && "animate-pulse")} aria-hidden="true" />
              <span>{item.label}</span>
              <span className={cn("font-data text-[11px] tabular-nums", item.failed > 0 ? "text-checkin-failed" : item.total > 0 && item.signed === item.total ? "text-checkin-done" : "text-muted-foreground")}>
                {item.total > 0 ? `${item.signed}/${item.total}` : "--"}
              </span>
            </button>
          ))}
        </div>
      </section>

      {renewNotice ? <p className="rounded-2xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-600 dark:text-amber-400">{renewNotice}</p> : null}
      {busy ? <LoadingState className="min-h-16" /> : null}

      <div className="grid gap-5 xl:grid-cols-2">
        <CheckinCard
          id="card-anyrouter"
          dotClassName={siteDotClass("cookie")}
          title="AnyRouter · 全部账号"
          subtitle={hasRunHistory(cookieState) ? finishedSummary(cookieState) : undefined}
          running={Boolean(cookieState?.running)}
          signedCount={cookieStats.signed}
          totalCount={cookieStats.total}
          failedCount={cookieStats.failed}
          actions={
            <>
              <Button size="sm" disabled={!!busy} onClick={() => void guard("cookie", startAnyrouterCheckin, () => "AnyRouter 签到已启动")}>
                {busy === "cookie" ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <Play className="size-3.5" aria-hidden="true" />}
                签到
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!!busy}
                onClick={() =>
                  void guard("renew", () => renewCookieAccounts(), (r) => {
                    const rr = r as { summary: { renewed: number; skipped: number; failed: number }; notice?: string };
                    setRenewNotice(rr.notice ?? null);
                    return `续期完成：成功 ${rr.summary.renewed} · 跳过 ${rr.summary.skipped} · 失败 ${rr.summary.failed}`;
                  })
                }
              >
                <RefreshCw className="size-3.5" aria-hidden="true" />
                Cookie 续期
              </Button>
            </>
          }
        >
          {settings ? (
            <AutoCheckinRow
              checked={Boolean(settings.anyrouter_auto)}
              onCheckedChange={(next) => void toggleSetting({ anyrouter_auto: next }, next ? "已开启自动签到" : "已关闭自动签到")}
              hint="按各账号设置的北京时间执行（默认 00:00）；相同时间会自动错开分批"
            />
          ) : null}
          {progressBar(cookieState)}
          {chipList((cookieState?.accounts ?? []).map((a) => ({ name: a.name, status: a.status, message: a.message })))}
          <CollapsibleLogs entries={cookieState?.logs} defaultOpen={Boolean(cookieState?.running)} />
        </CheckinCard>

        <CheckinCard
          id="card-anyrouter-token"
          dotClassName={siteDotClass("token")}
          title="AnyRouter · Token 账号"
          subtitle={`${tokenAccounts.length} 个账号 · 已纳入每日自动签到，也可手动触发`}
          signedCount={tokenResults ? tokenResults.filter((r) => r.success).length : undefined}
          totalCount={tokenResults ? tokenResults.length : undefined}
          failedCount={tokenResults ? tokenResults.filter((r) => !r.success).length : 0}
          actions={
            <Button size="sm" disabled={!!busy} onClick={() => void onTokenCheckin()}>
              {busy === "token" ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <Play className="size-3.5" aria-hidden="true" />}
              签到
            </Button>
          }
        >
          {tokenResults ? (
            <div className="flex flex-wrap gap-1.5">
              {tokenResults.map((r, i) => (
                <span key={`${r.name}-token-${i}`} className="animate-in fade-in zoom-in-95 duration-300 fill-mode-both" style={{ animationDelay: `${i * 35}ms` }}>
                  <StatusChip name={r.name} status={r.success ? (r.already_signed ? "already" : "signed") : "failed"} message={r.message} />
                </span>
              ))}
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-border/80 px-4 py-5 text-center text-xs text-muted-foreground">
              点「签到」执行一次；结果只在本次会话内展示
            </div>
          )}
        </CheckinCard>

        <CheckinCard
          id="card-agentrouter"
          dotClassName={siteDotClass("agentrouter")}
          title="AgentRouter · 账号密码"
          subtitle={hasRunHistory(loginState) ? (loginState.running ? runningSummary(loginState) : finishedSummary(loginState)) : `${loginAccounts.length} 个账号`}
          running={Boolean(loginState?.running)}
          signedCount={loginStats.signed}
          totalCount={loginStats.total}
          failedCount={loginStats.failed}
          actions={
            <>
              <Button size="sm" disabled={!!busy || loginState?.running} onClick={() => void guard("fast", startLoginCheckinFast, () => "一键全签已启动（约 1~2 分钟）")}>
                {busy === "fast" ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <Play className="size-3.5" aria-hidden="true" />}
                一键全签
              </Button>
              <Button variant="secondary" size="sm" disabled={!!busy || loginState?.running} onClick={() => void guard("slow", startLoginCheckinSlow, () => "缓慢签到已启动，可关闭页面")}>
                缓慢签到
              </Button>
              {loginState?.running ? (
                <Button variant="secondary" size="sm" onClick={() => void guard("stop", stopLoginCheckin, () => "已停止")}>
                  <Square className="size-3.5" aria-hidden="true" />
                  停止
                </Button>
              ) : null}
            </>
          }
        >
          {loginState?.running ? <p className="rounded-2xl bg-amber-500/10 px-3.5 py-2 text-xs text-amber-600 dark:text-amber-400">签到进行中，一键全签与缓慢模式互斥</p> : null}
          {settings ? (
            <>
              <AutoCheckinRow
                checked={Boolean(settings.agentrouter_auto)}
                onCheckedChange={(next) => void toggleSetting({ agentrouter_auto: next }, next ? "已开启自动签到" : "已关闭自动签到")}
                hint="按各账号设置的北京时间启动；账号之间继续按缓慢模式间隔签到"
              />
              <div className="apple-proof-tile flex flex-wrap items-center gap-2.5 p-4">
                <span className="text-xs text-muted-foreground">缓慢模式账号间隔（分钟，1~1440）</span>
                <Input
                  type="number"
                  min={1}
                  max={1440}
                  defaultValue={String(settings.agentrouter_gap_min)}
                  className="h-8 w-20 text-xs"
                  onBlur={(e) => {
                    const v = Number(e.target.value);
                    if (!Number.isFinite(v) || v < 1 || v > 1440) {
                      toast.error("间隔必须在 1~1440 分钟之间");
                      e.target.value = String(settings.agentrouter_gap_min);
                      return;
                    }
                    void toggleSetting({ agentrouter_gap_min: v }, `间隔下限已保存为 ${v} 分钟`);
                  }}
                />
                <span className="text-xs text-muted-foreground">~</span>
                <Input
                  type="number"
                  min={1}
                  max={1440}
                  defaultValue={String(settings.agentrouter_gap_max)}
                  className="h-8 w-20 text-xs"
                  onBlur={(e) => {
                    const v = Number(e.target.value);
                    if (!Number.isFinite(v) || v < 1 || v > 1440) {
                      toast.error("间隔必须在 1~1440 分钟之间");
                      e.target.value = String(settings.agentrouter_gap_max);
                      return;
                    }
                    void toggleSetting({ agentrouter_gap_max: v }, `间隔上限已保存为 ${v} 分钟`);
                  }}
                />
              </div>
            </>
          ) : null}
          {progressBar(loginState)}
          {chipList((loginState?.accounts ?? []).map((a) => ({ name: a.name, status: a.status, message: a.message })))}
          <CollapsibleLogs entries={loginState?.logs} defaultOpen={Boolean(loginState?.running)} />
        </CheckinCard>

        {sites.map((site) => {
          const state = siteStatusesQ.data?.[site.id];
          const count = siteAccountsQ.data?.[site.id]?.length ?? 0;
          const st = countStats(state?.accounts);
          const defaultCheckinHour = site.checkin_hour ?? (site.type === "chatflows" ? 12 : 0);
          const defaultCheckinTime = `${String(defaultCheckinHour).padStart(2, "0")}:00`;
          return (
            <CheckinCard
              key={site.id}
              id={`card-site-${site.id}`}
              dotClassName={siteDotClass(site.id)}
              title={site.label}
              subtitle={hasRunHistory(state) ? (state.running ? runningSummary(state) : finishedSummary(state)) : `${count} 个账号`}
              running={Boolean(state?.running)}
              signedCount={st.signed}
              totalCount={st.total}
              failedCount={st.failed}
              actions={
                <Button size="sm" disabled={!!busy} onClick={() => void onSiteCheckin(site)}>
                  {busy === `site:${site.id}` ? <Loader2 className="size-4 animate-spin" aria-hidden="true" /> : <Play className="size-3.5" aria-hidden="true" />}
                  签到
                </Button>
              }
            >
              {settings ? (
                <AutoCheckinRow
                  hour={defaultCheckinHour}
                  checked={Boolean(settings[`${site.id}_auto`])}
                  onCheckedChange={(next) => void toggleSetting({ [`${site.id}_auto`]: next }, next ? `已开启 ${site.label} 自动签到` : `已关闭 ${site.label} 自动签到`)}
                  hint={
                    isMengmaSite(site)
                      ? `按账号设置的北京时间签到（默认 ${defaultCheckinTime}）；盲盒自动开盒只使用签到赠送次数，不扣账户余额`
                      : isFreeggSite(site)
                      ? `按账号设置的北京时间访问 /profile（默认 ${defaultCheckinTime}）；余额增长才确认签到成功，无需打码平台，网页登录 Cookie 自动续期，相同时间自动错开分批`
                      : site.type === "chatflows"
                      ? `按账号设置的北京时间签到（默认 ${defaultCheckinTime}）；网页登录 Token 可自动续期，相同时间自动错开分批`
                      : site.type === "sub2api"
                      ? `按账号设置的北京时间签到（默认 ${defaultCheckinTime}）；登录 Token 可自动续期，需要验证时使用已配置的打码平台，相同时间自动错开分批`
                      : solverQ.data?.solver.configured
                      ? `按账号设置的北京时间签到（默认 ${defaultCheckinTime}）；Turnstile 站点自动打码过验，相同时间自动错开分批`
                      : `按账号设置的北京时间签到（默认 ${defaultCheckinTime}）；开启 Turnstile 的站点需配置打码平台（设置页）或手动浏览器签到，相同时间自动错开分批`
                  }
                />
              ) : null}
              {progressBar(state)}
              {state?.accounts ? (
                chipList(state.accounts.map((a) => ({ name: a.name, status: a.status, message: a.message })))
              ) : (
                <div className="rounded-2xl border border-dashed border-border/80 px-4 py-5 text-center text-xs text-muted-foreground">
                  尚未签到过
                </div>
              )}
              <CollapsibleLogs entries={state?.logs} defaultOpen={Boolean(state?.running)} />
              {site.type === "sub2api" && site.lottery_supported ? <LotteryPanel site={site} /> : null}
            </CheckinCard>
          );
        })}
      </div>

      {scriptDialog ? (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs" role="dialog" aria-modal="true">
          <div className="apple-card w-full max-w-xl animate-in fade-in zoom-in-95 space-y-4 border border-border p-6 sm:p-7 duration-300">
            <div className="flex items-center gap-2">
              <Terminal className="size-4" aria-hidden="true" />
              <h2 className="font-display text-[19px] font-semibold tracking-[-0.003em]">{scriptDialog.site.label} · 浏览器签到脚本</h2>
              <Badge variant="secondary" className="text-[11px]">Turnstile</Badge>
            </div>
            <ol className="list-decimal space-y-1 pl-5 text-xs text-muted-foreground">
              <li>在浏览器新标签页打开 <span className="font-data text-foreground">{siteCheckinPage(scriptDialog.site)}</span> 并登录任意一个账号</li>
              <li>按 F12 打开控制台（Console），粘贴下面的脚本并回车</li>
              <li>右下角出现 Turnstile 滑块，等它自动完成；{scriptDialog.pending} 个账号会逐个签到</li>
              <li>跑完回这里点「同步状态」核对结果</li>
            </ol>
            <p className="text-[11px] text-muted-foreground">
              脚本不带 cookie（credentials:omit），用的是各账号自己的 access_token；今日已签的 {scriptDialog.total - scriptDialog.pending} 个账号已剔除
            </p>
            <textarea
              readOnly
              value={scriptDialog.script}
              rows={10}
              className="font-data w-full rounded-2xl border border-border bg-panel p-3.5 text-[11px] text-foreground"
              onFocus={(e) => e.currentTarget.select()}
            />
            <div className="flex flex-wrap justify-end gap-2">
              <Button variant="secondary" onClick={() => void guard("sync", () => syncSiteCheckin(scriptDialog.site.id), () => "同步完成")}>
                <RefreshCw className="size-3.5" aria-hidden="true" />
                同步状态
              </Button>
              <Button
                onClick={() => {
                  void navigator.clipboard?.writeText(scriptDialog.script).then(
                    () => toast.success("脚本已复制，去站点控制台粘贴执行"),
                    () => toast.error("复制失败，请手动全选复制（点击文本框会自动全选）"),
                  );
                }}
              >
                <Copy className="size-3.5" aria-hidden="true" />
                复制脚本
              </Button>
              <Button variant="ghost" onClick={() => setScriptDialog(null)}>关闭</Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
