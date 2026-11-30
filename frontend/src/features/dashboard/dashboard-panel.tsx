import type { ReactNode } from "react";

import { cn } from "@/shared/lib/cn";

type DashboardPanelProps = {
  id: string;
  title: string;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  contentClassName?: string;
};

export function DashboardPanel({ id, title, actions, children, className, contentClassName }: DashboardPanelProps) {
  return (
    <section className={cn("apple-card p-6 sm:p-8", className)} aria-labelledby={id}>
      <header className="flex min-h-8 items-center justify-between gap-3">
        <h2 id={id} className="font-display text-[21px] font-semibold tracking-[-0.003em] text-foreground">{title}</h2>
        {actions ? <div className="shrink-0">{actions}</div> : null}
      </header>
      <div className={cn("mt-6", contentClassName)}>{children}</div>
    </section>
  );
}
