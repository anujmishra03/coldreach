export interface User {
  id: string
  email: string
  full_name: string
  created_at: string
}

export interface Profile {
  user_id: string
  full_name: string
  email_address: string
  phone: string
  education: string
  current_role: string
  skills: string[]
  projects: string[]
  experience: string[]
  achievements: string[]
  technologies: string[]
  portfolio_url: string
  github_url: string
  linkedin_url: string
  additional_info: string
  resume_summary: string
  analysis_source: string
  updated_at?: string
}

export interface Resume {
  id: string
  original_filename: string
  size_bytes: number
  extracted_text: string
  analysis_json: Record<string, string[]> | null
  analysis_source: string
  status: string
  error_message: string
  created_at: string
}

export interface Draft {
  id: string
  name: string
  original_body: string
  purpose: string
  target_job_role: string
  tone: string
  important_points: string[]
  do_not_change: string[]
  desired_length: string
  parsed_json: Record<string, unknown> | null
  created_at: string
  updated_at: string
}

export interface Contact {
  id: string
  company: string
  recipient_name: string
  email: string
  job_role: string
  company_description: string
  additional_context: string
  source: string
  created_at: string
}

export interface ImportPreviewRow {
  row_number: number
  company: string
  recipient_name: string
  email: string
  job_role: string
  company_description: string
  additional_context: string
  valid: boolean
  errors: string[]
  warnings: string[]
  is_duplicate: boolean
}

export interface ImportPreview {
  total_rows: number
  valid_rows: number
  invalid_rows: number
  duplicate_rows: number
  rows: ImportPreviewRow[]
}

export interface Campaign {
  id: string
  name: string
  status: string
  draft_id: string | null
  resume_id: string | null
  ai_provider: string
  ai_model: string
  tone_override: string
  daily_send_limit: number
  delay_seconds: number
  max_retries: number
  pause_reason: string
  created_at: string
  updated_at: string
}

export interface GeneratedEmail {
  id: string
  campaign_id: string
  contact_id: string
  recipient_name: string
  company: string
  recipient_email: string
  subject: string
  body: string
  resume_attached: boolean
  personalization_status: string
  personalization_mode: string
  personalization_notes: string
  conservative: boolean
  approval_status: string
  send_status: string
  error_message: string
  sent_at: string | null
  accepted_at: string | null
  replied_at: string | null
}

export interface Integration {
  provider: string
  email_address: string
  status: string
  smtp_host: string
  smtp_port: number
  smtp_mode: string
  scopes: string
  last_error: string
  updated_at?: string
}

export interface Analytics {
  totals: Record<string, number>
  campaigns: Array<Record<string, any>>
  definitions: Record<string, string>
}
