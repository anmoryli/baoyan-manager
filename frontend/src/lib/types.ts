export interface ProfileField {
  key: string
  value: string
  source: string
  source_version_id?: number | null
  source_excerpt?: string
  source_location?: string
  confidence?: number | null
  updated_at?: string
  label?: string
}

export interface Task {
  id: number
  stage: string
  title: string
  description: string
  status: 'todo' | 'done' | 'skipped'
  due_date?: string | null
  sort_order: number
  is_custom: boolean
  application_id?: number | null
  notice_id?: number | null
  link_url?: string
}

export interface Stage {
  key: string
  desc: string
  official_url?: string
  official_label?: string
  tasks: Task[]
  total: number
  done: number
}

export interface NextCard {
  id: string
  kind: string
  title: string
  detail: string
  action: { type: string; [k: string]: any }
  cta: string
  priority: number
  days_left?: number
}

export interface Notice {
  id: number
  source_id?: string
  url: string
  title: string
  school: string
  college: string
  program: string
  year: number | null
  category: string
  stage: string
  region: string
  disciplines: string[]
  published_at: string | null
  apply_start: string | null
  apply_end: string | null
  deadline_time_note: string
  conditions: string[]
  materials: string[]
  entry_url: string
  raw_text?: string
  summary: string
  fetched_at: string | null
  link_status: string
  in_list: boolean
  favorite: boolean
  is_aggregator: boolean
  supersedes_id?: number | null
  change_flag?: string
  apply_status?: string
  days_left?: number | null
  impact?: { applications: any[]; events: any[] }
  revisions?: any[]
  supersedes?: any
  duplicate?: any
  linked_applications?: any[]
}

export interface Source {
  id: string
  name: string
  school: string
  college: string
  kind: string
  region: string
  tags: string[]
  disciplines: string[]
  list_url: string
  enabled: boolean
  is_builtin: boolean
  last_checked_at: string | null
  last_success_at: string | null
  last_status: string
  last_error: string
  item_count: number
  notice_count: number
  config: Record<string, any>
}

export interface MaterialVersion {
  id: number
  material_id: number
  version_no: number
  file_path: string
  original_name: string
  ext: string
  size: number
  page_count: number | null
  sha256: string
  text_content: string
  ocr_used: number
  text_meta: any
  converted_path: string
  converted_at: string | null
  note: string
  created_at: string
}

export interface Material {
  id: number
  name: string
  category: string
  scope_type: 'general' | 'dedicated'
  notes: string
  current_version_id: number | null
  created_at: string
  updated_at: string
  scopes: any[]
  scope_label: string
  versions: MaterialVersion[]
  current?: MaterialVersion
  file_name?: string
  ext?: string
  size?: number
  page_count?: number | null
  text_status?: string
  ocr_used?: boolean
  used_by: number
}

export interface AppItem {
  id: number
  application_id: number
  material_id: number | null
  version_id: number | null
  label: string
  required: boolean
  format_req: string
  naming_rule: string
  max_size_mb: number | null
  max_pages: number | null
  page_range: string
  sort_order: number
  locked: boolean
  status: string
  note: string
  missing_reason: string
  material_name?: string
  material_category?: string
  scope_type?: string
  scope_label?: string
  current_version_id?: number
  original_name?: string
  ext?: string
  size?: number
  version_no?: number
  page_count?: number | null
  converted?: boolean
  converted_path?: string
  file_path?: string
  has_newer_version?: boolean
  allowed?: boolean
}

export interface AppField {
  id: number
  application_id: number
  label: string
  value: string
  required: boolean
  hint: string
  sort_order: number
}

export interface Layout {
  cover: {
    enabled: boolean
    title: string
    fields: Record<string, boolean>
    custom: { label: string; value: string }[]
    logo_path: string
  }
  toc: { enabled: boolean; title: string }
  header: { enabled: boolean; text: string }
  footer: { enabled: boolean; text: string }
  page_number: { enabled: boolean; start: number; position: string; cover_counted: boolean; show_on_cover: boolean }
  naming_rule: string
  limit_scope: string
}

export interface Application {
  id: number
  program_id: number
  program_name: string
  college_id: number
  college_name: string
  school_id: number
  school_name: string
  school_region?: string
  batch: string
  year: number | null
  status: string
  title: string
  notice_id: number | null
  apply_start: string | null
  deadline: string | null
  entry_url: string
  notes: string
  layout: Layout
  max_total_pages: number | null
  archived: number
  outcome: string
  created_at: string
  updated_at: string
  fields: AppField[]
  items: AppItem[]
  events: EventItem[]
  exports: any[]
  notice?: Notice | null
  missing_required: string[]
  item_count?: number
  missing?: number
}

export interface EventItem {
  id: number | string
  application_id?: number | null
  notice_id?: number | null
  kind: string
  title: string
  starts_at: string
  ends_at?: string | null
  is_official: boolean
  done: boolean
  remind_offsets: number[]
  remind_enabled: boolean
  source_url: string
  note: string
  application?: any
  source?: string
}

export interface Issue {
  level: 'error' | 'warn' | 'info'
  code: string
  message: string
  item_id: number | null
  fix: { type: string; item_id?: number; label: string }
}

export interface PreviewInfo {
  ok: boolean
  hash: string
  file: string
  built_at: string
  validation: Issue[]
  page_count: number
  cover_pages: number
  toc_pages: number
  entries: { label: string; start_page: number; page_count: number; item_id: number }[]
  items: { item_id: number; label: string; status: string; start_page: number | null; page_count: number }[]
  numbering: { start: number; cover_counted: boolean; skip: number }
}

export interface ToolEvent {
  tool_call_id: string
  name: string
  title: string
  args?: Record<string, string>
  status: 'running' | 'done' | 'error' | 'cancelled'
  progress?: string
  summary?: string
  sources?: { title: string; url: string; year?: number | null; published_at?: string; fetched_at?: string; verified_live?: boolean }[]
  elapsed_ms?: number
  error?: string
  expanded?: boolean
}

export interface Recommendation {
  id: number
  run_id: string
  school: string
  college: string
  program: string
  batch: string
  year: number | null
  hard_conditions: { requirement: string; text: string; your_value: any; met: boolean | null; kind: string; source_url: string; source_title: string; source_date: string; source_year: number | null; verified_live: boolean }[]
  missing_evidence: string[]
  match_reasons: { text: string; kind: string }[]
  sources: { title: string; url: string; year?: number | null; published_at?: string; fetched_at?: string; verified_live?: boolean }[]
  next_actions: string[]
  status: string
  notice_id: number | null
  application_id: number | null
}

export interface AiRun {
  id: string
  kind: string
  question: string
  status: string
  answer: string
  model: string
  error: string
  parent_run_id: string | null
  created_at: string
  finished_at: string | null
  recommendation_count?: number
}

export interface GlossaryItem {
  term: string
  short: string
  detail: string
}

export interface ReminderStatus {
  running: boolean
  state: string
  thread_alive: boolean
  last_check_at: string | null
  last_error: string
  mail_configured: boolean
  mail_enabled: boolean
  recipient: string
  missed_count: number
  failed_count: number
  sent_count: number
  pending_count: number
  check_interval: number
}
