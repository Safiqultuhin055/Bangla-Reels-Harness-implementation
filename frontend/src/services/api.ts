import type {
  ApiErrorBody,
  DashboardSummary,
  JobAccepted,
  MediaRequest,
  MusicUploadResult,
  OllamaModels,
  OllamaTestResult,
  ProjectCreate,
  ProjectDetail,
  ProjectHistory,
  ProjectList,
  ProjectStatusOut,
  ProjectTimings,
  ProjectUpdate,
  RenderQuality,
  SceneOut,
  SceneUpdate,
  SettingsOut,
  SettingsUpdate,
  StoryOut,
  StoryUpdate,
  TokenResponse,
  TTSEngineName,
  UserOut,
} from '../types/api'

// Empty base -> relative URLs served through the Vite proxy (/api -> backend).
const BASE = (import.meta.env.VITE_API_BASE_URL ?? '').toString().replace(/\/+$/, '')
export const API_ROOT = `${BASE}/api/v1`

/** Media URLs from the API are relative (/api/v1/media/...?token=); prefix the API origin if one is configured. */
export function mediaUrl(path: string | null | undefined): string | undefined {
  if (!path) return undefined
  if (/^https?:\/\//i.test(path)) return path
  return `${BASE}${path}`
}

export class ApiError extends Error {
  status: number
  code: string
  details: Record<string, unknown>

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.details = details
  }
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const errors = err.details?.errors
    if (Array.isArray(errors) && errors.length) {
      const first = errors[0] as { loc?: string[]; msg?: string }
      return `${err.message}: ${(first.loc ?? []).filter((p) => p !== 'body').join('.')} ${first.msg ?? ''}`.trim()
    }
    return err.message
  }
  if (err instanceof Error) return err.message
  return 'Something went wrong'
}

// ---------------------------------------------------------------- token storage
const TOKEN_KEY = 'brh.token'

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}

export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token)
  } catch {
    /* storage unavailable (private mode) - token lives only for this page */
  }
  memoryToken = token
}

export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* ignore */
  }
  memoryToken = null
}

let memoryToken: string | null = null
let unauthorizedHandler: (() => void) | null = null

