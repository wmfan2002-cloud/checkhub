import { BarChart3, CalendarCheck, Globe, KeyRound, LayoutDashboard, LogOut, Menu, Moon, Settings, Sun, Users } from "lucide-react";
import { useTheme } from "next-themes";
import { useState, type ReactNode } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { useAuth } from "@/shared/auth/use-auth";
import { AmbientStage } from "@/shared/components/ambient-stage";
import { cn } from "@/shared/lib/cn";

function CheckHubLogo() {
  return (
    <span className="motion-plasma-ring relative flex size-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#1b1e2b] to-[#0b0d14] text-white shadow-[0_6px_18px_-6px_rgba(99,102,241,0.65)]">
      <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M5 12.5 9.8 17.2 19 7.5" />
      </svg>
    </span>
  );
}

function ThemeTogglePill({ compact = false }: { compact?: boolean }) {
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === "dark";

  if (compact) {
    return (
      <button
        type="button"
        onClick={() => setTheme(isDark ? "light" : "dark")}
        aria-label={isDark ? "切换到亮色模式" : "切换到暗色模式"}
        title={isDark ? "切换到亮色模式" : "切换到暗色模式"}
        className="flex size-9 items-center justify-center rounded-full bg-secondary text-foreground transition-colors duration-150 hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0071e3]"
      >
        {isDark ? <Sun className="size-4" strokeWidth={1.9} /> : <Moon className="size-4" strokeWidth={1.9} />}
      </button>
    );
  }

  return (
    <div
      role="group"
      aria-label="主题外观切换"
      className="inline-flex h-8 items-center rounded-full bg-secondary p-0.5 text-xs"
    >
      <button
        type="button"
        onClick={() => setTheme("light")}
        aria-pressed={!isDark}
        className={cn(
          "inline-flex h-7 items-center gap-1 rounded-full px-2.5 text-[11px] font-medium transition-all duration-150",
          !isDark ? "bg-card text-foreground shadow-xs" : "text-muted-foreground hover:text-foreground",
        )}
      >
        <Sun className="size-3.5" strokeWidth={1.9} />
        <span>亮色</span>
      </button>
      <button
        type="button"
        onClick={() => setTheme("dark")}
        aria-pressed={isDark}
        className={cn(
          "inline-flex h-7 items-center gap-1 rounded-full px-2.5 text-[11px] font-medium transition-all duration-150",
          isDark ? "bg-[#3a3a3c] text-white shadow-xs" : "text-muted-foreground hover:text-foreground",
        )}
      >
        <Moon className="size-3.5" strokeWidth={1.9} />
        <span>暗色</span>
      </button>
    </div>
  );
}

const primaryNavigation = [
  { href: "/accounts", label: "账号", icon: Users },
  { href: "/checkin", label: "签到", icon: CalendarCheck },
] as const;

const secondaryNavigation = [
  { href: "/dashboard", label: "总览", icon: LayoutDashboard },
  { href: "/keys", label: "密钥", icon: KeyRound },
  { href: "/usage", label: "用量", icon: BarChart3 },
  { href: "/sites", label: "站点", icon: Globe },
  { href: "/settings", label: "设置", icon: Settings },
] as const;

const allNavigation = [...primaryNavigation, ...secondaryNavigation] as const;

