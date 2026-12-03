import { ChevronDown, Clock, Terminal } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { isCheckedStatus, statusDotClass, statusLabel, statusToneClass } from "@/features/checkin/checkin-format";
import { cn } from "@/shared/lib/cn";
import type { CheckinAccountRunStatus } from "@/types";

/** 每个 provider 分组共用的卡片外壳：色点 + 标题 + 完成度徽章 + 顶部进度条 + 动作区 + 内容 */
export function CheckinCard({
  id,
  dotClassName,
  title,
  subtitle,
  running = false,
  signedCount,
  totalCount,
  failedCount = 0,
  actions,
  children,
}: {
  id?: string;
  dotClassName: string;
  title: string;
  subtitle?: string;
  running?: boolean;
  signedCount?: number;
  totalCount?: number;
  failedCount?: number;
  actions?: ReactNode;
  children: ReactNode;
}) {
  const hasCounts = typeof signedCount === "number" && typeof totalCount === "number" && totalCount > 0;
  const pct = hasCounts ? Math.min(100, Math.round((signedCount / totalCount) * 100)) : 0;
  const allDone = hasCounts && signedCount === totalCount && failedCount === 0;

  return (
    <section
      id={id}
      className={cn(
        "apple-card group relative flex flex-col overflow-hidden transition-all duration-300 hover:border-foreground/15 dark:hover:border-white/18",
        running && "motion-plasma-ring",
      )}
    >
      {/* Subtle top completion accent line */}
      {hasCounts ? (
        <div className="h-[3px] w-full bg-secondary/70">
          <div
            className={cn(
              "h-full transition-all duration-700 ease-out",
              running
                ? "bg-gradient-to-r from-[#3b82f6] via-[#a855f7] to-[#38bdf8]"
                : failedCount > 0
                ? "bg-gradient-to-r from-checkin-done via-checkin-pending to-checkin-failed"
                : allDone
                ? "bg-checkin-done"
                : "bg-[#3b82f6]",
            )}
            style={{ width: `${pct}%` }}
          />
        </div>
      ) : null}

      <div className="flex flex-col gap-3 border-b border-border/60 px-5 py-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <span className="relative flex size-3 shrink-0 items-center justify-center">
            {running ? <span className={cn("absolute inline-flex size-full animate-ping rounded-full opacity-75", dotClassName)} /> : null}
            <span className={cn("relative size-2.5 rounded-full", dotClassName)} aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-display truncate text-[18px] font-semibold tracking-[-0.01em] text-foreground">{title}</h2>
              {running ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-[#3b82f6]/15 px-2 py-0.5 text-[11px] font-medium text-link">
                  <span className="size-1.5 animate-pulse rounded-full bg-link" />
                  运行中
                </span>
              ) : allDone ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-checkin-done/12 px-2 py-0.5 text-[11px] font-medium text-checkin-done">
                  已全签 {signedCount}/{totalCount}
                </span>
              ) : failedCount > 0 ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-checkin-failed/12 px-2 py-0.5 text-[11px] font-medium text-checkin-failed">
                  {failedCount} 项异常
                </span>
              ) : hasCounts ? (
                <span className="inline-flex items-center rounded-full bg-secondary px-2 py-0.5 font-data text-[11px] font-medium text-muted-foreground tabular-nums">
                  {signedCount}/{totalCount}
                </span>
              ) : null}
            </div>
            {subtitle ? <p className="mt-0.5 truncate text-xs text-muted-foreground">{subtitle}</p> : null}
          </div>
        </div>
        {actions ? <div className="flex shrink-0 flex-wrap items-center gap-1.5">{actions}</div> : null}
      </div>
      <div className="flex flex-1 flex-col gap-3.5 px-5 py-4 sm:px-6 sm:py-5">{children}</div>
    </section>
  );
}

