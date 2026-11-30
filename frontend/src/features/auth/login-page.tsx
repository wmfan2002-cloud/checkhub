import { useState, type FormEvent } from "react";
import { Loader2, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useAuth } from "@/shared/auth/use-auth";
import { errorMessage } from "@/features/checkin/checkin-format";
import { AmbientStage } from "@/shared/components/ambient-stage";
import { cn } from "@/shared/lib/cn";

/**
 * 登录页。旧前端的密码框不在 <form> 里，浏览器一直报
 * 「Password field is not contained in a form」——回车不能提交、密码管理器不识别。
 * 这里必须是真 <form onSubmit>，并带上 autocomplete 属性。
 */
export function LoginPage() {
  const { login } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === "dark";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setError(null);
    if (!username.trim() || !password) {
      setError("请输入用户名和密码");
      return;
    }
    setPending(true);
    try {
      await login(username.trim(), password);
      // 登录成功后由 AuthBoundary 接管跳转，这里不用做任何事
    } catch (err) {
      setError(errorMessage(err, "登录失败，请重试"));
    } finally {
      setPending(false);
    }
  }

  return (
    <main className="relative flex min-h-screen flex-col items-center justify-center overflow-hidden bg-background px-4 py-12">
      <AmbientStage />
      {/* Corner Light / Dark Theme Switch */}
      <div className="fixed right-5 top-5 z-20">
        <div
          role="group"
          aria-label="主题外观切换"
          className="apple-glass inline-flex h-9 items-center rounded-full p-1 text-xs"
        >
          <button
            type="button"
            onClick={() => setTheme("light")}
            aria-pressed={!isDark}
            className={cn(
              "inline-flex h-7 items-center gap-1 rounded-full px-3 text-xs font-medium transition-all",
              !isDark ? "bg-foreground text-background" : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Sun className="size-3.5" strokeWidth={1.9} />
            亮色
          </button>
          <button
            type="button"
            onClick={() => setTheme("dark")}
            aria-pressed={isDark}
            className={cn(
              "inline-flex h-7 items-center gap-1 rounded-full px-3 text-xs font-medium transition-all",
              isDark ? "bg-foreground text-background" : "text-muted-foreground hover:text-foreground",
            )}
          >
            <Moon className="size-3.5" strokeWidth={1.9} />
            暗色
          </button>
        </div>
      </div>

      {/* Signature Luminous Word Sculpture Backdrop */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-x-0 top-1/2 -translate-y-1/2 select-none overflow-hidden">
        <svg viewBox="0 0 1200 340" className="mx-auto w-full max-w-[1100px] opacity-90 dark:opacity-100">
          <defs>
            <linearGradient id="sculpture-dark" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#ffffff" stopOpacity="0.22" />
              <stop offset="48%" stopColor="#a8d8ff" stopOpacity="0.12" />
              <stop offset="100%" stopColor="#1d1d1f" stopOpacity="0.02" />
            </linearGradient>
            <linearGradient id="sculpture-light" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#1d1d1f" stopOpacity="0.09" />
              <stop offset="55%" stopColor="#0071e3" stopOpacity="0.06" />
              <stop offset="100%" stopColor="#f5f5f7" stopOpacity="0.0" />
            </linearGradient>
            <filter id="rim-glow" x="-10%" y="-10%" width="120%" height="120%">
              <feGaussianBlur stdDeviation="12" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          {/* Extruded offset silhouette */}
          <text
            x="50%"
            y="248"
            textAnchor="middle"
            fontFamily="'SF Pro Display', Inter, -apple-system, sans-serif"
            fontWeight="700"
            fontSize="260"
            letterSpacing="-0.04em"
            className="fill-black/[0.03] dark:fill-[#2997ff]/[0.06]"
            filter="url(#rim-glow)"
          >
            checkHub
          </text>
          <text
            x="50%"
            y="240"
            textAnchor="middle"
            fontFamily="'SF Pro Display', Inter, -apple-system, sans-serif"
            fontWeight="700"
            fontSize="210"
            letterSpacing="-0.04em"
            fill={isDark ? "url(#sculpture-dark)" : "url(#sculpture-light)"}
          >
            checkHub
          </text>
        </svg>
      </div>

      <div className="relative z-10 w-full max-w-[420px] animate-in fade-in zoom-in-95 slide-in-from-bottom-2 duration-300">
        <div className="mb-7 text-center">
          <span className="motion-plasma-ring inline-flex items-center gap-2 rounded-full bg-card/80 px-3.5 py-1 text-[12px] font-semibold tracking-[0.04em] text-foreground backdrop-blur-md">
            <span className="size-1.5 rounded-full bg-[#22c55e] shadow-[0_0_8px_#22c55e]" />
            checkHub
          </span>
          <h1 className="font-display apple-performance-text mt-3 text-[40px] font-semibold leading-[1.06] tracking-[-0.015em] sm:text-[48px]">
            一目了然，全局掌控。
          </h1>
        </div>

        <section className="apple-card motion-plasma-ring p-7 sm:p-8">
          <p className="text-sm text-muted-foreground">
            登录以管理多站点余额、自动签到、用量趋势与 API 密钥。
          </p>

          <form className="mt-6 space-y-4" onSubmit={onSubmit}>
            <div className="space-y-1.5">
              <Label htmlFor="login-username" className="text-xs font-semibold text-foreground">用户名</Label>
              <Input
                id="login-username"
                autoComplete="username"
                placeholder="admin"
                className="h-11 rounded-2xl px-4 text-sm"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                disabled={pending}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="login-password" className="text-xs font-semibold text-foreground">密码</Label>
              <Input
                id="login-password"
                type="password"
                autoComplete="current-password"
                placeholder="••••••••"
                className="h-11 rounded-2xl px-4 text-sm"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={pending}
              />
            </div>

            {error ? (
              <p className="animate-in fade-in slide-in-from-top-1 text-xs text-destructive" role="alert">
                {error}
              </p>
            ) : null}

            <Button type="submit" size="lg" className="mt-2 w-full" disabled={pending}>
              {pending ? (
                <>
                  <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                  登录中…
                </>
              ) : (
                "登录"
              )}
            </Button>
          </form>
        </section>
        <p className="mt-5 text-center text-xs text-muted-foreground">
          凭据来自服务端 .env（AUTH_USERNAME / AUTH_PASSWORD），首次启动会自动生成随机密码
        </p>
      </div>
    </main>
  );
}