export function AppShell() {
  const { logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  function renderMobileLinks(items: readonly { href: string; label: string; icon: typeof Users }[], emphasize = false): ReactNode {
    return items.map(({ href, label, icon: Icon }) => (
      <NavLink
        key={href}
        to={href}
        onClick={() => setMobileOpen(false)}
        className={({ isActive }) => cn(
          "group flex h-11 items-center gap-3 rounded-2xl px-3.5 text-[15px] tracking-[-0.015em] transition-colors",
          emphasize ? "font-semibold" : "font-medium",
          isActive
            ? emphasize
              ? "bg-[#0071e3] text-white"
              : "bg-foreground text-background"
            : "text-muted-foreground hover:bg-secondary/70 hover:text-foreground",
        )}
      >
        {({ isActive }) => (
          <>
            <span className="flex size-6 shrink-0 items-center justify-center">
              <Icon className={cn("size-[18px]", isActive ? "text-current" : "text-muted-foreground")} strokeWidth={1.9} />
            </span>
            {label}
          </>
        )}
      </NavLink>
    ));
  }

  return (
    <div className="relative flex min-h-screen flex-col bg-background text-foreground">
      <AmbientStage />

      {/* Desktop Apple Local Glass Floating Navigation */}
      <div className="sticky top-3 z-40 hidden px-6 lg:block">
        <header className="apple-glass mx-auto flex h-[58px] max-w-[1260px] items-center justify-between gap-4 rounded-[20px] px-4 transition-transform duration-200">
          <Link to="/accounts" className="font-display group flex shrink-0 items-center gap-2.5 text-[18px] font-semibold tracking-[-0.02em] text-foreground">
            <CheckHubLogo />
            <span>checkHub</span>
          </Link>

          <nav className="flex items-center gap-1" aria-label="主导航">
            <div className="flex items-center gap-1">
              {primaryNavigation.map(({ href, label, icon: Icon }) => (
                <NavLink
                  key={href}
                  to={href}
                  className={({ isActive }) => cn(
                    "inline-flex h-8 items-center gap-1.5 rounded-full px-3.5 text-[13px] font-semibold tracking-[-0.015em] transition-all duration-200",
                    isActive
                      ? "bg-gradient-to-b from-[#3b82f6] to-[#2563eb] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.3),0_6px_18px_-4px_rgba(37,99,235,0.6)]"
                      : "text-foreground hover:bg-secondary/80",
                  )}
                >
                  <Icon className="size-3.5" strokeWidth={2} />
                  <span>{label}</span>
                </NavLink>
              ))}
            </div>
            <span aria-hidden="true" className="mx-1.5 h-4 w-px bg-border" />
            <div className="flex items-center gap-0.5">
              {secondaryNavigation.map(({ href, label, icon: Icon }) => (
                <NavLink
                  key={href}
                  to={href}
                  className={({ isActive }) => cn(
                    "inline-flex h-8 items-center gap-1.5 rounded-full px-2.5 text-[12px] font-medium tracking-[-0.015em] transition-colors duration-150",
                    isActive
                      ? "bg-foreground text-background"
                      : "text-muted-foreground hover:bg-secondary/70 hover:text-foreground",
                  )}
                >
                  <Icon className="size-3.5" strokeWidth={1.8} />
                  <span>{label}</span>
                </NavLink>
              ))}
            </div>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <ThemeTogglePill />
            <Button
              variant="ghost"
              size="sm"
              className="h-8 gap-1.5 px-3 text-xs text-muted-foreground hover:text-foreground"
              onClick={() => void logout()}
            >
              <LogOut className="size-3.5" strokeWidth={1.9} />
              退出
            </Button>
          </div>
        </header>
      </div>

      {/* Mobile Translucent Navigation Bar */}
      <header className="apple-glass sticky top-0 z-40 flex h-[52px] items-center gap-3 px-4 lg:hidden">
        <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
          <SheetTrigger asChild>
            <Button variant="ghost" size="icon" className="size-9 shrink-0 rounded-full" aria-label="打开导航">
              <Menu className="size-4" />
            </Button>
          </SheetTrigger>
          <SheetContent side="left" className="flex h-dvh max-h-dvh w-72 flex-col gap-0 overflow-hidden border-r border-border bg-sidebar px-4 py-5 [&>button]:right-3 [&>button]:top-4 [&>button]:flex [&>button]:size-8 [&>button]:items-center [&>button]:justify-center [&>button]:rounded-full">
            <SheetHeader className="shrink-0 px-2 text-left">
              <SheetTitle className="font-display flex items-center gap-2 text-lg font-semibold tracking-[-0.01em]">
                <CheckHubLogo />
                checkHub
              </SheetTitle>
              <SheetDescription className="sr-only">主导航</SheetDescription>
            </SheetHeader>
            <nav className="mt-6 min-h-0 flex-1 overflow-y-auto overscroll-contain pb-2" aria-label="主导航">
              <p className="mb-1.5 px-3 text-[11px] font-semibold tracking-[0.011em] text-muted-foreground">核心功能</p>
              <div className="space-y-1">{renderMobileLinks(primaryNavigation, true)}</div>
              <p className="mb-1.5 mt-5 px-3 text-[11px] font-semibold tracking-[0.011em] text-muted-foreground">扩展工具</p>
              <div className="space-y-1">{renderMobileLinks(secondaryNavigation)}</div>
            </nav>
            <div className="mt-4 flex shrink-0 items-center justify-between border-t border-border pt-4">
              <ThemeTogglePill />
              <Button
                variant="ghost"
                size="sm"
                className="h-8 gap-1.5 px-2.5 text-xs text-muted-foreground hover:text-foreground"
                onClick={() => void logout()}
              >
                <LogOut className="size-3.5" strokeWidth={1.9} />
                退出
              </Button>
            </div>
          </SheetContent>
        </Sheet>
        <Link to="/accounts" className="font-display flex items-center gap-2 truncate text-[16px] font-semibold tracking-[-0.015em] text-foreground">
          <CheckHubLogo />
          <span>checkHub</span>
        </Link>
        <div className="ml-auto flex items-center gap-1.5">
          <ThemeTogglePill compact />
        </div>
      </header>

      {/* Main Story Container (max-w 1260px) */}
      <main className="relative z-10 mx-auto w-full max-w-[1260px] flex-1 px-4 py-6 sm:px-6 lg:px-8 lg:py-9">
        <Outlet />
      </main>

      {/* Apple Global Footer (max-w 980px restrained utility ending) */}
      <footer className="relative z-10 mt-12 border-t border-border/80 bg-panel/60 backdrop-blur-md">
        <div className="mx-auto flex max-w-[980px] flex-col gap-4 px-5 py-7 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-xs text-muted-foreground">
            checkHub · Powered by curl_cffi + FastAPI · 数据仅存于本地
          </p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 text-xs">
            {allNavigation.map((item) => (
              <Link key={item.href} to={item.href} className="text-muted-foreground transition-colors hover:text-foreground">
                {item.label}
              </Link>
            ))}
          </div>
        </div>
      </footer>
    </div>
  );
}
