import {
  CheckCircle2,
  Circle,
  Download,
  Film,
  Image,
  Loader2,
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
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api } from '../../services/api'
import type { ProjectCreate, ProjectDetail } from '../../types/api'
import { formatDate, humanize } from '../../utils/format'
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
