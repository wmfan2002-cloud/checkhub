import { useEffect, useRef } from "react";

/**
 * MotionSites-inspired living atmospheric stage:
 * - Subtle architectural dot grid with radial fade
 * - Slow-drifting aurora mesh orbs (dual-calibrated for Light & Dark)
 * - Smooth GPU-composited cursor-tracking ambient spotlight
 */
export function AmbientStage() {
  const spotRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = spotRef.current;
    if (!el || typeof window === "undefined") return;
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (mq.matches) return;

    let raf = 0;
    let targetX = window.innerWidth * 0.5;
    let targetY = window.innerHeight * 0.25;
    let curX = targetX;
    let curY = targetY;

    const onMove = (e: PointerEvent) => {
      targetX = e.clientX;
      targetY = e.clientY;
    };

    const tick = () => {
      curX += (targetX - curX) * 0.08;
      curY += (targetY - curY) * 0.08;
      el.style.transform = `translate3d(${curX - 320}px, ${curY - 320}px, 0)`;
      raf = requestAnimationFrame(tick);
    };

    window.addEventListener("pointermove", onMove, { passive: true });
    raf = requestAnimationFrame(tick);
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(raf);
    };
  }, []);

  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {/* Subtle Architectural Dot Grid */}
      <div className="motion-dot-grid absolute inset-0 opacity-70 dark:opacity-55" />

      {/* Drifting Aurora Orbs */}
      <div
        className="motion-orb-a absolute -left-32 -top-36 h-[520px] w-[520px] rounded-full blur-[120px] opacity-35 dark:opacity-28"
        style={{ background: "radial-gradient(circle, #7c5cff 0%, #3b82f6 45%, transparent 72%)" }}
      />
      <div
        className="motion-orb-b absolute -right-24 top-[14%] h-[460px] w-[460px] rounded-full blur-[125px] opacity-30 dark:opacity-22"
        style={{ background: "radial-gradient(circle, #ff6b35 0%, #d0b2ff 48%, transparent 72%)" }}
      />
      <div
        className="motion-orb-c absolute bottom-[-140px] left-[32%] h-[440px] w-[580px] rounded-full blur-[130px] opacity-25 dark:opacity-18"
        style={{ background: "radial-gradient(circle, #06b6d4 0%, #6366f1 50%, transparent 74%)" }}
      />

      {/* Cursor-Tracking Spotlight */}
      <div
        ref={spotRef}
        className="hidden h-[640px] w-[640px] rounded-full opacity-25 blur-[90px] will-change-transform dark:opacity-22 md:block"
        style={{
          background: "radial-gradient(circle, rgba(99,102,241,0.42) 0%, rgba(56,189,248,0.18) 38%, transparent 70%)",
        }}
      />
    </div>
  );
}