export function onUnauthorized(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

// ---------------------------------------------------------------- core request
type Query = Record<string, string | number | boolean | null | undefined>

interface RequestOptions {
  body?: unknown
  form?: FormData
  query?: Query
  blob?: boolean
  skipAuthRedirect?: boolean
}

async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
  const url = new URL(`${API_ROOT}${path}`, window.location.origin)
  if (opts.query) {
    for (const [k, v] of Object.entries(opts.query)) {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
    }
  }
  const headers: Record<string, string> = { Accept: opts.blob ? '*/*' : 'application/json' }
  const token = getToken() ?? memoryToken
  if (token) headers.Authorization = `Bearer ${token}`
  let body: BodyInit | undefined
  if (opts.form) {
    body = opts.form
  } else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }

  let res: Response
  try {
    res = await fetch(url.toString(), { method, headers, body })
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the backend API. Is the server running on port 8000?')
  }

  if (res.status === 401 && !opts.skipAuthRedirect) {
    clearToken()
    unauthorizedHandler?.()
  }
  if (!res.ok) {
    let code = 'http_error'
    let message = `Request failed (HTTP ${res.status})`
    let details: Record<string, unknown> = {}
    try {
      const data = (await res.json()) as Partial<ApiErrorBody>
      if (data.error) {
        code = data.error.code ?? code
        message = data.error.message ?? message
        details = data.error.details ?? {}
      }
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(res.status, code, message, details)
  }
  if (opts.blob) return (await res.blob()) as T
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const get = <T>(path: string, query?: Query) => request<T>('GET', path, { query })
const post = <T>(path: string, body?: unknown, query?: Query) => request<T>('POST', path, { body: body ?? {}, query })
const put = <T>(path: string, body: unknown) => request<T>('PUT', path, { body })
const patch = <T>(path: string, body: unknown) => request<T>('PATCH', path, { body })

// ---------------------------------------------------------------- endpoints
export const api = {
  // auth
  login: (email: string, password: string) =>
    request<TokenResponse>('POST', '/auth/login', { body: { email, password }, skipAuthRedirect: true }),
  me: () => get<UserOut>('/auth/me'),

  // system
  health: () => get<Record<string, unknown>>('/health'),
  dashboard: () => get<DashboardSummary>('/dashboard/summary'),
  ollamaTest: () => get<OllamaTestResult>('/ollama/test'),
  ollamaModels: () => get<OllamaModels>('/ollama/models'),

  // projects
  listProjects: (params: { status?: string; q?: string; page?: number; page_size?: number }) =>
    get<ProjectList>('/projects', params),
  createProject: (data: ProjectCreate) => post<ProjectDetail>('/projects', data),
  getProject: (id: string) => get<ProjectDetail>(`/projects/${id}`),
  updateProject: (id: string, data: ProjectUpdate) => patch<ProjectDetail>(`/projects/${id}`, data),
  duplicateProject: (id: string, includeStory = true) =>
    post<ProjectDetail>(`/projects/${id}/duplicate`, {}, { include_story: includeStory }),
  projectStatus: (id: string) => get<ProjectStatusOut>(`/projects/${id}/status`),
  projectHistory: (id: string) => get<ProjectHistory>(`/projects/${id}/history`),
  projectTimings: (id: string) => get<ProjectTimings>(`/projects/${id}/timings`),

  // workflow
  generateStory: (id: string) => post<JobAccepted>(`/projects/${id}/generate-story`),
  regenerateStoryboard: (id: string, feedback?: string) =>
    post<JobAccepted>(`/projects/${id}/generate-storyboard`, { feedback: feedback?.trim() || null }),
  runQa: (id: string) => post<JobAccepted>(`/projects/${id}/qa`),
  editStory: (id: string, data: StoryUpdate) => patch<StoryOut>(`/projects/${id}/story`, data),
  editScene: (id: string, sceneId: string, data: SceneUpdate) =>
    patch<SceneOut>(`/projects/${id}/scenes/${sceneId}`, data),
  approve: (id: string, feedback: string) => post<JobAccepted>(`/projects/${id}/approve`, { feedback }),
  reject: (id: string, feedback: string) => post<JobAccepted>(`/projects/${id}/reject`, { feedback }),
  requestRevision: (id: string, feedback: string, target: 'story' | 'scenes') =>
    post<JobAccepted>(`/projects/${id}/request-revision`, { feedback, target }),
  generateMedia: (id: string, data: MediaRequest) => post<JobAccepted>(`/projects/${id}/generate-media`, data),
  render: (id: string, quality: RenderQuality | null) => post<JobAccepted>(`/projects/${id}/render`, { quality }),
  retry: (id: string) => post<JobAccepted>(`/projects/${id}/retry`),
  reopen: (id: string) => post<JobAccepted>(`/projects/${id}/reopen`),
  generateSocialCopy: (id: string) => post<JobAccepted>(`/projects/${id}/social-copy`),

  // uploads
  uploadSceneImage: (id: string, sceneId: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<SceneOut>('POST', `/projects/${id}/scenes/${sceneId}/image`, { form })
  },
  uploadMusic: (id: string, file: File) => {
    const form = new FormData()
    form.append('file', file)
    return request<MusicUploadResult>('POST', `/projects/${id}/music`, { form })
  },
  removeMusic: (id: string) => request<void>('DELETE', `/projects/${id}/music`),

  // settings
  getSettings: () => get<SettingsOut>('/settings'),
  updateSettings: (data: SettingsUpdate) => put<SettingsOut>('/settings', data),
  /** Returns an object URL for the synthesized WAV (caller should revoke it). */
  ttsPreview: async (text: string, engine?: TTSEngineName, speed?: number) => {
    const blob = await request<Blob>('POST', '/tts/preview', {
      body: { text, engine: engine ?? null, speed: speed ?? null },
      blob: true,
    })
    return URL.createObjectURL(blob)
  },
}
