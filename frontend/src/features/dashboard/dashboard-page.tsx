import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { Cell, Pie, PieChart } from "recharts";
import { Link } from "react-router-dom";
import { CalendarCheck, ChevronRight, Coins, Flame, Wallet } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart";
import { ErrorState, LoadingState } from "@/shared/components/data-state";
import { KpiCard } from "@/shared/components/kpi-card";
import { KpiSkeleton } from "@/shared/components/skeleton";
import { siteDotClass } from "@/shared/lib/site-color";
import { cn } from "@/shared/lib/cn";
import { apiGet } from "@/shared/api/client";
import type { CheckinStatusResponse, UsageHistory } from "@/types";

import { UsageTrend } from "@/features/usage/usage-trend";
import { computeUsageStats, healthLevel, healthLabel, healthTextClass } from "@/features/usage/usage-stats";
import { getAnyrouterCheckinStatus } from "@/features/checkin/checkin-api";
import { StatusChip } from "@/features/checkin/checkin-card";
import { isCheckedStatus, errorMessage } from "@/features/checkin/checkin-format";

const PROVIDER_PALETTE = [
  { light: "#0071e3", dark: "#2997ff" },
  { light: "#8944ab", dark: "#bf5af2" },
  { light: "#d30f45", dark: "#ff375f" },
  { light: "#0071a4", dark: "#64d2ff" },
  { light: "#3634a3", dark: "#5e5ce6" },
  { light: "#c93400", dark: "#ff9f0a" },
];

const money = (v: number | null | undefined) => (v === null || v === undefined ? "--" : `$${v.toFixed(2)}`);