/** 每日自动签到开关行；更紧凑且带定时徽标 */
export function AutoCheckinRow({
  checked,
  onCheckedChange,
  disabled,
  warning,
  hint,
  hour = 0,
}: {
  checked: boolean;
  onCheckedChange: (next: boolean) => void;
  disabled?: boolean;
  warning?: string;
  hint?: string;
  hour?: number;
}) {
  return (
    <div className="apple-proof-tile flex items-center justify-between gap-3 rounded-[18px] px-4 py-3">
      <div className="min-w-0 space-y-0.5">
        <div className="flex items-center gap-2">
          <Label className="text-[13px] font-medium text-foreground">自动签到</Label>
          <span className="inline-flex items-center gap-1 rounded-full bg-secondary px-2 py-0.5 font-data text-[10px] font-medium text-muted-foreground">
            <Clock className="size-2.5" aria-hidden="true" />
            默认 {String(hour).padStart(2, "0")}:00
          </span>
        </div>
        <p className={cn("line-clamp-2 text-[11px] leading-relaxed", warning ? "text-amber-600 dark:text-amber-400" : "text-muted-foreground")}>
          {warning ?? hint ?? "关闭后仅停止自动触发，手动签到不受影响"}
        </p>
      </div>
      <Switch checked={checked} disabled={disabled} onCheckedChange={onCheckedChange} />
    </div>
  );
}

/**
 * 账号状态徽标：语义色浅底 + 细边框 + 状态光点，悬浮展示详细回执。
 */
export function StatusChip({
  name,
  status,
  message,
  className,
}: {
  name: string;
  status: CheckinAccountRunStatus;
  message?: string | null;
  className?: string;
}) {
  const checked = isCheckedStatus(status);
  const failed = status === "failed";
  return (
    <span
      title={message ? `${name} · ${statusLabel(status)}：${message}` : `${name} · ${statusLabel(status)}`}
      className={cn(
        "inline-flex animate-in items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition-transform duration-200 hover:-translate-y-px fade-in zoom-in-95",
        checked
          ? "border-checkin-done/25 bg-checkin-done/10"
          : failed
          ? "border-checkin-failed/30 bg-checkin-failed/10"
          : "border-checkin-pending/25 bg-checkin-pending/10",
        statusToneClass(status),
        className,
      )}
    >
      <span
        className={cn(
          "size-1.5 shrink-0 rounded-full",
          statusDotClass(status),
          checked && "shadow-[0_0_6px_var(--checkin-done)]",
          failed && "shadow-[0_0_6px_var(--checkin-failed)]",
        )}
        aria-hidden="true"
      />
      <span className="max-w-[160px] truncate">{name}</span>
    </span>
  );
}

/** 可折叠日志抽屉：默认收起保持卡片清爽，运行中自动展开 */
export function CollapsibleLogs({
  entries,
  defaultOpen = false,
}: {
  entries: { time: string; message: string }[] | undefined;
  defaultOpen?: boolean;
}) {
  const [manualOpen, setManualOpen] = useState<boolean | null>(null);
  const isOpen = manualOpen ?? defaultOpen;

  if (!entries || entries.length === 0) return null;
  const recent = entries.slice(-10).reverse();

  return (
    <div className="mt-auto pt-1">
      <button
        type="button"
        onClick={() => setManualOpen(!isOpen)}
        className="flex w-full items-center justify-between rounded-xl px-2.5 py-1.5 text-[11px] font-medium text-muted-foreground transition-colors hover:bg-secondary/70 hover:text-foreground"
        aria-expanded={isOpen}
      >
        <span className="inline-flex items-center gap-1.5">
          <Terminal className="size-3" aria-hidden="true" />
          执行日志（{entries.length}）
        </span>
        <ChevronDown className={cn("size-3.5 transition-transform duration-200", isOpen && "rotate-180")} aria-hidden="true" />
      </button>
      {isOpen ? (
        <div className="apple-proof-tile mt-1.5 max-h-36 space-y-1 overflow-y-auto rounded-[16px] p-3">
          {recent.map((l, i) => (
            <p key={`${l.time}-${i}`} className="font-data text-[11px] leading-relaxed text-muted-foreground">
              <span className="mr-1.5 opacity-55">{l.time}</span>
              {l.message}
            </p>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** 数字滚动计数：目标值变化时用 rAF 缓动过渡，而不是瞬间跳变（"编排感"的一部分） */
export function AnimatedNumber({ value, durationMs = 500, className }: { value: number; durationMs?: number; className?: string }) {
  const [display, setDisplay] = useState(value);
  const displayRef = useRef(value);

  useEffect(() => {
    displayRef.current = display;
  }, [display]);

  useEffect(() => {
    const from = displayRef.current;
    if (from === value) return;
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / durationMs);
      const eased = 1 - (1 - t) * (1 - t);
      setDisplay(Math.round(from + (value - from) * eased));
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, durationMs]);

  return <span className={cn("tabular-nums", className)}>{display}</span>;
}
