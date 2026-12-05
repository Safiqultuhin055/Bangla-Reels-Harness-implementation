import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Clock,
  Cpu,
  Database,
  FileText,
  Film,
  FolderOpen,
  HardDrive,
  Image,
  Mic,
  PlusCircle,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { Button, ButtonLink, Card, EmptyState, ErrorBanner, PageSkeleton } from '../components/ui'
import { useAsync } from '../hooks/useAsync'
import { api } from '../services/api'
import { timeAgo } from '../utils/format'

function Stat({ label, value, icon, tone }: { label: string; value: number; icon: ReactNode; tone: string }) {
  return (
    <div className="card flex min-w-0 flex-col gap-3 p-4 sm:p-5">
      <div className="flex items-center justify-between gap-2">
        <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${tone}`}>{icon}</div>
        <div className="text-2xl font-bold tabular-nums">{value}</div>
      </div>
      <div className="text-xs leading-tight font-medium text-slate-500 uppercase dark:text-slate-400">{label}</div>
    </div>
  )
}

function StatusRow({ icon, label, ok, detail }: { icon: ReactNode; label: string; ok: boolean; detail: ReactNode }) {
  return (
    <li className="flex items-start gap-3 py-2.5">
      <div className="mt-0.5 text-slate-400">{icon}</div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm font-medium">{label}</span>
          {ok ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" /> : <XCircle className="h-4 w-4 shrink-0 text-red-500" />}
        </div>
        <div className="truncate text-xs text-slate-500 dark:text-slate-400" title={typeof detail === 'string' ? detail : undefined}>
          {detail}
        </div>
      </div>
    </li>
  )
}

export default function DashboardPage() {
  const { data, error, loading, reload } = useAsync(() => api.dashboard(), [])

  if (loading && !data) return <PageSkeleton />

  const ai = data?.system.llm ?? {
    provider: 'ollama' as const,
    configured: !!data?.system.ollama.configured,
    model: data?.system.ollama.model ?? null,
    local: false,
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Dashboard</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">Overview of your Bangla Reels projects</p>
        </div>
        <div className="flex gap-2">
          <Button variant="secondary" icon={<RefreshCw className="h-4 w-4" />} onClick={() => void reload()} loading={loading}>
            Refresh
          </Button>
          <ButtonLink to="/projects/new" icon={<PlusCircle className="h-4 w-4" />}>
            New Reel
          </ButtonLink>
        </div>
      </div>

      <ErrorBanner error={error} />

      {data && (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
            <Stat label="Total projects" value={data.total_projects} icon={<FolderOpen className="h-5 w-5" />} tone="bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200" />
            <Stat label="Drafts" value={data.draft_projects} icon={<FileText className="h-5 w-5" />} tone="bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-300" />
            <Stat label="Pending approval" value={data.pending_approvals} icon={<ShieldCheck className="h-5 w-5" />} tone="bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300" />
            <Stat label="In progress" value={data.in_progress} icon={<Clock className="h-5 w-5" />} tone="bg-sky-100 text-sky-700 dark:bg-sky-950 dark:text-sky-300" />
            <Stat label="Completed reels" value={data.completed_reels} icon={<Film className="h-5 w-5" />} tone="bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300" />
            <Stat label="Failed jobs" value={data.failed_jobs} icon={<AlertTriangle className="h-5 w-5" />} tone="bg-red-100 text-red-700 dark:bg-red-950 dark:text-red-300" />
          </div>

          <div className="grid gap-6 lg:grid-cols-3 [&>*]:min-w-0">
            <Card title="Recent activity" className="lg:col-span-2">
              {data.recent_activity.length === 0 ? (
                <EmptyState icon={<Activity className="h-8 w-8" />} title="No activity yet">
                  Create your first project to get started.
                </EmptyState>
              ) : (
                <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.recent_activity.map((a) => (
                    <li key={a.id} className="flex items-start gap-3 py-3">
                      <Activity className="mt-0.5 h-4 w-4 shrink-0 text-brand-500" />
                      <div className="min-w-0 flex-1">
                        <p className="bn text-sm break-words">{a.message || a.action}</p>
                        <p className="mt-0.5 text-xs break-words text-slate-500 dark:text-slate-400">
                          <code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{a.action}</code>
                          {a.project_title && a.project_id && (
                            <>
                              {' · '}
                              <Link to={`/projects/${a.project_id}`} className="bn text-brand-600 hover:underline">
                                {a.project_title}
                              </Link>
                            </>
                          )}
                          {a.actor_email && <> · {a.actor_email}</>} · {timeAgo(a.created_at)}
                        </p>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </Card>

            <Card title="System status">
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                <StatusRow icon={<Database className="h-4 w-4" />} label="Database" ok={data.system.database.ok} detail={data.system.database.detail} />
                <StatusRow
                  icon={<Cpu className="h-4 w-4" />}
                  label="FFmpeg"
                  ok={data.system.ffmpeg.ok}
                  detail={data.system.ffmpeg.version ? `version ${data.system.ffmpeg.version}` : 'not found'}
                />
                <StatusRow
                  icon={<Bot className="h-4 w-4" />}
                  label={`Story AI (${ai.provider === 'gemini' ? 'Gemini' : ai.local ? 'local Ollama' : 'Ollama Cloud'})`}
                  ok={ai.configured && !!ai.model}
                  detail={ai.configured ? (ai.model ? `model: ${ai.model}` : 'no model selected') : 'API key not configured'}
                />
                <StatusRow
                  icon={<Mic className="h-4 w-4" />}
                  label={`TTS (${data.system.tts.engine})`}
                  ok={data.system.tts.available}
                  detail={data.system.tts.detail}
                />
                <StatusRow
                  icon={<Image className="h-4 w-4" />}
                  label="Image provider"
                  ok
                  detail={data.system.image_provider === 'placeholder' ? 'placeholder cards (not AI images)' : data.system.image_provider}
                />
                <StatusRow
                  icon={<HardDrive className="h-4 w-4" />}
                  label="Storage"
                  ok={data.system.storage.free_gb > 2}
                  detail={`${data.system.storage.free_gb} GB free of ${data.system.storage.total_gb} GB`}
                />
              </ul>
            </Card>
          </div>
        </>
      )}
    </div>
  )
}
