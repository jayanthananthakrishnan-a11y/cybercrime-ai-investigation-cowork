export type UserRole = 'IO' | 'ADMIN';

export interface UserSummary {
  id: string;
  username: string;
  full_name: string;
  badge_no: string | null;
  role: UserRole;
  is_active: boolean;
  inactivity_timeout_min: number;
  last_login_at: string | null;
  created_at: string;
}

export interface LoginResponse {
  access_token: string;
  token_type: string;
  user: UserSummary;
  is_locked: boolean;
}

export interface MeResponse {
  user: UserSummary;
  is_locked: boolean;
  computer_name: string;
  last_activity_at: string;
  expires_at: string;
}

export interface AuditLogItem {
  id: number;
  event_type: string;
  user_id: string | null;
  username: string | null;
  role: string | null;
  computer_name: string;
  case_id: string | null;
  source_file_ref: string | null;
  model_version: string | null;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface AuditLogPage {
  total: number;
  page: number;
  page_size: number;
  items: AuditLogItem[];
}

export interface ModelReleaseItem {
  id: string;
  name: string;
  version: string;
  base_model: string;
  quantization: string;
  license: string;
  ollama_tag: string;
  sha256_hash: string | null;
  status: string;
  is_active: boolean;
  installed_at: string | null;
  notes: string | null;
  created_at: string;
}

const TOKEN_KEY = 'tnp_session_token';
const API_BASE =
  typeof window !== 'undefined' && window.location.protocol === 'file:'
    ? 'http://127.0.0.1:8765'
    : '';

export function getStoredToken(): string | null {
  return window.sessionStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    window.sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    window.sessionStorage.removeItem(TOKEN_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (!headers.has('Content-Type') && init.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  const resp = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!resp.ok) {
    let detail = resp.statusText;
    try {
      const body = await resp.json();
      if (body?.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      // ignore non-JSON errors
    }
    throw new ApiError(resp.status, detail);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  login: (username: string, password: string) =>
    request<LoginResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ status: string }>('/api/auth/logout', { method: 'POST' }),
  me: () => request<MeResponse>('/api/auth/me'),
  heartbeat: () => request<{ status: string }>('/api/auth/heartbeat', { method: 'POST' }),
  lock: () => request<{ is_locked: boolean }>('/api/auth/lock', { method: 'POST' }),
  unlock: (password: string) =>
    request<{ is_locked: boolean }>('/api/auth/unlock', {
      method: 'POST',
      body: JSON.stringify({ password }),
    }),

  listUsers: () => request<UserSummary[]>('/api/admin/users'),
  createUser: (payload: {
    username: string;
    full_name: string;
    badge_no?: string | null;
    role: UserRole;
    password: string;
    inactivity_timeout_min: number;
  }) =>
    request<UserSummary>('/api/admin/users', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateUser: (
    userId: string,
    payload: Partial<{ full_name: string; badge_no: string; is_active: boolean; inactivity_timeout_min: number }>
  ) =>
    request<UserSummary>(`/api/admin/users/${userId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  resetUserPassword: (userId: string, new_password: string) =>
    request<{ status: string }>(`/api/admin/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password }),
    }),

  listAudit: (params: { page: number; page_size: number; event_type?: string; username?: string }) => {
    const qs = new URLSearchParams({
      page: String(params.page),
      page_size: String(params.page_size),
    });
    if (params.event_type) qs.set('event_type', params.event_type);
    if (params.username) qs.set('username', params.username);
    return request<AuditLogPage>(`/api/admin/audit?${qs.toString()}`);
  },

  exportAudit: async (format: 'csv' | 'json', filters?: { event_type?: string; username?: string }) => {
    const token = getStoredToken();
    const qs = new URLSearchParams({ format });
    if (filters?.event_type) qs.set('event_type', filters.event_type);
    if (filters?.username) qs.set('username', filters.username);
    const resp = await fetch(`${API_BASE}/api/admin/audit/export?${qs.toString()}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      throw new ApiError(resp.status, 'Audit export failed');
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `audit_log.${format}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },

  listModels: () => request<ModelReleaseItem[]>('/api/admin/models'),

  // Phase 2: Cases & Evidence Folder Scanner
  listCases: () => request<CaseSummaryItem[]>('/api/cases'),
  createCase: (payload: {
    crime_number: string;
    incident_date?: string | null;
    station: string;
    district: string;
    description?: string | null;
    evidence_folder_path?: string | null;
  }) =>
    request<CaseSummaryItem>('/api/cases', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateCase: (
    caseId: string,
    payload: Partial<{ status: CaseStatus; description: string; station: string; district: string }>
  ) =>
    request<CaseSummaryItem>(`/api/cases/${caseId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  assignFolder: (caseId: string, evidence_folder_path: string) =>
    request<CaseSummaryItem>(`/api/cases/${caseId}/assign-folder`, {
      method: 'POST',
      body: JSON.stringify({ evidence_folder_path }),
    }),
  scanCase: (caseId: string) =>
    request<ScanSummaryResponse>(`/api/cases/${caseId}/scan`, { method: 'POST' }),
  verifyCaseIntegrity: (caseId: string) =>
    request<ScanSummaryResponse>(`/api/cases/${caseId}/verify-integrity`, { method: 'POST' }),
  listCaseFiles: (caseId: string) => request<CaseFileItem[]>(`/api/cases/${caseId}/files`),
  overrideFileType: (caseId: string, fileId: string, record_type: RecordType) =>
    request<CaseFileItem>(`/api/cases/${caseId}/files/${fileId}`, {
      method: 'PATCH',
      body: JSON.stringify({ record_type }),
    }),
  adminListCases: () => request<CaseSummaryItem[]>('/api/admin/cases'),

  // Phase 3: Deterministic Parsing, Import Summary & Record Queries
  parseCaseFiles: (caseId: string, file_ids?: string[]) =>
    request<IngestionJobOut>(`/api/cases/${caseId}/parse`, {
      method: 'POST',
      body: JSON.stringify({ file_ids: file_ids ?? null }),
    }),
  parseSingleFile: (caseId: string, fileId: string) =>
    request<IngestionJobOut>(`/api/cases/${caseId}/files/${fileId}/parse`, {
      method: 'POST',
    }),
  getImportSummary: (caseId: string) =>
    request<ImportSummaryResponse>(`/api/cases/${caseId}/import-summary`),
  queryRecords: (caseId: string, recordType: Exclude<RecordType, 'OTHER'>, page = 1, pageSize = 25, search = '') => {
    const qs = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
    if (search.trim()) qs.set('search', search.trim());
    return request<PaginatedRecordsResponse>(`/api/cases/${caseId}/records/${recordType}?${qs.toString()}`);
  },
  listRejections: (caseId: string) =>
    request<RejectionItemOut[]>(`/api/cases/${caseId}/rejections`),

  // Phase 4: Analysis, Correlation & Cross-Case Entity Links
  runAnalysis: (caseId: string) =>
    request<AnalysisSnapshotResponse>(`/api/cases/${caseId}/analysis/run`, {
      method: 'POST',
      body: JSON.stringify({}),
    }),
  getLatestAnalysis: (caseId: string) =>
    request<AnalysisSnapshotResponse>(`/api/cases/${caseId}/analysis`),
  getCrossCaseLinks: (caseId: string) =>
    request<CrossCaseLinkItem[]>(`/api/cases/${caseId}/cross-case-links`),

  // Phase 5: Local LLM Bilingual Chat & On-Demand Legal Guidance
  getLlmStatus: () => request<LLMStatusResponse>('/api/llm/status'),
  listChatSessions: (caseId: string) =>
    request<ChatSessionItem[]>(`/api/cases/${caseId}/chat/sessions`),
  createChatSession: (caseId: string, title: string, language_mode: LanguageMode) =>
    request<ChatSessionItem>(`/api/cases/${caseId}/chat/sessions`, {
      method: 'POST',
      body: JSON.stringify({ title, language_mode }),
    }),
  listChatMessages: (caseId: string, sessionId: string) =>
    request<ChatMessageItem[]>(`/api/cases/${caseId}/chat/sessions/${sessionId}/messages`),
  sendChatMessage: (caseId: string, sessionId: string, content: string, language_mode?: LanguageMode) =>
    request<{ user_message: ChatMessageItem; assistant_message: ChatMessageItem }>(
      `/api/cases/${caseId}/chat/sessions/${sessionId}/messages`,
      {
        method: 'POST',
        body: JSON.stringify({ content, language_mode }),
      }
    ),
  getLegalGuidance: (caseId: string, language: 'en' | 'ta' | 'tanglish', topic?: string) =>
    request<LegalGuidanceResponse>(`/api/cases/${caseId}/legal-guidance`, {
      method: 'POST',
      body: JSON.stringify({ language, topic: topic || null }),
    }),

  // Phase 6: Documents, Versioning, OCR Status & Admin Anonymised Export
  listDocTemplates: () => request<DocTemplateItem[]>('/api/documents/templates'),
  listCaseDocuments: (caseId: string) =>
    request<GeneratedDocumentItem[]>(`/api/cases/${caseId}/documents`),
  generateDocument: (
    caseId: string,
    payload: {
      template_key: string;
      file_format: 'DOCX' | 'PDF' | 'TXT';
      language: 'en' | 'ta' | 'tanglish';
      include_legal_refs: boolean;
      extra_fields?: Record<string, string>;
    }
  ) =>
    request<GeneratedDocumentItem>(`/api/cases/${caseId}/documents/generate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  downloadDocument: async (caseId: string, docId: string, fileName: string) => {
    const token = getStoredToken();
    const resp = await fetch(`${API_BASE}/api/cases/${caseId}/documents/${docId}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new ApiError(resp.status, 'Document download failed');
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = fileName;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
  getDocumentHtml: async (caseId: string, docId: string): Promise<string> => {
    const token = getStoredToken();
    const resp = await fetch(`${API_BASE}/api/cases/${caseId}/documents/${docId}/html`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new ApiError(resp.status, 'Document HTML fetch failed');
    return await resp.text();
  },
  getOcrStatus: () => request<OcrStatusResponse>('/api/ocr/status'),
  exportAnonymizedDataset: async () => {
    const token = getStoredToken();
    const resp = await fetch(`${API_BASE}/api/admin/exports/anonymized`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ include_chat_stats: true, include_record_aggregates: true }),
    });
    if (!resp.ok) throw new ApiError(resp.status, 'Anonymized export failed');
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `anonymized_export.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },
};

export interface DocTemplateItem {
  template_key: string;
  name: string;
  name_ta: string | null;
  doc_kind: 'REPORT' | 'LETTER' | 'EMAIL_DRAFT';
  description: string | null;
  placeholders_json: string[];
  is_builtin: boolean;
}

export interface GeneratedDocumentItem {
  id: string;
  case_id: string;
  template_key: string;
  title: string;
  doc_kind: 'REPORT' | 'LETTER' | 'EMAIL_DRAFT';
  file_format: 'DOCX' | 'PDF' | 'TXT';
  language: string;
  version: number;
  file_name: string;
  file_size_bytes: number;
  sha256_hash: string;
  include_legal_refs: boolean;
  model_version: string | null;
  generated_by_username: string;
  created_at: string;
}

export interface OcrStatusResponse {
  available: boolean;
  engine: string;
  binary_path: string | null;
  tamil_pack_available: boolean;
  install_hint: string | null;
}

export type LanguageMode = 'AUTO' | 'en' | 'ta' | 'tanglish';

export interface LLMStatusResponse {
  base_url: string;
  configured_model: string;
  reachable: boolean;
  installed_models: string[];
  active_model_installed: boolean;
  mode: string;
}

export interface ChatSessionItem {
  id: string;
  case_id: string;
  title: string;
  language_mode: LanguageMode;
  created_at: string;
  updated_at: string;
}

export interface ChatCitation {
  case_id?: string;
  crime_number?: string | null;
  table: string;
  file_name: string;
  source_row_or_page: number | null;
  record_id?: number | null;
}

export interface ChatMessageItem {
  id: string;
  session_id: string;
  case_id: string;
  role: 'user' | 'assistant';
  content: string;
  language: 'en' | 'ta' | 'tanglish';
  tool_trace_json: Array<{ tool: string; [k: string]: unknown }>;
  citations_json: ChatCitation[];
  flags_json: Record<string, unknown>;
  model_version: string | null;
  created_at: string;
}

export interface LegalGuidanceResponse {
  case_id: string;
  advisory_banner: string;
  language: 'en' | 'ta' | 'tanglish';
  provisions: Array<{
    act: string;
    section: string;
    legacy_equivalent: string | null;
    title: string;
    description: string;
    description_ta: string;
    case_basis: string;
    citations: ChatCitation[];
    verification_note: string;
  }>;
}

export interface CrossCaseLinkItem {
  id: string;
  case_id: string;
  linked_case_id: string;
  linked_crime_number: string | null;
  linked_station: string | null;
  entity_type: string;
  match_basis: 'EXACT_IDENTIFIER' | 'EXACT_BLIND_INDEX';
  display_value_masked: string;
  case_occurrence_count: number;
  linked_case_occurrence_count: number;
  provenance_json: Array<{
    case_id: string;
    crime_number: string;
    table: string;
    file_name: string;
    source_row_or_page: number;
    record_id: number;
  }>;
  computed_at: string;
}

export interface AnalysisSnapshotResponse {
  id: string;
  case_id: string;
  indicator_disclaimer: string;
  computed_at: string;
  summary: {
    cdr: {
      total_calls: number;
      total_duration_sec: number;
      unique_numbers: number;
      repeat_contacts_count: number;
      unique_once_contacts_count: number;
      night_window_ist: string;
      night_calls_count: number;
      forwarded_calls_count: number;
      top_contacts: Array<{ number: string; call_count: number; total_duration_sec: number; outgoing: number; incoming: number; forwarded: number }>;
      busiest_days: Array<{ date: string; call_count: number; total_duration_sec: number }>;
      shared_imeis: Array<{ imei: string; distinct_numbers_count: number; numbers: string[]; cdr_rows_count: number }>;
      timeline_bursts: Array<{ hour_ist: string; call_count: number; threshold: number }>;
    };
    ipdr: {
      total_sessions: number;
      total_volume_bytes: number;
      night_sessions_count: number;
      top_public_ips: Array<{ ip: string; sessions: number; volume_bytes: number }>;
      top_dst_ips: Array<{ ip: string; sessions: number; volume_bytes: number }>;
      port_summary: Array<{ port: number; protocol_hint: string; sessions: number }>;
    };
    bank: {
      total_transactions: number;
      total_credits: string;
      total_debits: string;
      net_flow: string;
      accounts_masked: string[];
      high_value_credits: Array<{ txn_date: string | null; account_no_masked: string | null; amount_str: string; mode: string | null; counterparty: string | null }>;
      high_value_debits: Array<{ txn_date: string | null; account_no_masked: string | null; amount_str: string; mode: string | null; counterparty: string | null }>;
      rapid_passthrough_indicators: Array<{ account_no_masked: string | null; credit_amount: string; debit_amount: string; outflow_ratio: number; minutes_apart: number }>;
      round_amount_transfers: Array<{ direction: string; amount_str: string; txn_date: string | null; account_no_masked: string | null }>;
      repeat_counterparties: Array<{ counterparty: string; txn_count: number; total_credit: string; total_debit: string }>;
    };
    correlation: {
      cdr_caf_links: Array<{ phone_number: string; subscriber_name: string | null; operator: string | null; id_number_masked: string | null; cdr_call_count: number; imei_seen_in_cdr: boolean }>;
      cdr_bank_matches: Array<{ delta_minutes: number; calling_number: string; called_number: string; account_no_masked: string | null; credit: string | null; debit: string | null }>;
      cdr_ipdr_matches: Array<{ subscriber_number: string | null; public_ip: string | null; dst_ip: string | null; dst_port: number | null }>;
      timeline: Array<{ timestamp_ist: string; source_type: string; summary: string; citation: { file_name: string; source_row_or_page: number } }>;
    };
    next_steps: Array<{ step: string; step_ta: string; triggering_finding: string }>;
  };
  cross_case_links: CrossCaseLinkItem[];
}

export interface IngestionJobItemOut {
  id: string;
  case_file_id: string;
  file_name: string | null;
  relative_path: string | null;
  record_type: string;
  status: string;
  rows_read: number;
  rows_parsed: number;
  rows_rejected: number;
  duration_ms: number;
  warnings_json: string[];
  error_message: string | null;
}

export interface IngestionJobOut {
  id: string;
  case_id: string;
  job_type: string;
  status: string;
  files_total: number;
  files_completed: number;
  files_failed: number;
  rows_read: number;
  rows_parsed: number;
  rows_rejected: number;
  warnings_count: number;
  duration_ms: number;
  started_at: string | null;
  completed_at: string | null;
  items: IngestionJobItemOut[];
}

export interface ImportSummaryResponse {
  case_id: string;
  total_files: number;
  parsed_files: number;
  needs_ocr_files: number;
  failed_files: number;
  total_rows_read: number;
  total_rows_parsed: number;
  total_rows_rejected: number;
  total_warnings: number;
  counts_by_record_type: Record<string, number>;
  latest_job: IngestionJobOut | null;
  files: CaseFileItem[];
}

export interface RejectionItemOut {
  id: number;
  case_file_id: string;
  file_name: string | null;
  source_row_or_page: number;
  reason_code: string;
  reason_text: string;
  created_at: string;
}

export interface PaginatedRecordsResponse {
  record_type: RecordType;
  total: number;
  page: number;
  page_size: number;
  items: Record<string, unknown>[];
}

export type CaseStatus = 'OPEN' | 'UNDER_ANALYSIS' | 'CLOSED';
export type RecordType = 'CDR' | 'IPDR' | 'CAF' | 'BANK' | 'OTHER';

export interface CaseSummaryItem {
  id: string;
  owner_user_id: string;
  owner_username: string | null;
  crime_number: string;
  incident_date: string | null;
  station: string;
  district: string;
  description: string | null;
  evidence_folder_path: string | null;
  output_folder_path: string;
  status: CaseStatus;
  file_count: number;
  ready_count: number;
  needs_ocr_count: number;
  mismatch_count: number;
  missing_count: number;
  last_activity_at: string;
  created_at: string;
  updated_at: string;
}

export interface CaseFileItem {
  id: string;
  case_id: string;
  relative_path: string;
  file_name: string;
  file_ext: string | null;
  mime_type: string | null;
  file_size_bytes: number | null;
  file_mtime_utc: string | null;
  detected_file_kind: string;
  detected_record_type: RecordType;
  confirmed_record_type: RecordType | null;
  effective_record_type: RecordType;
  sha256_hash: string | null;
  previous_sha256_hash: string | null;
  hashed_at: string | null;
  status: string;
  skip_reason: string | null;
  is_missing: boolean;
  rows_read: number;
  rows_parsed: number;
  rows_rejected: number;
  warnings_json: string[];
  last_scanned_at: string | null;
  created_at: string;
}

export interface ScanSummaryResponse {
  case_id: string;
  mode: 'SCAN' | 'VERIFY';
  scanned_at: string;
  files_total: number;
  files_new: number;
  files_unchanged: number;
  files_ready: number;
  files_needs_ocr: number;
  files_unsupported: number;
  files_failed: number;
  files_skipped_symlink: number;
  hash_mismatches: number;
  missing_files: number;
  warnings: string[];
  files: CaseFileItem[];
}
