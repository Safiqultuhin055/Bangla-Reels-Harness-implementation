// Mirrors backend/app/schemas/api.py (and the dict payloads built in the routes).

export type ProjectStatus =
  | 'draft'
  | 'generating_story'
  | 'awaiting_approval'
  | 'revising'
  | 'approved'
  | 'generating_media'
  | 'media_ready'
  | 'rendering'
  | 'completed'
  | 'rejected'
  | 'failed'

export type UserRole = 'admin' | 'editor' | 'viewer'

export type ProjectAction =
  | 'generate_story'
  | 'edit_project'
  | 'approve'
  | 'reject'
  | 'request_revision'
  | 'edit_story'
  | 'edit_scenes'
  | 'regenerate_storyboard'
  | 'run_qa'
  | 'upload_image'
  | 'upload_music'
  | 'retry'
  | 'reopen'
  | 'generate_media'
  | 'render'
  | 'download'
  | 'social_copy'

export interface ApiErrorBody {
  error: { code: string; message: string; details?: Record<string, unknown> }
}

// ---------------------------------------------------------------- auth
export interface UserOut {
  id: string
  email: string
  full_name: string
  role: UserRole
  is_active: boolean
}

export interface TokenResponse {
  access_token: string
  token_type: string
  expires_in: number
  user: UserOut
}

// ---------------------------------------------------------------- projects
export interface ProjectCreate {
  title: string
  topic: string
  category: string
  target_audience: string
  emotional_tone: string
  moral_message: string
  language: 'bn'
  duration_seconds: number
}

export type ProjectUpdate = Partial<Omit<ProjectCreate, 'language'>>

export interface ProjectSummary {
  id: string
  title: string
  topic: string
  category: string
  status: ProjectStatus
  status_message: string
  progress: number
  duration_seconds: number
  language: string
  created_at: string
  updated_at: string
  owner_email: string | null
  story_title: string | null
  duplicated_from_id: string | null
}

export interface ProjectList {
  items: ProjectSummary[]
  total: number
  page: number
  page_size: number
}

export interface SceneOut {
  id: string
  scene_number: number
  start_time: number
  duration: number
  description: string
  visual_prompt: string
  character_description: string
  camera_direction: string
  lighting: string
  mood: string
  narration: string
  subtitle_text: string
  transition: string
  image_url: string | null
  image_provider: string | null
  voice_url: string | null
  voice_duration: number | null
  /** Narration word count and budget for this scene's duration (computed by the server, same rules as Story QA). */
  word_count: number
  word_budget_min: number
  word_budget_max: number
  /** Above this Story QA fails the scene and the voice-over overruns the 60 s video. */
  word_hard_limit: number
}

export interface QACheck {
  name: string
  passed: boolean
  detail: string
}

export interface QAIssue {
  severity: 'critical' | 'major' | 'minor'
  category: string
  scene_number: number | null
  description: string
  suggestion: string
  source?: 'rule' | 'llm'
}

export interface QAReport {
  passed: boolean
  overall_score: number | null
  scores: Record<string, number>
  is_safe: boolean
  checks: QACheck[]
  issues: QAIssue[]
  revision_target: 'none' | 'story' | 'scenes'
  summary: string
  llm_review_available: boolean
  llm_error: string | null
  model: string | null
  generated_at: string
}

/** Facebook post copy of the approved story version (POST /projects/{id}/social-copy). */
export interface SocialCopy {
  title: string | null
  /** 2-5 lines separated by a newline; no hashtags. */
  caption: string | null
  hashtags: string[]
  generated_at: string | null
  model: string | null
  /** Set when the last attempt failed; an earlier title/caption/hashtags, if any, are kept alongside it. */
  error: string | null
  /** A generation job is queued or running; the previous copy, if any, is still shown. */
  pending: boolean
}

export interface StoryOut {
  id: string
  version: number
  source: string
  title: string
  category: string
  target_audience: string
  hook: string
  summary: string
  full_story: string
  emotional_climax: string
  ending: string
  moral_message: string
  visual_style: string
  revision_feedback: string | null
  qa_report: QAReport | null
  qa_passed: boolean | null
  qa_stale: boolean
  social_copy: SocialCopy | null
  created_at: string
  scenes: SceneOut[]
}

export interface ApprovalOut {
  id: string
  story_draft_id: string | null
  story_version: number | null
  decision: 'approved' | 'rejected' | 'revision_requested'
  feedback: string
  decided_by_email: string | null
  created_at: string
}

export interface VideoCheck {
  name: string
  passed: boolean
  detail: string
  critical: boolean
}

export interface VideoValidationReport {
  passed: boolean
  checks: VideoCheck[]
  duration: number | null
  width: number | null
  height: number | null
  video_codec: string | null
  audio_codec: string | null
  has_audio: boolean
  generated_at: string
}

export interface RenderOut {
  id: string
  quality: 'preview' | 'final'
  status: 'queued' | 'rendering' | 'validating' | 'completed' | 'failed'
  progress: number
  width: number | null
  height: number | null
  duration_seconds: number | null
  file_size_bytes: number | null
  video_codec: string | null
  audio_codec: string | null
  has_audio: boolean | null
  has_subtitles: boolean | null
  validation_passed: boolean | null
  validation_report: VideoValidationReport | null
  placeholder_images: number | null
  error: string | null
  created_at: string
  finished_at: string | null
  video_url: string | null
  download_url: string | null
  srt_url: string | null
}

export interface MediaProgress {
  scenes_total: number
  images_ready: number
  voices_ready: number
  subtitles_ready: boolean
  music_attached: boolean
  music_name: string | null
  placeholder_images: number
}