export function DashboardPage() {
  const historyQ = useQuery({ queryKey: ["usage", "history"], queryFn: () => apiGet<UsageHistory>("/usage/history") });
  const loginStatusQ = useQuery({ queryKey: ["checkin", "login-status"], queryFn: () => apiGet<CheckinStatusResponse>("/login-accounts/checkin/status"), retry: false });
  const cookieStatusQ = useQuery({ queryKey: ["checkin", "cookie-status-machine"], queryFn: getAnyrouterCheckinStatus, retry: false });

  const stats = useMemo(() => (historyQ.data ? computeUsageStats(historyQ.data) : null), [historyQ.data]);

  const chipAccounts = useMemo(() => {
    const out: { provider: string; name: string; status: Parameters<typeof isCheckedStatus>[0]; message: string }[] = [];
    for (const [provider, resp] of [["provider", cookieStatusQ.data], ["agentrouter", loginStatusQ.data]] as const) {
      for (const a of resp?.status.accounts ?? []) out.push({ provider, name: a.name, status: a.status, message: a.message });
    }
    return out;
  }, [cookieStatusQ.data, loginStatusQ.data]);

  const signedCount = chipAccounts.filter((a) => isCheckedStatus(a.status)).length;
  const today = stats?.days[stats.days.length - 1];
  const totalBalance = today?.balance ?? 0;
  const todaySpend = today?.spend ?? 0;

  const pieConfig = useMemo<ChartConfig>(() => {
    const config: ChartConfig = {};
    stats?.providers.forEach((p, i) => {
      const pair = PROVIDER_PALETTE[i % PROVIDER_PALETTE.length]!;
      config[p.provider] = { label: p.provider, theme: pair };
    });
    return config;
  }, [stats]);

  const attention = useMemo(() => (stats ? stats.accounts.filter((a) => healthLevel(a) !== "ok" && healthLevel(a) !== "idle") : []), [stats]);

  if (historyQ.isError) return <ErrorState message={errorMessage(historyQ.error, "用量数据加载失败")} onRetry={() => void historyQ.refetch()} />;

  return (
    <div className="space-y-6">
      {/* Sculptural Hero Stage */}
      <section className="apple-card relative overflow-hidden p-7 sm:p-10">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -right-4 top-1/2 hidden -translate-y-1/2 select-none font-display text-[160px] font-bold leading-none tracking-[-0.04em] text-foreground/[0.035] dark:text-[#2997ff]/[0.06] md:block"
        >
          API
        </div>

        <div className="relative z-10 flex flex-col gap-6 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <p className="font-display text-[13px] font-semibold tracking-[0.011em] text-muted-foreground">
              多站点资产总览
            </p>
            <h1 className="font-display apple-performance-text mt-2 text-[44px] font-semibold leading-[1.04] tracking-[-0.015em] tabular-nums sm:text-[60px]">
              {historyQ.isLoading ? "--" : money(totalBalance)}
            </h1>
            <p className="font-display mt-3 text-[17px] font-medium leading-[1.4] text-muted-foreground sm:text-[19px]">
              聚合全部站点的实时余额与签到状态。今日消耗{" "}
              <span className="font-semibold text-foreground tabular-nums">{money(todaySpend)}</span>，
              {chipAccounts.length > 0 ? (
                <>
                  已完成{" "}
                  <span className="font-semibold text-foreground tabular-nums">
                    {signedCount} / {chipAccounts.length}
                  </span>{" "}
                  个账号签到。
                </>
              ) : (
                "前往签到中心即可一键执行今日签到。"
              )}
            </p>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-3">
            <Button size="lg" asChild>
              <Link to="/checkin">立即签到</Link>
            </Button>
            <Button variant="link" asChild className="text-[15px] font-normal">
              <Link to="/accounts" className="inline-flex items-center gap-0.5">
                管理账号
                <ChevronRight className="size-4" />
              </Link>
            </Button>
          </div>
        </div>

        <div className="relative z-10 mt-8 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {historyQ.isLoading ? (
            <>
              <KpiSkeleton /><KpiSkeleton /><KpiSkeleton /><KpiSkeleton />
            </>
          ) : (
            <>
              <KpiCard variant="tile" label="总余额" value={money(totalBalance)} sub="全部站点合计" icon={Coins} iconClass="text-site-0" href="/accounts" delay={0} />
              <KpiCard variant="tile" label="今日消耗" value={money(todaySpend)} sub="相对当日首次快照" icon={Flame} iconClass="text-site-1" href="/usage" delay={60} />
              <KpiCard variant="tile" label="今日签到" value={chipAccounts.length > 0 ? `${signedCount} / ${chipAccounts.length}` : "--"} sub="已签到 / 总数" icon={CalendarCheck} iconClass="text-checkin-done" href="/checkin" delay={120} />
              <KpiCard variant="tile" label="账号 / 站点" value={`${stats?.accounts.length ?? 0} / ${stats?.providers.length ?? 0}`} sub="覆盖的站点与账号" icon={Wallet} iconClass="text-site-3" href="/sites" delay={180} />
            </>
          )}
        </div>
      </section>

      <div className="grid items-stretch gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(300px,1fr)]">
        <UsageTrend days={stats ? stats.days.slice(-30) : []} loading={historyQ.isLoading} title="近 30 日趋势" />
        <section className="apple-card p-6 sm:p-8">
          <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">站点余额分布</h2>
          <div className="mt-5">
            {stats && stats.providers.length > 0 ? (
              <>
                <ChartContainer config={pieConfig} className="mx-auto aspect-square max-h-[200px]">
                  <PieChart>
                    <ChartTooltip cursor={false} content={<ChartTooltipContent className="w-40" nameKey="name" />} />
                    <Pie data={stats.providers} dataKey="balance" nameKey="provider" innerRadius={50} outerRadius={76} paddingAngle={2} strokeWidth={2}>
                      {stats.providers.map((p) => (
                        <Cell key={p.provider} fill={`var(--color-${p.provider})`} />
                      ))}
                    </Pie>
                  </PieChart>
                </ChartContainer>
                <div className="mt-3 space-y-1.5">
                  {stats.providers.map((p) => (
                    <div key={p.provider} className="flex items-center justify-between text-xs">
                      <span className="flex items-center gap-2 text-muted-foreground">
                        <span className={siteDotClass(p.provider)} aria-hidden="true" />
                        <span className="font-medium text-foreground">{p.provider}</span>
                      </span>
                      <span className="font-data tabular-nums">{money(p.balance)}</span>
                    </div>
                  ))}
                </div>
              </>
            ) : historyQ.isLoading ? (
              <LoadingState className="min-h-32" />
            ) : null}
          </div>
        </section>
      </div>

      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,3fr)_minmax(300px,1fr)]">
        <section className="apple-card p-6 sm:p-8">
          <div className="flex min-h-8 items-center justify-between gap-3">
            <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">签到状态速览</h2>
            <Button variant="link" size="sm" asChild className="text-[13px]">
              <Link to="/checkin" className="inline-flex items-center gap-0.5">
                签到中心
                <ChevronRight className="size-3.5" />
              </Link>
            </Button>
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {chipAccounts.length > 0 ? (
              chipAccounts.map((a, i) => (
                <span key={`${a.provider}-${a.name}-${a.status}`} className="animate-in fade-in zoom-in-95 duration-300 fill-mode-both" style={{ animationDelay: `${i * 35}ms` }}>
                  <StatusChip name={a.name} status={a.status} message={a.message} />
                </span>
              ))
            ) : (
              <p className="text-xs text-muted-foreground">暂无签到记录——去签到中心跑一次就有了</p>
            )}
          </div>
        </section>

        <section className="apple-card p-6 sm:p-8">
          <div className="flex min-h-8 items-center justify-between gap-3">
            <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">余额告警</h2>
            <Button variant="link" size="sm" asChild className="text-[13px]">
              <Link to="/usage" className="inline-flex items-center gap-0.5">
                用量分析
                <ChevronRight className="size-3.5" />
              </Link>
            </Button>
          </div>
          <div className="mt-4 flex flex-col gap-2">
            {attention.length > 0 ? (
              attention.map((a) => {
                const level = healthLevel(a);
                return (
                  <div key={a.key} className="flex items-center justify-between text-xs">
                    <span className="flex min-w-0 items-center gap-1.5">
                      <span className={siteDotClass(a.provider)} aria-hidden="true" />
                      <span className="truncate">{a.name}</span>
                    </span>
                    <span className={cn("shrink-0 font-data tabular-nums", healthTextClass[level])}>
                      {money(a.balance)} · {healthLabel[level]}
                    </span>
                  </div>
                );
              })
            ) : (
              <p className="text-xs text-checkin-done">全部账号余额健康 ✓</p>
            )}
          </div>
        </section>
      </div>

      <section className="apple-card p-6 sm:p-8">
        <div className="flex min-h-8 items-center justify-between gap-3">
          <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">账号余额明细</h2>
          <Button variant="link" size="sm" asChild className="text-[13px]">
            <Link to="/accounts" className="inline-flex items-center gap-0.5">
              账号管理
              <ChevronRight className="size-3.5" />
            </Link>
          </Button>
        </div>
        <p className="mt-1.5 text-xs text-muted-foreground">来自每日快照的最新数据，无需手动查询</p>
        <div className="mt-4">
          {stats && stats.accounts.length > 0 ? (
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <TableHead>站点</TableHead>
                  <TableHead>账号</TableHead>
                  <TableHead className="text-right">余额</TableHead>
                  <TableHead className="text-right">今日用量</TableHead>
                  <TableHead className="text-right">日均消耗</TableHead>
                  <TableHead className="text-right">预计剩余</TableHead>
                  <TableHead>状态</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {stats.accounts.map((a, i) => {
                  const level = healthLevel(a);
                  const lastDay = stats.days[stats.days.length - 1];
                  const dayEntry = lastDay ? historyQ.data?.history[lastDay.date]?.[a.key] : undefined;
                  const todayUsed = dayEntry ? dayEntry.used - dayEntry.used0 : null;
                  return (
                    <TableRow key={a.key} className="animate-in fade-in slide-in-from-bottom-1 fill-mode-both duration-300" style={{ animationDelay: `${Math.min(i, 10) * 30}ms` }}>
                      <TableCell>
                        <span className="flex items-center gap-1.5 text-xs">
                          <span className={siteDotClass(a.provider)} aria-hidden="true" />
                          {a.provider}
                        </span>
                      </TableCell>
                      <TableCell className="text-xs font-medium">{a.name}</TableCell>
                      <TableCell className={cn("text-right font-data text-xs tabular-nums", a.balance < 10 && "text-balance-low")}>{money(a.balance)}</TableCell>
                      <TableCell className="text-right font-data text-xs tabular-nums">{todayUsed === null ? "--" : money(Math.max(0, todayUsed))}</TableCell>
                      <TableCell className="text-right font-data text-xs tabular-nums">{money(a.burnRate7)}</TableCell>
                      <TableCell className="text-right font-data text-xs tabular-nums">{a.daysLeft === null ? "∞" : `${Math.max(0, Math.floor(a.daysLeft))} 天`}</TableCell>
                      <TableCell>
                        <span className={cn("text-xs", healthTextClass[level])}>{healthLabel[level]}</span>
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          ) : historyQ.isLoading ? (
            <LoadingState className="min-h-24" />
          ) : (
            <p className="text-xs text-muted-foreground">暂无用量数据——先跑一次「查询余额」生成快照</p>
          )}
        </div>
      </section>

      <section className="apple-card p-6 sm:p-8">
        <div className="flex min-h-8 items-center justify-between gap-3">
          <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">最近签到日志</h2>
          <Button variant="link" size="sm" asChild className="text-[13px]">
            <Link to="/checkin" className="inline-flex items-center gap-0.5">
              签到中心
              <ChevronRight className="size-3.5" />
            </Link>
          </Button>
        </div>
        <div className="mt-4 grid gap-4 xl:grid-cols-2">
          {[
            { label: "AgentRouter", logs: loginStatusQ.data?.status.logs ?? [], tone: "text-site-1" },
            { label: "Cookie 账号", logs: cookieStatusQ.data?.status.logs ?? [], tone: "text-site-0" },
          ].map((src) => (
            <div key={src.label} className="apple-proof-tile max-h-48 space-y-1 overflow-y-auto p-4">
              <p className={cn("sticky top-0 bg-tile/95 pb-1.5 text-xs font-semibold backdrop-blur-xs", src.tone)}>{src.label}</p>
              {src.logs.length > 0 ? (
                src.logs.slice(-8).reverse().map((l, i) => (
                  <p key={`${src.label}-${l.time}-${i}`} className="animate-in fade-in px-1 font-data text-[11px] text-muted-foreground duration-200" style={{ animationDelay: `${i * 30}ms` }}>
                    <span className="mr-1.5 opacity-60">{l.time}</span>
                    {l.message}
                  </p>
                ))
              ) : (
                <p className="px-1 text-[11px] text-muted-foreground">暂无日志</p>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
