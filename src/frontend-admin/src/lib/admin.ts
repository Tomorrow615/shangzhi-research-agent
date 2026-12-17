import { requestJson } from "./api";

export type ObjectType = "COMPANY" | "STOCK" | "COMMODITY";
export type TaskStatus =
  | "CREATED"
  | "QUEUED"
  | "COLLECTING"
  | "PROCESSING"
  | "ANALYZING"
  | "REPORTING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED";
export type UserStatus = "ACTIVE" | "DISABLED";

export interface AdminAuditActor {
  id: number;
  username: string;
  display_name: string | null;
}

export interface AdminAuditLog {
  id: number;
  action_type: string;
  target_type: string;
  target_id: string | null;
  action_detail: string | null;
  ip_address: string | null;
  created_at: string;
  user: AdminAuditActor | null;
}

export interface AdminAuditLogListResponse {
  items: AdminAuditLog[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminModelConfig {
  id: number;
  provider_code: string;
  model_name: string;
  display_name: string;
  scene_type: string;
  api_base_url: string | null;
  api_key_masked: string | null;
  is_enabled: boolean;
  is_default: boolean;
  config_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AdminModelConfigListResponse {
  items: AdminModelConfig[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminModelConfigPayload {
  provider_code: string;
  model_name: string;
  display_name: string;
  scene_type: string;
  api_base_url?: string | null;
  api_key?: string | null;
  is_enabled: boolean;
  is_default: boolean;
  config_json: Record<string, unknown>;
}

export interface AdminSourceConfig {
  id: number;
  source_code: string;
  source_name: string;
  object_type: ObjectType;
  source_type: string;
  base_url: string | null;
  authority_level: string;
  priority_weight: number;
  is_enabled: boolean;
  strategy_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface AdminSourceConfigListResponse {
  items: AdminSourceConfig[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminSourceConfigPayload {
  source_name: string;
  object_type: string;
  source_type: string;
  base_url?: string | null;
  authority_level: string;
  priority_weight: number;
  is_enabled: boolean;
  strategy_json: Record<string, unknown>;
}

export interface AdminUserSummary {
  id: number;
  username: string;
  email: string;
  display_name: string | null;
  status: UserStatus;
  roles: string[];
  last_login_at: string | null;
  created_at: string;
  updated_at: string;
  research_task_count: number;
}

export interface AdminUserListResponse {
  items: AdminUserSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminRecentTask {
  id: number;
  task_no: string;
  object_type: ObjectType;
  object_name: string;
  task_title: string;
  status: TaskStatus;
  current_stage: string;
  progress_percent: number;
  created_at: string;
  selected_model_name: string | null;
}

export interface AdminOverviewMetrics {
  total_users: number;
  active_users: number;
  admin_users: number;
  total_tasks: number;
  queued_tasks: number;
  running_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  enabled_models: number;
  enabled_sources: number;
  total_audit_logs: number;
}

export interface AdminOverviewResponse {
  metrics: AdminOverviewMetrics;
  recent_tasks: AdminRecentTask[];
  recent_audit_logs: AdminAuditLog[];
}

export interface ModelConfigSummary {
  id: number;
  provider_code: string;
  model_name: string;
  display_name: string;
}

export interface ResearchTaskSummary {
  id: number;
  task_no: string;
  object_type: ObjectType;
  object_name: string;
  task_title: string;
  research_goal: string | null;
  status: TaskStatus;
  current_stage: string;
  progress_percent: number;
  result_summary: string | null;
  error_message: string | null;
  selected_model: ModelConfigSummary | null;
  created_at: string;
  updated_at: string;
}

export interface ResearchTaskListResponse {
  items: ResearchTaskSummary[];
  total: number;
  limit: number;
  offset: number;
}

export interface AdminModelFilters {
  keyword?: string;
  enabledOnly?: boolean;
  limit?: number;
  offset?: number;
}

export interface AdminSourceFilters {
  keyword?: string;
  objectType?: ObjectType | "";
  authorityLevel?: string;
  enabledOnly?: boolean;
  limit?: number;
  offset?: number;
}

export interface AdminUserFilters {
  keyword?: string;
  status?: UserStatus | "";
  limit?: number;
  offset?: number;
}

export interface AdminAuditLogFilters {
  keyword?: string;
  actionType?: string;
  limit?: number;
  offset?: number;
}

export interface AdminTaskFilters {
  objectType?: ObjectType | "";
  status?: TaskStatus | "";
  selectedModelId?: number | "";
  keyword?: string;
  limit?: number;
  offset?: number;
}

export const OBJECT_TYPE_OPTIONS: Array<{ value: ObjectType; label: string }> = [
  { value: "COMPANY", label: "公司" },
  { value: "STOCK", label: "股票" },
  { value: "COMMODITY", label: "商品" },
];

export const TASK_STATUS_OPTIONS: Array<{ value: TaskStatus; label: string }> = [
  { value: "CREATED", label: "已创建" },
  { value: "QUEUED", label: "排队中" },
  { value: "COLLECTING", label: "采集中" },
  { value: "PROCESSING", label: "处理中" },
  { value: "ANALYZING", label: "分析中" },
  { value: "REPORTING", label: "报告生成中" },
  { value: "COMPLETED", label: "已完成" },
  { value: "FAILED", label: "失败" },
  { value: "CANCELLED", label: "已取消" },
];

export const USER_STATUS_OPTIONS: Array<{ value: UserStatus; label: string }> = [
  { value: "ACTIVE", label: "启用中" },
  { value: "DISABLED", label: "已禁用" },
];

function buildQueryString(
  params: Record<string, string | number | boolean | undefined | null>,
): string {
  const searchParams = new URLSearchParams();

  Object.entries(params).forEach(([key, value]) => {
    if (value === undefined || value === null || value === "") {
      return;
    }

    searchParams.set(key, String(value));
  });

  const query = searchParams.toString();
  return query ? `?${query}` : "";
}

export async function fetchAdminOverview(
  accessToken: string,
): Promise<AdminOverviewResponse> {
  return requestJson<AdminOverviewResponse>("/admin/overview", {
    accessToken,
  });
}

export async function listAdminModels(
  accessToken: string,
  filters: AdminModelFilters = {},
): Promise<AdminModelConfigListResponse> {
  const query = buildQueryString({
    keyword: filters.keyword?.trim() || undefined,
    enabled_only: filters.enabledOnly || undefined,
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  });

  return requestJson<AdminModelConfigListResponse>(`/admin/models${query}`, {
    accessToken,
  });
}

export async function createAdminModel(
  accessToken: string,
  payload: AdminModelConfigPayload,
): Promise<AdminModelConfig> {
  return requestJson<AdminModelConfig>("/admin/models", {
    method: "POST",
    accessToken,
    body: payload as unknown as Record<string, unknown>,
  });
}

export async function updateAdminModel(
  accessToken: string,
  modelId: number,
  payload: AdminModelConfigPayload,
): Promise<AdminModelConfig> {
  return requestJson<AdminModelConfig>(`/admin/models/${modelId}`, {
    method: "PUT",
    accessToken,
    body: payload as unknown as Record<string, unknown>,
  });
}

export async function updateAdminModelStatus(
  accessToken: string,
  modelId: number,
  isEnabled: boolean,
): Promise<AdminModelConfig> {
  return requestJson<AdminModelConfig>(`/admin/models/${modelId}/status`, {
    method: "PATCH",
    accessToken,
    body: { is_enabled: isEnabled },
  });
}

export async function setAdminModelDefault(
  accessToken: string,
  modelId: number,
): Promise<AdminModelConfig> {
  return requestJson<AdminModelConfig>(`/admin/models/${modelId}/default`, {
    method: "PATCH",
    accessToken,
  });
}

export async function disableAdminModel(
  accessToken: string,
  modelId: number,
): Promise<AdminModelConfig> {
  return requestJson<AdminModelConfig>(`/admin/models/${modelId}`, {
    method: "DELETE",
    accessToken,
  });
}

export async function listAdminSources(
  accessToken: string,
  filters: AdminSourceFilters = {},
): Promise<AdminSourceConfigListResponse> {
  const query = buildQueryString({
    keyword: filters.keyword?.trim() || undefined,
    object_type: filters.objectType || undefined,
    authority_level: filters.authorityLevel || undefined,
    enabled_only: filters.enabledOnly || undefined,
    limit: filters.limit ?? 50,
    offset: filters.offset ?? 0,
  });

  return requestJson<AdminSourceConfigListResponse>(`/admin/sources${query}`, {
    accessToken,
  });
}

export async function updateAdminSource(
  accessToken: string,
  sourceId: number,
  payload: AdminSourceConfigPayload,
): Promise<AdminSourceConfig> {
  return requestJson<AdminSourceConfig>(`/admin/sources/${sourceId}`, {
    method: "PUT",
    accessToken,
    body: payload as unknown as Record<string, unknown>,
  });
}

export async function updateAdminSourceStatus(
  accessToken: string,
  sourceId: number,
  isEnabled: boolean,
): Promise<AdminSourceConfig> {
  return requestJson<AdminSourceConfig>(`/admin/sources/${sourceId}/status`, {
    method: "PATCH",
    accessToken,
    body: { is_enabled: isEnabled },
  });
}

export async function listAdminUsers(
  accessToken: string,
  filters: AdminUserFilters = {},
): Promise<AdminUserListResponse> {
  const query = buildQueryString({
    keyword: filters.keyword?.trim() || undefined,
    status: filters.status || undefined,
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  });

  return requestJson<AdminUserListResponse>(`/admin/users${query}`, {
    accessToken,
  });
}

export async function listAdminAuditLogs(
  accessToken: string,
  filters: AdminAuditLogFilters = {},
): Promise<AdminAuditLogListResponse> {
  const query = buildQueryString({
    keyword: filters.keyword?.trim() || undefined,
    action_type: filters.actionType?.trim() || undefined,
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  });

  return requestJson<AdminAuditLogListResponse>(`/admin/audit-logs${query}`, {
    accessToken,
  });
}

export async function listAdminTasks(
  accessToken: string,
  filters: AdminTaskFilters = {},
): Promise<ResearchTaskListResponse> {
  const query = buildQueryString({
    object_type: filters.objectType || undefined,
    status: filters.status || undefined,
    selected_model_id:
      typeof filters.selectedModelId === "number"
        ? filters.selectedModelId
        : undefined,
    keyword: filters.keyword?.trim() || undefined,
    limit: filters.limit ?? 20,
    offset: filters.offset ?? 0,
  });

  return requestJson<ResearchTaskListResponse>(`/research/tasks${query}`, {
    accessToken,
  });
}

export function formatDateTime(value: string | null): string {
  if (!value) {
    return "暂无";
  }

  // SQLite returns UTC timestamps without a zone suffix.
  const date = new Date(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?$/.test(value) ? value + "Z" : value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }

  return date.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatObjectType(value: ObjectType): string {
  const item = OBJECT_TYPE_OPTIONS.find((option) => option.value === value);
  return item?.label || value;
}

export function formatAuditActionType(value: string): string {
  const actionMap: Record<string, string> = {
    CREATE_RESEARCH_TASK: "创建调研任务",
    UPDATE_RESEARCH_TASK: "更新调研任务",
    DELETE_RESEARCH_TASK: "删除调研任务",
    CREATE_MODEL_CONFIG: "新增模型配置",
    UPDATE_MODEL_CONFIG: "更新模型配置",
    DELETE_MODEL_CONFIG: "停用模型配置",
    SET_DEFAULT_MODEL: "设置默认模型",
    CREATE_SOURCE_CONFIG: "新增信息源",
    UPDATE_SOURCE_CONFIG: "更新信息源",
    UPDATE_SOURCE_STATUS: "调整信息源状态",
    CREATE_USER: "新增用户",
    UPDATE_USER: "更新用户",
    UPDATE_USER_STATUS: "调整用户状态",
    LOGIN: "登录后台",
    LOGOUT: "退出后台",
  };

  return actionMap[value] || value.replace(/_/g, " ").toLowerCase();
}

export function formatAuditTargetType(value: string | null): string {
  if (!value) {
    return "平台";
  }

  const targetMap: Record<string, string> = {
    RESEARCH_TASK: "调研任务",
    MODEL_CONFIG: "模型配置",
    SOURCE_CONFIG: "信息源",
    USER: "用户",
    ROLE: "角色",
    AUDIT_LOG: "审计日志",
    STOCK: "股票",
    COMPANY: "公司",
    COMMODITY: "商品",
  };

  return targetMap[value] || value.replace(/_/g, " ").toLowerCase();
}

export function formatAuditDetail(value: string | null): string {
  if (!value) {
    return "当前日志没有额外描述。";
  }

  const createdTaskMatch = value.match(
    /^Created research task\s+([A-Z0-9]+)\s+for\s+([A-Z_]+):(.+)\s+and queued it\.$/,
  );
  if (createdTaskMatch) {
    return `创建调研任务 ${createdTaskMatch[1]}，对象：${formatAuditTargetType(
      createdTaskMatch[2],
    )} / ${createdTaskMatch[3]}，已进入队列。`;
  }

  return value
    .replace(/CREATE_RESEARCH_TASK/g, "创建调研任务")
    .replace(/RESEARCH_TASK/g, "调研任务")
    .replace(/STOCK/g, "股票")
    .replace(/COMPANY/g, "公司")
    .replace(/COMMODITY/g, "商品");
}

export function formatTaskStatus(value: string): string {
  switch (value) {
    case "CREATED":
    case "QUEUED":
    case "COLLECTING":
    case "PROCESSING":
    case "ANALYZING":
    case "REPORTING":
    case "COMPLETED":
    case "FAILED":
    case "CANCELLED": {
      const item = TASK_STATUS_OPTIONS.find((option) => option.value === value);
      return item?.label || value;
    }
    case "STARTED":
      return "已开始";
    case "RUNNING":
      return "进行中";
    case "SKIPPED":
      return "已跳过";
    default:
      return value;
  }
}

export function formatUserStatus(value: string): string {
  const item = USER_STATUS_OPTIONS.find((option) => option.value === value);
  return item?.label || value;
}

export function toTaskStatusClassName(value: string): string {
  return `status-badge status-${value.toLowerCase()}`;
}

export function toUserStatusClassName(value: string): string {
  return `status-badge status-user-${value.toLowerCase()}`;
}