export interface ProjectDetail extends ProjectSummary {
  target_audience: string
  emotional_tone: string
  moral_message: string
  workflow_thread_id: string | null
  workflow_status: string | null
  workflow_node: string | null
  story: StoryOut | null
  approvals: ApprovalOut[]
  renders: RenderOut[]
  media: MediaProgress | null
  approved: boolean
  available_actions: ProjectAction[]
}

export interface ProjectStatusOut {
  id: string
  status: ProjectStatus
  status_message: string
  progress: number
  workflow_status: string | null
  workflow_node: string | null
  media: MediaProgress | null
  latest_render: RenderOut | null
  available_actions: ProjectAction[]
  /** A Facebook post copy job is queued or running (the project status is not affected by it). */
  social_copy_pending: boolean
  updated_at: string
}

export interface JobAccepted {
  project_id: string
  status: ProjectStatus
  message: string
}

// ---------------------------------------------------------------- edits / actions
export interface StoryUpdate {
  title?: string
  hook?: string
  summary?: string
  full_story?: string
  emotional_climax?: string
  ending?: string
  moral_message?: string
  visual_style?: string
}

export interface SceneUpdate {
  description?: string
  visual_prompt?: string
  character_description?: string
  camera_direction?: string
  lighting?: string
  mood?: string
  narration?: string
  subtitle_text?: string
  transition?: string
}

export type RenderQuality = 'preview' | 'final'

export interface MediaRequest {
  regenerate_images: boolean
  regenerate_voice: boolean
  render_after: boolean
  quality: RenderQuality | null
}

export interface MusicUploadResult {
  id: string
  duration_seconds: number | null
  original_name: string | null
}

// ---------------------------------------------------------------- history / dashboard
export interface GenerationLogOut {
  id: string
  agent: string
  model: string
  status: 'success' | 'error'
  attempts: number
  prompt_tokens: number | null
  completion_tokens: number | null
  latency_ms: number | null
  error_message: string | null
  created_at: string
}

export interface AuditOut {
  id: string
  project_id: string | null
  action: string
  message: string
  actor_email: string | null
  created_at: string
  project_title: string | null
  /** Wall-clock seconds of the pipeline step this entry records (null for other events). */
  duration_s?: number | null
}

/** Seconds one scene took inside a step; null means its image / voice was reused. */
export interface SceneTiming {
  scene: number
  image_s?: number | null
  voice_s?: number | null
  clip_s?: number | null
}

/** Sub-stage seconds of a step, e.g. narration_s / clips_s / compose_s for a render. */
export interface StepSubTimings {
  scenes?: SceneTiming[]
  [stage: string]: number | SceneTiming[] | undefined
}

export interface StepTiming {
  step: 'story' | 'scenes' | 'story_qa' | 'media' | 'render' | 'video_qa'
  label: string
  duration_s: number
  at: string
  details: { timings?: StepSubTimings; quality?: string; [key: string]: unknown }
}

export interface ProjectTimings {
  steps: StepTiming[]
  total_s: number
}

export interface StoryVersion {
  id: string
  version: number
  title: string
  source: string
  qa_passed: boolean | null
  revision_feedback: string | null
  created_at: string
  is_current: boolean
}

export interface ProjectHistory {
  generation_logs: GenerationLogOut[]
  audit: AuditOut[]
  approvals: ApprovalOut[]
  story_versions: StoryVersion[]
}

export interface SystemStatus {
  database: { ok: boolean; detail: string }
  ffmpeg: { ok: boolean; version: string | null }
  ollama: { configured: boolean; model: string | null; base_url: string }
  llm?: { provider: LLMProvider; configured: boolean; model: string | null; local: boolean }
  tts: { engine: string; available: boolean; detail: string }
  image_provider: string
  storage: { total_gb: number; free_gb: number }
}

export interface DashboardSummary {
  total_projects: number
  draft_projects: number
  pending_approvals: number
  in_progress: number
  completed_reels: number
  failed_jobs: number
  recent_activity: AuditOut[]
  system: SystemStatus
}

// ---------------------------------------------------------------- settings
export type TTSEngineName = 'mms' | 'espeak' | 'piper' | 'gemini'

export type LLMProvider = 'ollama' | 'gemini'

export interface RuntimeSettings {
  llm_provider: LLMProvider
  ollama_model: string
  gemini_model: string
  llm_temperature: number
  max_qa_auto_revisions: number
  tts_engine: TTSEngineName
  tts_speed: number
  tts_voice: string
  image_provider: 'placeholder' | 'comfyui'
  default_render_quality: RenderQuality
  subtitle_font: string
  subtitle_font_size: number
  show_onscreen_text: boolean
  transition_seconds: number
  music_volume: number
  duration_tolerance_seconds: number
}

export interface TTSEngineStatus {
  name: TTSEngineName
  available: boolean
  detail: string
  quality: string
  license: string
}

export interface SettingsOut {
  runtime: RuntimeSettings
  environment: Record<string, string | number | boolean | null>
  ollama_api_key_configured: boolean
  llm_providers?: Record<LLMProvider, { configured: boolean; local: boolean; base_url: string; key_env: string }>
  tts_engines: TTSEngineStatus[]
  ffmpeg: { found: boolean; version: string | null; custom_path: boolean }
  storage: { total_gb: number; free_gb: number; max_upload_mb: number }
}

export type SettingsUpdate = Partial<RuntimeSettings>

export interface OllamaTestResult {
  ok?: boolean
  provider?: LLMProvider
  message?: string
  base_url?: string
  model?: string
  models_available?: number
  model_listed?: boolean | null
  models_error?: string
  latency_ms?: number
  reply_excerpt?: string
}

export interface OllamaModels {
  models: string[]
  selected: string | null
  provider?: LLMProvider
}
