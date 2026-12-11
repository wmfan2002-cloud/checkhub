import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, ClipboardCopy, Globe, Loader2, Plus, Radar, ShieldCheck, Trash2, XCircle } from "lucide-react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { EmptyState, ErrorState, LoadingState } from "@/shared/components/data-state";
import { PageHeader } from "@/shared/components/page-header";
import { apiGet, apiPost } from "@/shared/api/client";
import { getSiteTurnstile } from "@/features/checkin/checkin-api";
import { siteDotClass } from "@/shared/lib/site-color";
import type { NewapiSite, SiteProbeInfo, SiteProbeResponse, SitesResponse } from "@/types";

import { fetchSitesFull } from "@/features/accounts/accounts-api";
import { normalizeSiteDomain, siteIdFromDomain } from "@/features/sites/site-domain";
import { buildBookmarklet } from "@/features/sites/build-bookmarklet";
import { usesWebLogin } from "@/features/sites/site-protocol";
import { errorMessage } from "@/features/checkin/checkin-format";

function StatusDot({ site }: { site: NewapiSite }) {
  const st = site.status?.status ?? "unknown";
  const err = site.status?.error;
  const common = "size-3.5 shrink-0";
  if (st === "ok") {
    return <CheckCircle2 className={`${common} text-checkin-done`} aria-label="账号可用" />;
  }
  if (st === "invalid") {
    return (
      <span className="shrink-0" title={err ? `最近检查失败：${err}` : "账号不可用"}>
        <XCircle className="size-3.5 text-destructive" aria-label="账号不可用" />
      </span>
    );
  }
  return (
    <span className="shrink-0" title="无账号或未检查">
      <Circle className="size-3.5 text-muted-foreground/40" aria-label="无账号" />
    </span>
  );
}

/** 探测到的站点网络层防护，转成人话；运行期撞到防护会自动过验重试，这里只是预告 */
function protectionText(p: { cf_challenge: boolean; aliyun_waf: boolean }): string {
  const parts: string[] = [];
  if (p.cf_challenge) parts.push("Cloudflare 质询（撞到会自动过验）");
  if (p.aliyun_waf) parts.push("阿里云 WAF（自动求解）");
  return parts.length > 0 ? parts.join(" · ") : "无（直连即可）";
}

