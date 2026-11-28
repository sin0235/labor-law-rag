export interface AuthUser {
  id: string;
  google_sub: string;
  email: string;
  email_verified: boolean;
  name: string;
  avatar_url: string;
  role: 'admin' | 'user';
  created_at: string;
  last_login_at: string;
}

export interface AuthMeResponse {
  auth_enabled: boolean;
  google_enabled: boolean;
  auth_required: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  csrf_token: string | null;
}

export interface AdminOverviewResponse {
  counts: {
    users: number;
    admins: number;
    active_sessions: number;
    conversations: number;
    messages: number;
    cache_entries: number;
    cache_hits: number;
    guardrail_blocked: number;
    out_of_scope: number;
    answered_total: number;
  };
  status_breakdown: Array<{ status: string; count: number }>;
  daily_activity: Array<{
    date: string;
    answered: number;
    blocked: number;
    out_of_scope: number;
  }>;
  system: {
    mode: string;
    gpu_worker_status: string;
    snapshot_cutoff: string | null;
    corpus_documents: number;
    guardrails_mode: string;
    auto_compact_trigger_tokens: number;
    model_max_context_tokens: number;
    recent_window_turns: number;
    default_admin_emails: string[];
  };
  recent_conversations: AdminConversationRow[];
}

export interface AdminUserRow extends AuthUser {
  conversation_count: number;
  active_sessions: number;
}

export interface AdminConversationRow {
  id: string;
  title: string;
  title_source: string;
  pinned: boolean;
  message_count: number;
  created_at: string;
  updated_at: string;
  user_email: string;
  user_name: string;
  last_status: string;
  last_guardrail_rule: string;
  has_compact_summary: boolean;
  compacted_seq: number;
}

export interface AdminConversationDetail {
  id: string;
  title: string;
  context_summary: string;
  compacted_seq: number;
  messages: Array<{
    id: string;
    seq: number;
    role: 'user' | 'assistant';
    text?: string;
    result?: {
      status?: string;
      reason_code?: string;
      answer?: string;
      guardrail?: { category?: string; rule_id?: string };
    };
    created_at: string;
  }>;
}

async function requestJson<T>(
  url: string,
  options: RequestInit = {},
  csrfToken?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (csrfToken) {
    headers.set('X-CSRF-Token', csrfToken);
  }
  const resp = await fetch(url, {
    ...options,
    credentials: 'include',
    headers
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(
      typeof data?.detail === 'string' ? data.detail : `Lỗi máy chủ (${resp.status})`
    );
  }
  return data as T;
}

export function fetchAuthMe(): Promise<AuthMeResponse> {
  return requestJson<AuthMeResponse>('/api/auth/me');
}

export function logoutSession(csrfToken?: string | null): Promise<{ logged_out: boolean }> {
  return requestJson<{ logged_out: boolean }>('/api/auth/logout', { method: 'POST' }, csrfToken);
}

export function fetchAdminOverview(): Promise<AdminOverviewResponse> {
  return requestJson<AdminOverviewResponse>('/api/admin/overview');
}

export function fetchAdminUsers(q = ''): Promise<{
  users: AdminUserRow[];
  default_admin_emails: string[];
}> {
  const qs = q.trim() ? `?q=${encodeURIComponent(q.trim())}` : '';
  return requestJson(`/api/admin/users${qs}`);
}

export function updateAdminUserRole(
  userId: string,
  role: 'admin' | 'user',
  csrfToken?: string | null
): Promise<{ user: AuthUser }> {
  return requestJson(
    `/api/admin/users/${encodeURIComponent(userId)}/role`,
    {
      method: 'PATCH',
      body: JSON.stringify({ role })
    },
    csrfToken
  );
}

export function fetchAdminConversations(params?: {
  q?: string;
  status?: string;
  limit?: number;
}): Promise<{ conversations: AdminConversationRow[] }> {
  const search = new URLSearchParams();
  if (params?.q?.trim()) search.set('q', params.q.trim());
  if (params?.status?.trim()) search.set('status', params.status.trim());
  if (params?.limit) search.set('limit', String(params.limit));
  const qs = search.toString() ? `?${search.toString()}` : '';
  return requestJson(`/api/admin/conversations${qs}`);
}

export function fetchAdminConversationDetail(
  convId: string
): Promise<{ conversation: AdminConversationDetail }> {
  return requestJson(`/api/admin/conversations/${encodeURIComponent(convId)}`);
}

export function deleteAdminConversation(
  convId: string,
  csrfToken?: string | null
): Promise<{ deleted: boolean; id: string }> {
  return requestJson(
    `/api/admin/conversations/${encodeURIComponent(convId)}`,
    { method: 'DELETE' },
    csrfToken
  );
}

export function clearAdminCache(csrfToken?: string | null): Promise<{ cleared: number }> {
  return requestJson('/api/admin/cache/clear', { method: 'POST' }, csrfToken);
}
