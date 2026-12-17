function buildDefaultApiBaseUrl(): string {
  if (typeof window === "undefined") {
    return "http://127.0.0.1:8000";
  }

  return `${window.location.protocol}//${window.location.hostname}:8000`;
}

function trimTrailingSlash(value: string): string {
  return value.replace(/\/+$/, "");
}

const resolvedApiBaseUrl =
  import.meta.env.VITE_API_BASE_URL?.trim() || buildDefaultApiBaseUrl();

export const API_BASE_URL = trimTrailingSlash(resolvedApiBaseUrl);
// export const ADMIN_STAGE_LABEL = "第 7 步 · 管理端页面骨架已完成";
export const ADMIN_STORAGE_KEY = "business-research-platform:admin-session";