export function SitesPage() {
  const queryClient = useQueryClient();
  // 注意：queryKey 不能与 fetchSites（返回数组）共用 ["accounts","sites"]，
  // 否则会命中其他页面缓存的旧数组，data.sites 恒为 undefined
  const sitesQ = useQuery({ queryKey: ["sites", "manage"], queryFn: fetchSitesFull });
  const sites = sitesQ.data?.sites ?? [];
  // 账号数由后端 with_counts=1 顺带返回（读盘有 mtime 缓存），不再逐站点发请求
  const counts = sitesQ.data?.counts;

  const [newId, setNewId] = useState("");
  const [newLabel, setNewLabel] = useState("");
  const [newDomain, setNewDomain] = useState("");
  const [newType, setNewType] = useState<NonNullable<NewapiSite["type"]>>("newapi");
  const [probing, setProbing] = useState(false);
  const [probeResult, setProbeResult] = useState<({ domain: string; ok: boolean } & SiteProbeInfo) | null>(null);
  const [adding, setAdding] = useState(false);
  const [collectOpen, setCollectOpen] = useState(false);
  const collectKeyQ = useQuery({
    queryKey: ["sites", "collect-key"],
    queryFn: async () => (await apiGet<{ success: boolean; key: string }>("/collect/key")).key,
    enabled: collectOpen,
  });

  if (sitesQ.isError) return <ErrorState message={errorMessage(sitesQ.error, "站点列表加载失败")} onRetry={() => void sitesQ.refetch()} />;

  const bookmarklet = collectKeyQ.data ? buildBookmarklet(collectKeyQ.data, window.location.origin) : "";

  async function copyBookmarklet() {
    try {
      await navigator.clipboard.writeText(bookmarklet);
      toast.success("已复制采集脚本——在浏览器书签栏新建书签，地址栏粘贴即可");
    } catch {
      toast.error("复制失败，请手动选中下方脚本复制");
    }
  }

  async function onProbe() {
    const domain = normalizeSiteDomain(newDomain);
    if (!domain) {
      toast.error("先填域名，例如 api.example.com");
      return;
    }
    setProbing(true);
    setProbeResult(null);
    try {
      const res = await apiPost<SiteProbeResponse>("/sites/probe", { domain });
      setProbeResult({ domain, ok: true, ...res.info });
      setNewType(res.info.type);
      toast.success(`探测成功：${res.info.system_name}`);
      if (!newId) setNewId(siteIdFromDomain(newDomain));
      if (!newLabel) setNewLabel(res.info.system_name);
    } catch (err) {
      toast.error(errorMessage(err, "探测失败：不是 new-api 站点或无法访问"));
    } finally {
      setProbing(false);
    }
  }

  async function onAdd(event: FormEvent) {
    event.preventDefault();
    if (!newId.trim() || !newLabel.trim() || !newDomain.trim()) {
      toast.error("站点 ID、显示名称、域名都要填");
      return;
    }
    if (!/^[a-z0-9][a-z0-9-]*$/i.test(newId.trim())) {
      toast.error("站点 ID 只能含字母、数字和连字符");
      return;
    }
    if (sites.some((s) => s.id === newId.trim())) {
      toast.error(`站点 ID「${newId.trim()}」已存在`);
      return;
    }
    setAdding(true);
    try {
      // 保留协议头交给后端：后端拼 domain + path 发请求，裸域名拼不出合法 URL，
      // 会被 save_sites 挡成「域名要带 http(s)://」（探测能过、添加却失败就是这么来的）
      const domain = normalizeSiteDomain(newDomain);
      const verifiedProbe = probeResult?.domain === domain ? probeResult : null;
      const input = {
        id: newId.trim(), label: newLabel.trim(), domain, type: newType,
        ...(verifiedProbe ? {
          request_impersonate: verifiedProbe.request_impersonate,
          checkin_page_path: verifiedProbe.checkin_page_path,
          checkin_status_path: verifiedProbe.checkin_status_path,
          lottery_supported: verifiedProbe.lottery_supported,
          auth_login_path: verifiedProbe.auth_login_path,
          auth_refresh_path: verifiedProbe.auth_refresh_path,
          auth_refresh_cookie: verifiedProbe.auth_refresh_cookie,
          auth_refresh_header: verifiedProbe.auth_refresh_header,
        } : {}),
      };
      await apiPost<SitesResponse>("/sites", { sites: [...sites, input] });
      // 本页缓存键是 ["sites", ...]，其他页面的站点列表在 ["accounts","sites"]，两处都要失效
      await queryClient.invalidateQueries({ queryKey: ["sites"] });
      await queryClient.invalidateQueries({ queryKey: ["accounts", "sites"] });
      toast.success(`已接入 ${input.label}，去「账号管理」添加它的账号`);
      setNewId("");
      setNewLabel("");
      setNewDomain("");
      setNewType("newapi");
      setProbeResult(null);
    } catch (err) {
      toast.error(errorMessage(err, "添加失败"));
    } finally {
      setAdding(false);
    }
  }

  async function onDelete(site: NewapiSite) {
    if (!window.confirm(`删除站点 ${site.label}？\n\n只从站点清单移除，账号数据与签到状态会保留在服务器上——重新添加同 ID 站点即可恢复。`)) return;
    try {
      await apiPost<SitesResponse>("/sites", { sites: sites.filter((s) => s.id !== site.id) });
      await queryClient.invalidateQueries({ queryKey: ["sites"] });
      await queryClient.invalidateQueries({ queryKey: ["accounts"] });
      toast.success(`已移除 ${site.label}（账号数据已保留）`);
    } catch (err) {
      toast.error(errorMessage(err, "删除失败"));
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="接入与协议探测"
        title="站点管理"
        description="接入 new-api 与 Sub2API 站点"
        actions={
          <Button variant="outline" onClick={() => setCollectOpen(true)}>
            <ClipboardCopy className="size-3.5" aria-hidden="true" />
            采集 Token
          </Button>
        }
      />

      <section className="apple-card p-6 sm:p-8">
        <h2 className="font-display text-[21px] font-semibold tracking-[-0.003em]">接入新站点</h2>
        <p className="mt-1 text-xs text-muted-foreground">填写域名并选择站点类型；点击「探测」可自动识别</p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted-foreground">快速填入</span>
          {[
            { id: "mengmaai", label: "MengMa AI", domain: "https://mengmaai.pro", type: "sub2api" as const },
            { id: "runtk", label: "RunToken（焕新版）", domain: "https://runtk.pro", type: "newapi" as const },
            { id: "linxi", label: "林夕公益站", domain: "https://k40.shengqainbang.cn", type: "sub2api" as const },
            { id: "100xlabs", label: "100x Labs", domain: "https://sub.100xlabs.space", type: "sub2api" as const },
            { id: "chatflows", label: "ChatflowsAI", domain: "https://ai.chatflowsai.com", type: "chatflows" as const },
            { id: "superapi", label: "SuperAPI", domain: "https://superapi.buzz", type: "newapi" as const },
            { id: "freegg", label: "FreeGG", domain: "https://freegg.app", type: "newapi" as const },
            { id: "wududu", label: "Wududu", domain: "https://wududu.edu.kg", type: "newapi" as const },
            { id: "elysiver", label: "烁", domain: "https://elysiver.h-e.top", type: "newapi" as const },
            { id: "wzw", label: "WONG 公益站", domain: "https://wzw.de5.net", type: "newapi" as const },
          ].map((preset) => (
            <Button key={preset.id} type="button" variant="secondary" size="sm" onClick={() => {
              setNewId(preset.id); setNewLabel(preset.label); setNewDomain(preset.domain); setNewType(preset.type); setProbeResult(null);
            }}>{preset.label}</Button>
          ))}
        </div>
        <form className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-[1fr_1fr_1.4fr_0.9fr_auto]" onSubmit={onAdd}>
          <div className="space-y-1">
            <Label htmlFor="site-id" className="text-xs">站点 ID（唯一，创建后勿改）</Label>
            <Input id="site-id" value={newId} onChange={(e) => setNewId(e.target.value)} className="font-data text-xs" placeholder="gorouter" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="site-label" className="text-xs">显示名称</Label>
            <Input id="site-label" value={newLabel} onChange={(e) => setNewLabel(e.target.value)} className="text-xs" placeholder="GoRouter" />
          </div>
          <div className="space-y-1">
            <Label htmlFor="site-domain" className="text-xs">域名（协议可省略）</Label>
            <Input id="site-domain" value={newDomain} onChange={(e) => { setNewDomain(e.target.value); setProbeResult(null); }} className="font-data text-xs" placeholder="api.example.com" />
          </div>
          <div className="flex items-end gap-2">
            <div className="space-y-1">
              <Label htmlFor="site-type" className="text-xs">站点类型</Label>
              <Select value={newType} onValueChange={(value) => setNewType(value as NonNullable<NewapiSite["type"]>)}>
                <SelectTrigger id="site-type" className="w-32"><SelectValue /></SelectTrigger>
                <SelectContent><SelectItem value="newapi">new-api</SelectItem><SelectItem value="sub2api">Sub2API</SelectItem><SelectItem value="chatflows">ChatflowsAI</SelectItem></SelectContent>
              </Select>
            </div>
          </div>
          <div className="flex items-end gap-2">
            <Button type="button" variant="secondary" onClick={() => void onProbe()} disabled={probing}>
              {probing ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : <Radar className="size-3.5" aria-hidden="true" />}
              探测
            </Button>
            <Button type="submit" disabled={adding}>
              {adding ? <Loader2 className="size-3.5 animate-spin" aria-hidden="true" /> : <Plus className="size-3.5" aria-hidden="true" />}
              添加
            </Button>
          </div>
        </form>
        {probeResult ? (
          <div className="apple-proof-tile animate-in fade-in slide-in-from-top-1 mt-4 p-4 text-xs duration-300">
            <p className="font-medium">
              <Globe className="mr-1 inline size-3.5" aria-hidden="true" />
              {probeResult.system_name} <span className="text-muted-foreground">v{probeResult.version}</span>
            </p>
            <p className="mt-1 text-muted-foreground">
              签到功能：{probeResult.checkin_enabled === null ? "导入账号后确认" : probeResult.checkin_enabled ? <span className="text-checkin-done">已开启</span> : "未开启"}
              {" · "}
              Turnstile 校验：{probeResult.turnstile_check ? <span className="text-checkin-pending">需要（可配打码平台自动过）</span> : "不需要（可服务器端签到）"}
              {probeResult.type !== "newapi" ? ` · ${probeResult.type === "chatflows" ? "ChatflowsAI · 中午 12 点签到" : "Sub2API"}` : ` · 1 美元 = ${probeResult.quota_per_unit} 配额`}
            </p>
            {probeResult.protections ? (
              <p className="mt-1 text-muted-foreground">网络防护：{protectionText(probeResult.protections)}</p>
            ) : null}
            {probeResult.auth_capabilities ? (
              <div className="mt-3 space-y-1 border-t border-border/60 pt-3 text-muted-foreground">
                <p>认证能力（探测线索，实际权限需账号级验证）</p>
                <p>访问令牌：{probeResult.auth_capabilities.access_token.note}</p>
                <p>账号密码：{probeResult.auth_capabilities.password_login.enabled ? "站点公开设置显示已开启" : probeResult.auth_capabilities.password_login.evidence === "api-status" ? "站点公开设置显示未开启" : "站点未公布或未检测到"}</p>
                <p>长期续期：{probeResult.auth_capabilities.persistent_refresh.detected
                  ? `检测到 ${probeResult.auth_capabilities.persistent_refresh.mode === "header" ? "会话请求头" : "续期 Cookie"} ${probeResult.auth_capabilities.persistent_refresh.credential}（${probeResult.auth_capabilities.persistent_refresh.path}）`
                  : "未从公开配置或前端代码中识别到自动续期协议；可用短期 access_token，过期后需更新"}</p>
              </div>
            ) : null}
          </div>
        ) : null}
      </section>

      {sitesQ.isLoading ? <LoadingState /> : null}

      {sites.length === 0 && !sitesQ.isLoading ? (
        <EmptyState message="还没有接入站点，用上面的表单添加" />
      ) : (
        <div className="grid gap-5 sm:grid-cols-2">
          {sites.map((site, i) => (
            <SiteCard key={site.id} site={site} count={counts?.[site.id] ?? 0} index={i} onDelete={() => void onDelete(site)} />
          ))}
        </div>
      )}

      <Sheet open={collectOpen} onOpenChange={setCollectOpen}>
        <SheetContent className="w-full sm:max-w-lg">
          <SheetHeader>
            <SheetTitle>采集 Token</SheetTitle>
            <SheetDescription>
              登录站点后一键回填 access_token：登录 → 点书签 → 自动验证并写入配置。
            </SheetDescription>
          </SheetHeader>
          <div className="mt-4 space-y-4 text-sm">
            {sitesQ.data?.collect_key_ready === false ? (
              <p className="rounded-2xl border border-destructive/40 bg-destructive/10 p-3.5 text-xs text-destructive">
                服务器未启用采集功能（缺少 COLLECT_KEY 环境变量）——在服务器 .env 里加一行 COLLECT_KEY=任意随机字符串后重启服务。
              </p>
            ) : null}
            <ol className="list-decimal space-y-1 pl-5 text-xs text-muted-foreground">
              <li>把下面的脚本存为浏览器书签（书签栏右键 → 添加网页 → 名称随意，地址粘贴脚本）</li>
              <li>打开目标站点控制台并登录（页面需已登录，token 存在浏览器本地）</li>
              <li>在站点页面上点击这个书签，脚本自动读取 token 并回填到本系统</li>
              <li>回到本页面查看状态点：<CheckCircle2 className="inline size-3 text-checkin-done" aria-hidden="true" /> 绿 = 可用，<XCircle className="inline size-3 text-destructive" aria-hidden="true" /> 红 = 失败，<Circle className="inline size-3 text-muted-foreground/40" aria-hidden="true" /> 灰 = 无账号</li>
            </ol>
            {collectKeyQ.isLoading ? (
              <p className="text-xs text-muted-foreground">加载中…</p>
            ) : collectKeyQ.data ? (
              <div className="space-y-2">
                <textarea
                  readOnly
                  value={bookmarklet}
                  rows={7}
                  className="w-full resize-none rounded-2xl border border-border bg-panel p-3.5 font-data text-[11px] leading-relaxed text-foreground"
                  onFocus={(e) => e.currentTarget.select()}
                />
                <Button size="sm" onClick={() => void copyBookmarklet()}>
                  <ClipboardCopy className="size-3.5" aria-hidden="true" />
                  复制脚本
                </Button>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">采集密钥加载失败，请刷新重试。</p>
            )}
          </div>
        </SheetContent>
      </Sheet>
    </div>
  );
}

function SiteCard({ site, count, index, onDelete }: { site: NewapiSite; count: number; index: number; onDelete: () => void }) {
  const turnstileQ = useQuery({
    queryKey: ["checkin", "site-turnstile", site.id],
    queryFn: () => getSiteTurnstile(site.id),
    retry: false,
  });
  const turnstile = turnstileQ.data?.turnstile;

  return (
    <section
      className="apple-card animate-in fade-in slide-in-from-bottom-2 fill-mode-both p-6 duration-300"
      style={{ animationDelay: `${index * 60}ms` }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className={siteDotClass(site.id)} aria-hidden="true" />
            <StatusDot site={site} />
            <h3 className="font-display truncate text-[17px] font-semibold tracking-[-0.003em]">{site.label}</h3>
            <span className="font-data shrink-0 rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">{site.id}</span>
          </div>
          <a href={site.domain.startsWith("http") ? site.domain : `https://${site.domain}`} target="_blank" rel="noreferrer" className="font-data mt-1 block truncate text-xs text-link hover:underline">
            {site.domain}
          </a>
        </div>
        <Button variant="ghost" size="icon" className="size-7 text-destructive hover:text-destructive" onClick={onDelete} aria-label={`删除 ${site.label}`}>
          <Trash2 className="size-3.5" aria-hidden="true" />
        </Button>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-1.5">
        <Badge variant="secondary" className="text-[11px]">{count} 个账号</Badge>
        {site.status?.status === "invalid" && site.status.error ? (
          <Badge variant="outline" className="max-w-full truncate border-destructive/40 text-[11px] text-destructive" title={site.status.error}>
            {site.status.error}
          </Badge>
        ) : null}
        {turnstile ? (
          turnstile.enabled ? (
            <Badge variant="secondary" className="text-[11px] text-checkin-pending">Turnstile · 浏览器脚本</Badge>
          ) : (
            <Badge variant="secondary" className="text-[11px] text-checkin-done">
              <ShieldCheck className="mr-1 size-3" aria-hidden="true" />
              可服务器端签到
            </Badge>
          )
        ) : null}
        <Badge variant="outline" className="text-[11px] text-muted-foreground">{usesWebLogin(site) ? `${site.auth_refresh_path ? "New API · Cookie 续期" : site.type === "chatflows" ? "ChatflowsAI" : "Sub2API"} · 网页登录 Token` : `${site.quota_per_unit} 配额/美元`}</Badge>
      </div>
      <p className="mt-2 text-[11px] text-muted-foreground">签到路径 <span className="font-data">{site.sign_in_path || "/api/user/checkin"}</span></p>
      {site.type === "sub2api" || site.type === "chatflows" ? <p className="mt-1 text-[11px] text-muted-foreground">余额合计包含免费额度与付费额度</p> : null}
    </section>
  );
}
