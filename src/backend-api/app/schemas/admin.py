from datetime import datetime

from pydantic import BaseModel, Field


class AdminAuditActorResponse(BaseModel):
    id: int
    username: str
    display_name: str | None


class AdminAuditLogResponse(BaseModel):
    id: int
    action_type: str
    target_type: str
    target_id: str | None
    action_detail: str | None
    ip_address: str | None
    created_at: datetime
    user: AdminAuditActorResponse | None


class AdminAuditLogListResponse(BaseModel):
    items: list[AdminAuditLogResponse]
    total: int
    limit: int
    offset: int


class AdminModelConfigResponse(BaseModel):
    id: int
    provider_code: str
    model_name: str
    display_name: str
    scene_type: str
    api_base_url: str | None
    api_key_masked: str | None
    is_enabled: bool
    is_default: bool
    config_json: dict
    created_at: datetime
    updated_at: datetime


class AdminModelConfigListResponse(BaseModel):
    items: list[AdminModelConfigResponse]
    total: int
    limit: int
    offset: int


class AdminModelConfigUpsertRequest(BaseModel):
    provider_code: str = Field(min_length=1, max_length=50)
    model_name: str = Field(min_length=1, max_length=100)
    display_name: str = Field(min_length=1, max_length=120)
    scene_type: str = Field(default="GENERAL", max_length=40)
    api_base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=5000)
    is_enabled: bool = True
    is_default: bool = False
    config_json: dict = Field(default_factory=dict)


class AdminModelStatusRequest(BaseModel):
    is_enabled: bool


class AdminSourceConfigResponse(BaseModel):
    id: int
    source_code: str
    source_name: str
    object_type: str
    source_type: str
    base_url: str | None
    authority_level: str
    priority_weight: float
    is_enabled: bool
    strategy_json: dict
    created_at: datetime
    updated_at: datetime


class AdminSourceConfigListResponse(BaseModel):
    items: list[AdminSourceConfigResponse]
    total: int
    limit: int
    offset: int


class AdminSourceConfigUpdateRequest(BaseModel):
    source_name: str = Field(min_length=1, max_length=120)
    object_type: str = Field(min_length=1, max_length=20)
    source_type: str = Field(min_length=1, max_length=20)
    base_url: str | None = Field(default=None, max_length=500)
    authority_level: str = Field(min_length=1, max_length=20)
    priority_weight: float = Field(ge=0, le=100)
    is_enabled: bool = True
    strategy_json: dict = Field(default_factory=dict)


class AdminSourceStatusRequest(BaseModel):
    is_enabled: bool


class AdminUserSummaryResponse(BaseModel):
    id: int
    username: str
    email: str
    display_name: str | None
    status: str
    roles: list[str]
    last_login_at: datetime | None
    created_at: datetime
    updated_at: datetime
    research_task_count: int


class AdminUserListResponse(BaseModel):
    items: list[AdminUserSummaryResponse]
    total: int
    limit: int
    offset: int


class AdminRecentTaskResponse(BaseModel):
    id: int
    task_no: str
    object_type: str
    object_name: str
    task_title: str
    status: str
    current_stage: str
    progress_percent: int
    created_at: datetime
    selected_model_name: str | None


class AdminOverviewMetricsResponse(BaseModel):
    total_users: int
    active_users: int
    admin_users: int
    total_tasks: int
    queued_tasks: int
    running_tasks: int
    completed_tasks: int
    failed_tasks: int
    enabled_models: int
    enabled_sources: int
    total_audit_logs: int


class AdminOverviewResponse(BaseModel):
    metrics: AdminOverviewMetricsResponse
    recent_tasks: list[AdminRecentTaskResponse]
    recent_audit_logs: list[AdminAuditLogResponse]
