import {
  CheckCircle2,
  Circle,
  Download,
  Film,
  Image,
  Loader2,
  Megaphone,
  Music,
  Pencil,
  PencilLine,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Wand2,
  XCircle,
} from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Banner, Button, Card, ErrorBanner, KeyValue, Modal, PassFail } from '../../components/ui'
import { useAction, useAsync } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api } from '../../services/api'
import type { ProjectCreate, ProjectDetail, ProjectStatus, SceneTiming } from '../../types/api'
import { formatDate, formatSeconds, humanize } from '../../utils/format'
import { ProjectForm } from '../NewProjectPage'
import type { TabProps } from './ProjectPage'

const STEPS = ['Story', 'Storyboard', 'Story QA', 'Human approval', 'Media', 'Render', 'Video QA'] as const

type StepState = 'done' | 'current' | 'failed' | 'todo'

function stepStates(p: ProjectDetail): StepState[] {
  const hasStory = !!p.story
  const hasScenes = (p.story?.scenes.length ?? 0) > 0
  const media = p.media
  const mediaDone = !!media && media.scenes_total > 0 && media.images_ready === media.scenes_total && media.voices_ready === media.scenes_total
  const lastRender = p.renders[0]
  const fill = (done: number, current: number | null, failed = false): StepState[] =>
    STEPS.map((_, i) => (i < done ? 'done' : i === current ? (failed ? 'failed' : 'current') : 'todo'))

  switch (p.status) {
    case 'draft':
      return fill(0, null)
    case 'generating_story':
    case 'revising':
      return fill(hasScenes ? 2 : hasStory ? 1 : 0, hasScenes ? 2 : hasStory ? 1 : 0)
    case 'awaiting_approval':
      return fill(3, 3)
    case 'rejected':
      return fill(3, 3, true)
    case 'approved':
    case 'generating_media':
      return fill(4, 4)
    case 'media_ready':
      return fill(5, null)
    case 'rendering':
      return fill(5, lastRender?.status === 'validating' ? 6 : 5)
    case 'completed':
      return fill(7, null)
    case 'failed': {
      if (!hasStory) return fill(0, 0, true)
      if (!hasScenes) return fill(1, 1, true)
      if (!p.approved) return fill(3, 3, true)
      if (!mediaDone) return fill(4, 4, true)
      if (lastRender?.validation_report) return fill(6, 6, true)
      return fill(5, 5, true)
    }
    default:
      return fill(0, null)
  }
}

