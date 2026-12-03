import type { NewapiSite } from "@/types";

export function usesWebLogin(site: Pick<NewapiSite, "type" | "auth_login_path" | "auth_refresh_path"> | undefined): boolean {
  return site?.type === "sub2api" || site?.type === "chatflows" || Boolean(site?.auth_login_path || site?.auth_refresh_path);
}

export function isFreeggSite(site: Pick<NewapiSite, "domain"> | undefined): boolean {
  if (!site) return false;
  try {
    return ["freegg.app", "www.freegg.app"].includes(new URL(site.domain).hostname);
  } catch {
    return false;
  }
}

export function isMengmaSite(site: Pick<NewapiSite, "domain"> | undefined): boolean {
  if (!site) return false;
  try {
    return ["mengmaai.pro", "www.mengmaai.pro"].includes(new URL(site.domain).hostname);
  } catch {
    return false;
  }
}

export function siteCheckinPage(site: Pick<NewapiSite, "domain" | "type" | "checkin_page_path">): string {
  const path = site.checkin_page_path ?? (isFreeggSite(site) ? "/profile" : site.type === "chatflows" ? "/checkin/" : site.type === "sub2api" ? "/check-in" : "/login");
  return site.domain.replace(/\/+$/, "") + path;
}
