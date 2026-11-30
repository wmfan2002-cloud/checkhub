import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { cn } from "@/shared/lib/cn";

/**
 * KPI 统计卡：右上角语义色图标块 + 大数字 + 副行说明。
 * 对照 grok2api 的统计卡样式：数字用 tabular-nums 对齐、stagger 入场、
 * 可整体包成 Link 跳转相关页面。
 */
export function KpiCard({
  label,
  value,
  sub,
  icon: Icon,
  iconClass = "text-muted-foreground",
  href,
  delay = 0,
  variant = "card",
}: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  icon?: LucideIcon;
  /** 图标块的语义色 class，如 text-checkin-done / text-balance-low */
  iconClass?: string;
  href?: string;
  /** stagger 入场的 animation-delay（ms） */
  delay?: number;
  /** card: 独立 28px 卡片；tile: 嵌套在炭灰/白面板内的证明瓦片 */
  variant?: "card" | "tile";
}) {
  const inner = (
    <>
      <div aria-hidden="true" className={cn("pointer-events-none absolute -right-8 -top-8 size-28 rounded-full bg-current opacity-[0.07] blur-2xl transition-opacity duration-300 group-hover:opacity-[0.16]", iconClass)} />
      <div className="relative z-10 flex items-center justify-between gap-3">
        <p className="font-display min-w-0 text-[13px] font-semibold tracking-[0.011em] text-muted-foreground">{label}</p>
        {Icon ? (
          <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-full bg-current/12 ring-1 ring-current/20 transition-transform duration-300 group-hover:scale-105", iconClass)}>
            <Icon className="size-[18px]" strokeWidth={1.9} aria-hidden="true" />
          </span>
        ) : null}
      </div>
      <p className="font-display relative z-10 mt-4 truncate text-[32px] font-semibold leading-[1.08] tracking-[-0.015em] text-foreground tabular-nums sm:text-[36px]">
        {value}
      </p>
      {sub ? <p className="relative z-10 mt-2 truncate text-xs text-muted-foreground">{sub}</p> : null}
    </>
  );

  const cls = cn(
    "group relative block overflow-hidden animate-in fade-in slide-in-from-bottom-2 fill-mode-both p-6 duration-300",
    variant === "tile" ? "apple-proof-tile" : "apple-card",
    href
      ? "hover:-translate-y-1 hover:border-foreground/15 hover:shadow-lg dark:hover:border-white/20"
      : "hover:border-foreground/12 dark:hover:border-white/16",
  );

  return href ? (
    <Link to={href} className={cls} style={{ animationDelay: `${delay}ms` }}>
      {inner}
    </Link>
  ) : (
    <div className={cls} style={{ animationDelay: `${delay}ms` }}>
      {inner}
    </div>
  );
}
