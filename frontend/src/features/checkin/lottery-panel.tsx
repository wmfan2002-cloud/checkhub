import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Coins, Loader2, Play, RefreshCw, Square } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { getLotteryStatus, startLottery, stopLottery, updateLotterySettings } from "@/features/checkin/checkin-api";
import { errorMessage } from "@/features/checkin/checkin-format";
import type { NewapiSite } from "@/types";

export function LotteryPanel({ site }: { site: NewapiSite }) {
  const [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["checkin", "lottery", site.id],
    queryFn: () => getLotteryStatus(site.id),
    refetchInterval: (q) => q.state.data?.state.running ? 2000 : false,
  });
  const settings = query.data?.settings;
  const state = query.data?.state;
  const blindbox = settings?.mode === "blindbox";
  const accounts = Object.entries(state?.accounts ?? {});
  const paidWon = accounts.reduce((sum, [, a]) => sum + a.paid_won, 0);

  async function perform(task: () => Promise<unknown>, message: string) {
    setBusy(true);
    try { await task(); await query.refetch(); toast.success(message); }
    catch (error) { toast.error(errorMessage(error, "抽奖操作失败")); }
    finally { setBusy(false); }
  }

  return (
    <section className="apple-proof-tile space-y-3 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <Label>{blindbox ? "有签到赠送次数时自动开盲盒" : `每日 ${settings?.schedule_hour ?? 12} 点自动抽奖`}</Label>
          <p className="text-xs text-muted-foreground">
            {blindbox
              ? `只消耗签到赠送的开盒次数，不扣账户余额；本周期最多开启 ${settings?.max_daily_draws ?? 10} 次`
              : `优先使用赠券，之后消耗免费额度；当日最多 ${settings?.max_daily_draws ?? 10} 次，余额不足时停止`}
          </p>
        </div>
        <Switch checked={Boolean(settings?.enabled)} disabled={busy || !settings} onCheckedChange={(enabled) => void perform(() => updateLotterySettings(site.id, { enabled }), enabled ? "自动抽奖已开启" : "自动抽奖已关闭")} />
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={busy || state?.running} onClick={() => void perform(() => startLottery(site.id), blindbox ? "盲盒已启动" : "抽奖已启动")}>
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : <Play className="size-3.5" />} {blindbox ? "开盲盒" : "抽奖"}
        </Button>
        <Button size="sm" variant="secondary" disabled={busy || !state?.running} onClick={() => void perform(() => stopLottery(site.id), "已请求停止抽奖")}><Square className="size-3.5" /> 停止</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void perform(() => getLotteryStatus(site.id, true), "抽奖状态已刷新")}><RefreshCw className="size-3.5" /> 刷新</Button>
        {settings ? <div className="flex items-center gap-2 text-xs text-muted-foreground">
          <span>每日最多</span>
          <Input key={settings.max_daily_draws} type="number" min={1} max={100} defaultValue={settings.max_daily_draws} className="h-7 w-16 text-xs" onBlur={(event) => {
            const value = Number(event.target.value);
            if (!Number.isInteger(value) || value < 1 || value > 100) { event.target.value = String(settings.max_daily_draws); toast.error("次数必须为 1~100"); return; }
            if (value !== settings.max_daily_draws) void perform(() => updateLotterySettings(site.id, { max_daily_draws: value }), "抽奖次数上限已保存");
          }} /><span>次</span>
        </div> : null}
      </div>
      <p className="flex items-center gap-1 text-xs text-muted-foreground"><Coins className="size-3.5" /> {blindbox ? "盲盒获得余额" : "已获付费额度"} ${paidWon.toFixed(2)}{query.data?.next_run_at && settings?.enabled ? ` · 下次 ${new Date(query.data.next_run_at).toLocaleString()}` : ""}</p>
      {query.isError ? <p className="text-xs text-destructive">{errorMessage(query.error, "抽奖状态加载失败")}</p> : null}
      {accounts.map(([name, account]) => <p key={name} className="text-xs"><span className="font-medium">{name}</span><span className="ml-2 text-muted-foreground">{account.message} · {blindbox ? `开盒 ${account.draws} 次 · 消耗赠送次数 ${account.chance_used ?? account.draws} · 获得余额 $${account.paid_won.toFixed(2)}` : `抽 ${account.draws} 次 · 赠券 ${account.bonus_used} · 消耗免费额度 $${account.free_spent.toFixed(2)} · 获付费额度 $${account.paid_won.toFixed(2)}`}</span></p>)}
      {state?.logs.length ? <div className="max-h-24 overflow-y-auto rounded-2xl border border-border/60 bg-card/70 p-3">
        {state.logs.slice(-5).reverse().map((log, index) => <p key={`${log.time}-${index}`} className="font-data text-[11px] text-muted-foreground">{log.time} {log.message}</p>)}
      </div> : null}
    </section>
  );
}
