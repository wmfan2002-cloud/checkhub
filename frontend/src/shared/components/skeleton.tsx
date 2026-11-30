import { cn } from "@/shared/lib/cn";

/**
 * 骨架屏：数据加载期间用脉冲灰块占位，数据到达后平滑替换，
 * 避免「spinner → 内容突然跳出来」的生硬感（grok2api 的加载过渡做法）。
 */
export function Skeleton({ className }: { className?: string }) {
  return (
    <div className={cn("relative overflow-hidden rounded-xl bg-secondary/80", className)}>
      <div className="animate-shimmer absolute inset-0 -translate-x-full bg-gradient-to-r from-transparent via-white/25 to-transparent dark:via-white/10" />
    </div>
  );
}

/** KPI 卡的骨架形态：与 KpiCard 同尺寸同布局，加载中先占位 */
export function KpiSkeleton() {
  return (
    <div className="apple-card p-6">
      <Skeleton className="h-3.5 w-20 rounded-full" />
      <Skeleton className="mt-5 h-9 w-28 rounded-xl" />
      <Skeleton className="mt-3 h-3 w-24 rounded-full" />
    </div>
  );
}

/** 区块（图表/表格）的骨架形态 */
export function BlockSkeleton({ className }: { className?: string }) {
  return (
    <div className={cn("space-y-2", className)}>
      <Skeleton className="h-3 w-28" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}
