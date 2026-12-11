import { ArrowLeft } from 'lucide-react'
import { useCallback } from 'react'
import { Link, NavLink, Navigate, useParams } from 'react-router-dom'
import { StatusBadge } from '../../components/StatusBadge'
import { ErrorBanner, PageSkeleton, ProgressBar } from '../../components/ui'
import { useAsync } from '../../hooks/useAsync'
import { isRunning, useProjectPolling } from '../../hooks/usePolling'
import { api } from '../../services/api'
import type { ProjectDetail, ProjectStatusOut } from '../../types/api'
import ApprovalTab from './ApprovalTab'
import HistoryTab from './HistoryTab'
import MediaTab from './MediaTab'
import OverviewTab from './OverviewTab'
import StoryTab from './StoryTab'
import StoryboardTab from './StoryboardTab'
import VideoTab from './VideoTab'

export interface TabProps {
  project: ProjectDetail
  reload: () => Promise<void>
}

const TABS = [
  { key: '', label: 'Overview' },
  { key: 'story', label: 'Story' },
  { key: 'storyboard', label: 'Storyboard' },
  { key: 'approval', label: 'Approval Center' },
  { key: 'media', label: 'Media Production' },
  { key: 'video', label: 'Video Preview' },
  { key: 'history', label: 'History' },
] as const

type TabKey = (typeof TABS)[number]['key']

function mergeStatus(prev: ProjectDetail | null, s: ProjectStatusOut): ProjectDetail | null {
  if (!prev) return prev
  const renders = s.latest_render ? [s.latest_render, ...prev.renders.filter((r) => r.id !== s.latest_render!.id)] : prev.renders
  return {
    ...prev,
    status: s.status,
    status_message: s.status_message,
    progress: s.progress,
    workflow_status: s.workflow_status,
    workflow_node: s.workflow_node,
    media: s.media ?? prev.media,
    available_actions: s.available_actions,
    renders,
    updated_at: s.updated_at,
  }
}

export default function ProjectPage() {
  const params = useParams()
  const projectId = params.projectId!
  const tab = (params['*'] ?? '').split('/')[0] as TabKey
  const { data: project, error, loading, reload, setData } = useAsync(() => api.getProject(projectId), [projectId])

  const onTick = useCallback((s: ProjectStatusOut) => setData((prev) => mergeStatus(prev, s)), [setData])
  useProjectPolling(projectId, project?.status, onTick, () => void reload(), 2500, project?.story?.social_copy?.pending ?? false)

  if (!TABS.some((t) => t.key === tab)) return <Navigate to={`/projects/${projectId}`} replace />
  if (loading && !project) return <PageSkeleton />
  if (!project) {
    return (
      <div className="space-y-4">
        <Link to="/projects" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-brand-600">
          <ArrowLeft className="h-4 w-4" /> Projects
        </Link>
        <ErrorBanner error={error ?? 'Project not found'} />
      </div>
    )
  }

  const props: TabProps = { project, reload }
  const running = isRunning(project.status)

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <Link to="/projects" className="inline-flex items-center gap-1 text-sm text-slate-500 hover:text-brand-600">
          <ArrowLeft className="h-4 w-4" /> Projects
        </Link>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="bn text-2xl font-bold break-words">{project.title}</h1>
            {project.story && project.story.title !== project.title && (
              <p className="bn text-sm text-slate-500 dark:text-slate-400">গল্প: {project.story.title}</p>
            )}
          </div>
          <StatusBadge status={project.status} />
        </div>
        <div className="card p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="bn min-w-0 break-words text-slate-700 dark:text-slate-200">{project.status_message || '—'}</span>
            {running && <span className="text-xs tabular-nums text-slate-500">{project.progress}%</span>}
          </div>
          {running && (
            <div className="mt-3">
              <ProgressBar value={project.progress} />
            </div>
          )}
        </div>
        {error && <ErrorBanner error={error} />}
      </div>

      <nav className="-mx-4 overflow-x-auto px-4 sm:mx-0 sm:px-0" aria-label="Project sections">
        <div className="flex min-w-max gap-1 border-b border-slate-200 dark:border-slate-800">
          {TABS.map((t) => (
            <NavLink
              key={t.key}
              to={t.key ? `/projects/${projectId}/${t.key}` : `/projects/${projectId}`}
              end
              className={({ isActive }) =>
                `-mb-px border-b-2 px-3 py-2 text-sm font-medium whitespace-nowrap transition ${
                  isActive
                    ? 'border-brand-600 text-brand-700 dark:text-brand-200'
                    : 'border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-white'
                }`
              }
            >
              {t.label}
              {t.key === 'approval' && project.status === 'awaiting_approval' && (
                <span className="ml-1.5 inline-block h-2 w-2 rounded-full bg-amber-500 align-middle" />
              )}
            </NavLink>
          ))}
        </div>
      </nav>

      {tab === '' && <OverviewTab {...props} />}
      {tab === 'story' && <StoryTab {...props} />}
      {tab === 'storyboard' && <StoryboardTab {...props} />}
      {tab === 'approval' && <ApprovalTab {...props} />}
      {tab === 'media' && <MediaTab {...props} />}
      {tab === 'video' && <VideoTab {...props} />}
      {tab === 'history' && <HistoryTab {...props} />}
    </div>
  )
}
