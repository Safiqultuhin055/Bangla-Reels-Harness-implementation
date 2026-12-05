import { BookOpen, Pencil, Save, Sparkles, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Banner, Button, Card, EmptyState, ErrorBanner, Field, PassFail } from '../../components/ui'
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api } from '../../services/api'
import type { StoryOut, StoryUpdate } from '../../types/api'
import { formatDate } from '../../utils/format'
import type { TabProps } from './ProjectPage'

type EditableKey = keyof Required<StoryUpdate>

const FIELDS: { key: EditableKey; label: string; rows: number; bangla: boolean }[] = [
  { key: 'title', label: 'Title', rows: 1, bangla: true },
  { key: 'hook', label: 'Hook (first 5 seconds)', rows: 2, bangla: true },
  { key: 'summary', label: 'Summary', rows: 3, bangla: true },
  { key: 'full_story', label: 'Complete story', rows: 10, bangla: true },
  { key: 'emotional_climax', label: 'Emotional climax', rows: 2, bangla: true },
  { key: 'ending', label: 'Ending', rows: 2, bangla: true },
  { key: 'moral_message', label: 'Moral / message', rows: 2, bangla: true },
  { key: 'visual_style', label: 'Visual style (English art direction)', rows: 2, bangla: false },
]

function pick(story: StoryOut): Required<StoryUpdate> {
  return {
    title: story.title,
    hook: story.hook,
    summary: story.summary,
    full_story: story.full_story,
    emotional_climax: story.emotional_climax,
    ending: story.ending,
    moral_message: story.moral_message,
    visual_style: story.visual_style,
  }
}

export default function StoryTab({ project, reload }: TabProps) {
  const { hasRole } = useAuth()
  const story = project.story
  const canEdit = hasRole('editor') && project.available_actions.includes('edit_story')
  const [editing, setEditing] = useState(false)
  const [form, setForm] = useState<Required<StoryUpdate> | null>(story ? pick(story) : null)
  const action = useAction()

  useEffect(() => {
    if (story && !editing) setForm(pick(story))
  }, [story, editing])

  if (!story) {
    return (
      <EmptyState icon={<BookOpen className="h-10 w-10" />} title={isRunning(project.status) ? 'The story is being written…' : 'No story yet'}>
        {project.available_actions.includes('generate_story') && hasRole('editor') ? (
          <Button
            className="mt-2"
            icon={<Sparkles className="h-4 w-4" />}
            loading={action.busy === 'gen'}
            onClick={async () => {
              const r = await action.run('gen', () => api.generateStory(project.id))
              if (r) await reload()
            }}
          >
            Generate story
          </Button>
        ) : (
          'The Story Generator agent writes an original Bangla story from the project brief.'
        )}
        {action.error && <p className="mt-2 text-red-600">{action.error}</p>}
      </EmptyState>
    )
  }

  const save = async () => {
    if (!form) return
    const changes: StoryUpdate = {}
    for (const f of FIELDS) {
      if (form[f.key] !== story[f.key]) changes[f.key] = form[f.key]
    }
    if (Object.keys(changes).length === 0) {
      setEditing(false)
      return
    }
    const res = await action.run('save', () => api.editStory(project.id, changes))
    if (res) {
      setEditing(false)
      await reload()
    }
  }

  return (
    <div className="space-y-6">
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />
      {story.qa_stale && <Banner kind="warning">The story or scenes were edited after the last QA run. Run QA again from the Approval Center before approving.</Banner>}
      {story.revision_feedback && (
        <Banner kind="info">
          <span className="font-medium">Revision notes for this version:</span> <span className="bn whitespace-pre-line">{story.revision_feedback}</span>
        </Banner>
      )}

      <Card
        title={
          <span className="flex flex-wrap items-center gap-2">
            Story v{story.version}
            <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              {story.source === 'manual' ? 'edited by human' : 'AI generated'}
            </span>
            <PassFail passed={story.qa_passed} label={story.qa_passed === null ? 'QA pending' : story.qa_passed ? 'QA passed' : 'QA failed'} />
          </span>
        }
        actions={
          canEdit &&
          (editing ? (
            <>
              <Button variant="secondary" size="sm" icon={<X className="h-3.5 w-3.5" />} onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" icon={<Save className="h-3.5 w-3.5" />} loading={action.busy === 'save'} onClick={() => void save()}>
                Save
              </Button>
            </>
          ) : (
            <Button variant="secondary" size="sm" icon={<Pencil className="h-3.5 w-3.5" />} onClick={() => setEditing(true)}>
              Edit
            </Button>
          ))
        }
      >
        {editing && form ? (
          <div className="space-y-4">
            {FIELDS.map((f) => (
              <Field key={f.key} label={f.label}>
                {f.rows === 1 ? (
                  <input className={`input ${f.bangla ? 'bn' : ''}`} value={form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                ) : (
                  <textarea
                    className={`input ${f.bangla ? 'bn' : ''}`}
                    rows={f.rows}
                    value={form[f.key]}
                    onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
                  />
                )}
              </Field>
            ))}
          </div>
        ) : (
          <article className="space-y-6">
            <div>
              <p className="text-xs font-semibold tracking-wide text-slate-500 uppercase">
                <span className="bn">{story.category}</span> · <span className="bn">{story.target_audience}</span>
              </p>
              <h2 className="bn mt-1 text-2xl font-bold">{story.title}</h2>
            </div>
            <blockquote className="bn rounded-xl border-l-4 border-brand-500 bg-brand-50 px-4 py-3 text-lg font-medium dark:bg-brand-600/10">
              {story.hook}
            </blockquote>
            <section>
              <h3 className="label">Summary</h3>
              <p className="bn text-slate-700 dark:text-slate-200">{story.summary}</p>
            </section>
            <section>
              <h3 className="label">Complete story</h3>
              <p className="bn text-[1.05rem] whitespace-pre-line text-slate-800 dark:text-slate-100">{story.full_story}</p>
            </section>
            <div className="grid gap-4 md:grid-cols-3">
              <section className="rounded-xl bg-slate-50 p-4 dark:bg-slate-800/50">
                <h3 className="label">Emotional climax</h3>
                <p className="bn">{story.emotional_climax}</p>
              </section>
              <section className="rounded-xl bg-slate-50 p-4 dark:bg-slate-800/50">
                <h3 className="label">Ending</h3>
                <p className="bn">{story.ending}</p>
              </section>
              <section className="rounded-xl bg-slate-50 p-4 dark:bg-slate-800/50">
                <h3 className="label">Moral</h3>
                <p className="bn">{story.moral_message}</p>
              </section>
            </div>
            <section>
              <h3 className="label">Visual style</h3>
              <p className="text-sm text-slate-600 dark:text-slate-300">{story.visual_style || '—'}</p>
            </section>
            <p className="text-xs text-slate-400">Created {formatDate(story.created_at)}</p>
          </article>
        )}
      </Card>
      {!canEdit && project.status !== 'awaiting_approval' && (
        <p className="text-xs text-slate-500">Story text can be edited only while the project is awaiting approval.</p>
      )}
    </div>
  )
}