function Stepper({ project }: { project: ProjectDetail }) {
  const states = stepStates(project)
  return (
    <ol className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-7">
      {STEPS.map((label, i) => {
        const s = states[i]
        const icon =
          s === 'done' ? (
            <CheckCircle2 className="h-5 w-5 text-emerald-500" />
          ) : s === 'failed' ? (
            <XCircle className="h-5 w-5 text-red-500" />
          ) : s === 'current' ? (
            isRunning(project.status) ? <Loader2 className="h-5 w-5 animate-spin text-brand-500" /> : <Circle className="h-5 w-5 fill-amber-400 text-amber-500" />
          ) : (
            <Circle className="h-5 w-5 text-slate-300 dark:text-slate-700" />
          )
        return (
          <li
            key={label}
            className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium ${
              s === 'current'
                ? 'border-brand-200 bg-brand-50 dark:border-brand-600/40 dark:bg-brand-600/10'
                : s === 'failed'
                  ? 'border-red-200 bg-red-50 dark:border-red-900 dark:bg-red-950/30'
                  : 'border-slate-200 dark:border-slate-800'
            }`}
          >
            {icon}
            <span>
              <span className="text-slate-400">{i + 1}.</span> {label}
            </span>
          </li>
        )
      })}
    </ol>
  )
}

const STAGE_LABELS: Record<string, string> = {
  scene_director_s: 'Scene director',
  narration_fitter_s: 'Narration fitter',
  images_s: 'Images',
  voices_s: 'Voices',
  narration_s: 'Narration mix',
  clips_s: 'Scene clips',
  compose_s: 'Final compose',
  image_s: 'Image',
  voice_s: 'Voice',
  clip_s: 'Clip',
}

const stageLabel = (key: string) => STAGE_LABELS[key] ?? humanize(key.replace(/_s$/, ''))

/** Seconds spent in the latest run of each pipeline step (GET /projects/{id}/timings). */
function TimeBreakdown({ projectId, status }: { projectId: string; status: ProjectStatus }) {
  const { data } = useAsync(() => api.projectTimings(projectId), [projectId, status])
  if (!data || data.steps.length === 0) return null
  const max = Math.max(...data.steps.map((s) => s.duration_s), 0.1)

  return (
    <Card
      title="Time breakdown"
      actions={
        <span className="text-xs text-slate-500">
          Total <span className="font-semibold tabular-nums text-slate-800 dark:text-slate-100">{formatSeconds(data.total_s)}</span>
        </span>
      }
    >
      <ul className="space-y-3">
        {data.steps.map((s) => {
          const sub = s.details.timings ?? {}
          const stages = Object.entries(sub).filter((e): e is [string, number] => typeof e[1] === 'number')
          const scenes = sub.scenes ?? []
          const columns = [...new Set(scenes.flatMap((sc) => Object.keys(sc).filter((k) => k !== 'scene')))] as (keyof SceneTiming)[]
          return (
            <li key={s.step} className="text-sm" title={`Last run ${formatDate(s.at)}`}>
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-medium">
                  {s.label}
                  {s.details.quality && <span className="text-xs font-normal text-slate-500"> · {s.details.quality}</span>}
                </span>
                <span className="text-xs tabular-nums text-slate-600 dark:text-slate-300">{formatSeconds(s.duration_s)}</span>
              </div>
              <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                <div className="h-full rounded-full bg-brand-500" style={{ width: `${Math.max((100 * s.duration_s) / max, 0.5)}%` }} />
              </div>
              {stages.length > 0 && (
                <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {stages.map(([k, v]) => `${stageLabel(k)} ${formatSeconds(v)}`).join(' · ')}
                </p>
              )}
              {scenes.length > 0 && (
                <details className="mt-1 text-xs">
                  <summary className="cursor-pointer text-slate-500 hover:text-brand-600 dark:text-slate-400">Per scene</summary>
                  <table className="mt-2 w-full max-w-sm text-left tabular-nums">
                    <thead className="text-slate-500">
                      <tr>
                        <th className="py-1 pr-4 font-medium">Scene</th>
                        {columns.map((c) => (
                          <th key={c} className="py-1 pr-4 font-medium">{stageLabel(c)}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {scenes.map((sc) => (
                        <tr key={sc.scene}>
                          <td className="py-0.5 pr-4">{sc.scene}</td>
                          {columns.map((c) => {
                            const v = sc[c]
                            return (
                              <td key={c} className="py-0.5 pr-4">
                                {v === null ? <span className="text-slate-400">reused</span> : formatSeconds(v, 2)}
                              </td>
                            )
                          })}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </details>
              )}
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

export default function OverviewTab({ project, reload }: TabProps) {
  const navigate = useNavigate()
  const { hasRole } = useAuth()
  const canEdit = hasRole('editor')
  const action = useAction()
  const [editing, setEditing] = useState(false)
  const [brief, setBrief] = useState<ProjectCreate>(() => ({
    title: project.title,
    topic: project.topic,
    category: project.category,
    target_audience: project.target_audience,
    emotional_tone: project.emotional_tone,
    moral_message: project.moral_message,
    language: 'bn',
    duration_seconds: project.duration_seconds,
  }))
  const acts = new Set(project.available_actions)
  const go = (tab: string) => navigate(`/projects/${project.id}/${tab}`)

  const runJob = async (name: string, fn: () => Promise<unknown>) => {
    const res = await action.run(name, fn)
    if (res !== undefined) await reload()
  }

  const reopen = async () => {
    if (!window.confirm(
        'Reopen this approved story for editing? A new version is created (the approved one is kept) ' +
        'and it must be approved again before a new video is made. Unchanged images and voices are reused.',
      ))
      return
    const res = await action.run('reopen', () => api.reopen(project.id))
    if (res !== undefined) {
      await reload()
      go('storyboard')
    }
  }

  const saveBrief = async () => {
    const { language: _lang, ...rest } = brief
    void _lang
    const res = await action.run('brief', () => api.updateProject(project.id, rest))
    if (res) {
      setEditing(false)
      await reload()
    }
  }

  const story = project.story
  const latest = project.renders[0]

  return (
    <div className="space-y-6">
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />

      <Card title="Production pipeline">
        <Stepper project={project} />
      </Card>

      <Card title="Next steps">
        {project.available_actions.length === 0 ? (
          <p className="text-sm text-slate-500">
            {isRunning(project.status) ? 'A background job is running. This page updates automatically.' : 'No actions available right now.'}
          </p>
        ) : !canEdit ? (
          <p className="text-sm text-slate-500">You have read-only access.</p>
        ) : (
          <div className="flex flex-wrap gap-2">
            {acts.has('generate_story') && (
              <Button icon={<Sparkles className="h-4 w-4" />} loading={action.busy === 'story'} onClick={() => void runJob('story', () => api.generateStory(project.id))}>
                Generate story
              </Button>
            )}
            {acts.has('retry') && (
              <Button variant="danger" icon={<RefreshCw className="h-4 w-4" />} loading={action.busy === 'retry'} onClick={() => void runJob('retry', () => api.retry(project.id))}>
                Retry
              </Button>
            )}
            {acts.has('reopen') && (
              <Button variant="secondary" icon={<PencilLine className="h-4 w-4" />} loading={action.busy === 'reopen'} onClick={() => void reopen()}>
                Edit &amp; re-approve
              </Button>
            )}
            {acts.has('approve') && (
              <Button variant="success" icon={<ShieldCheck className="h-4 w-4" />} onClick={() => go('approval')}>
                Review &amp; approve
              </Button>
            )}
            {acts.has('edit_story') && (
              <Button variant="secondary" icon={<Pencil className="h-4 w-4" />} onClick={() => go('story')}>
                Edit story
              </Button>
            )}
            {(acts.has('edit_scenes') || acts.has('regenerate_storyboard')) && (
              <Button variant="secondary" icon={<Image className="h-4 w-4" />} onClick={() => go('storyboard')}>
                Storyboard
              </Button>
            )}
            {acts.has('run_qa') && (
              <Button variant="secondary" icon={<Wand2 className="h-4 w-4" />} loading={action.busy === 'qa'} onClick={() => void runJob('qa', () => api.runQa(project.id))}>
                Run QA again
              </Button>
            )}
            {(acts.has('generate_media') || acts.has('render') || acts.has('upload_music')) && (
              <Button variant="secondary" icon={<Music className="h-4 w-4" />} onClick={() => go('media')}>
                Media production
              </Button>
            )}
            {acts.has('download') && (
              <Button variant="secondary" icon={<Download className="h-4 w-4" />} onClick={() => go('video')}>
                Watch &amp; download
              </Button>
            )}
            {acts.has('social_copy') && (
              <Button variant="secondary" icon={<Megaphone className="h-4 w-4" />} onClick={() => go('video')}>
                Facebook post
              </Button>
            )}
            {acts.has('edit_project') && (
              <Button variant="ghost" icon={<Pencil className="h-4 w-4" />} onClick={() => setEditing(true)}>
                Edit brief
              </Button>
            )}
          </div>
        )}
        {project.status === 'failed' && (
          <div className="mt-4">
            <Banner kind="error">
              <span className="bn">{project.status_message}</span>
            </Banner>
          </div>
        )}
      </Card>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title="Project brief">
          <KeyValue
            items={[
              ['Topic', <span className="bn">{project.topic}</span>],
              ['Category', <span className="bn">{project.category}</span>],
              ['Target audience', <span className="bn">{project.target_audience || '—'}</span>],
              ['Emotional tone', project.emotional_tone],
              ['Moral / message', <span className="bn">{project.moral_message || '—'}</span>],
              ['Language / duration', `Bangla · ${project.duration_seconds}s · 9:16`],
              ['Created', formatDate(project.created_at)],
              ['Owner', project.owner_email ?? '—'],
            ]}
          />
        </Card>

        <Card title="Status summary">
          <KeyValue
            items={[
              ['Story', story ? <span className="bn">v{story.version} · {story.title}</span> : 'Not generated'],
              ['Story QA', story ? <PassFail passed={story.qa_passed} /> : '—'],
              ['Approved', project.approved ? <PassFail passed label="Approved" /> : 'Not yet'],
              ['Media', project.media ? `${project.media.images_ready}/${project.media.scenes_total} images · ${project.media.voices_ready}/${project.media.scenes_total} voices` : '—'],
              ['Latest render', latest ? `${latest.quality} · ${humanize(latest.status)}${latest.progress < 100 && latest.status === 'rendering' ? ` (${latest.progress}%)` : ''}` : 'None'],
              ['Workflow', project.workflow_status ? `${humanize(project.workflow_status)}${project.workflow_node ? ` · ${project.workflow_node}` : ''}` : '—'],
            ]}
          />
          {latest?.status === 'completed' && (
            <div className="mt-4">
              <Button variant="secondary" size="sm" icon={<Film className="h-4 w-4" />} onClick={() => go('video')}>
                Open video preview
              </Button>
            </div>
          )}
        </Card>
      </div>

      <TimeBreakdown projectId={project.id} status={project.status} />

      <Modal
        open={editing}
        title="Edit project brief"
        wide
        onClose={() => setEditing(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditing(false)}>
              Cancel
            </Button>
            <Button loading={action.busy === 'brief'} onClick={() => void saveBrief()}>
              Save
            </Button>
          </>
        }
      >
        <ProjectForm value={brief} onChange={setBrief} />
      </Modal>
    </div>
  )
}
