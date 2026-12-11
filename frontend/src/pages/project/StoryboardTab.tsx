import { Camera, Clapperboard, Clock, ImageIcon, Lightbulb, Pencil, RefreshCw, Upload, Users } from 'lucide-react'
import { useRef, useState } from 'react'
import { Banner, Button, EmptyState, ErrorBanner, Field, Modal } from '../../components/ui'
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api, mediaUrl } from '../../services/api'
import type { SceneOut, SceneUpdate } from '../../types/api'
import { formatSeconds } from '../../utils/format'
import { type WordBudgetState, wordBudgetState, wordCount } from '../../utils/words'
import type { TabProps } from './ProjectPage'

type SceneKey = keyof Required<SceneUpdate>

const SCENE_FIELDS: { key: SceneKey; label: string; rows: number; bangla?: boolean; max: number }[] = [
  { key: 'narration', label: 'Bangla narration (voice-over)', rows: 3, bangla: true, max: 2000 },
  { key: 'subtitle_text', label: 'On-screen Bangla text (short)', rows: 1, bangla: true, max: 80 },
  { key: 'description', label: 'Scene description', rows: 2, max: 2000 },
  { key: 'visual_prompt', label: 'Visual generation prompt (English)', rows: 4, max: 3000 },
  { key: 'character_description', label: 'Characters', rows: 2, max: 2000 },
  { key: 'camera_direction', label: 'Camera direction', rows: 1, max: 300 },
  { key: 'lighting', label: 'Lighting', rows: 1, max: 300 },
  { key: 'mood', label: 'Mood', rows: 1, max: 200 },
  { key: 'transition', label: 'Transition to next scene', rows: 1, max: 200 },
]

const BUDGET: Record<WordBudgetState, { cls: string; note: string }> = {
  ok: { cls: 'text-slate-500 dark:text-slate-400', note: '' },
  long: { cls: 'font-medium text-amber-700 dark:text-amber-300', note: 'a little long: voice may be sped up' },
  too_long: { cls: 'font-semibold text-red-700 dark:text-red-300', note: 'too long: Story QA will fail and the video will overrun' },
}

/** "N / max words" against the scene's server-computed budget (same numbers Story QA uses). */
function WordBudget({ count, scene }: { count: number; scene: SceneOut }) {
  const { cls, note } = BUDGET[wordBudgetState(count, scene)]
  return (
    <span
      className={`tabular-nums ${cls}`}
      title={`Recommended ${scene.word_budget_min}–${scene.word_budget_max} words for ${formatSeconds(scene.duration, 0)}; Story QA fails above ${scene.word_hard_limit}`}
    >
      {count} / {scene.word_budget_max} words{note && ` · ${note}`}
    </span>
  )
}

function SceneCard({
  scene,
  canEdit,
  canUpload,
  uploading,
  onEdit,
  onUpload,
}: {
  scene: SceneOut
  canEdit: boolean
  canUpload: boolean
  uploading: boolean
  onEdit: () => void
  onUpload: (file: File) => void
}) {
  const fileRef = useRef<HTMLInputElement>(null)
  const img = mediaUrl(scene.image_url)
  const voice = mediaUrl(scene.voice_url)
  return (
    <article className="card flex flex-col overflow-hidden sm:flex-row">
      <div className="relative aspect-[9/16] w-full shrink-0 bg-gradient-to-b from-slate-200 to-slate-300 sm:w-40 dark:from-slate-800 dark:to-slate-900">
        {img ? (
          <img src={img} alt={`Scene ${scene.scene_number}`} className="h-full w-full object-cover" loading="lazy" />
        ) : (
          <div className="flex h-full flex-col items-center justify-center gap-1 text-slate-400">
            <ImageIcon className="h-8 w-8" />
            <span className="text-xs">No image yet</span>
          </div>
        )}
        <span className="absolute top-2 left-2 rounded-md bg-black/60 px-2 py-0.5 text-xs font-bold text-white">#{scene.scene_number}</span>
        {scene.image_provider && (
          <span
            className={`absolute right-2 bottom-2 rounded-md px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
              scene.image_provider === 'placeholder' ? 'bg-amber-400 text-amber-950' : 'bg-black/60 text-white'
            }`}
          >
            {scene.image_provider}
          </span>
        )}
      </div>
      <div className="min-w-0 flex-1 space-y-3 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
            <Clock className="h-3.5 w-3.5" />
            {formatSeconds(scene.start_time, 0)} → {formatSeconds(scene.start_time + scene.duration, 0)} ({formatSeconds(scene.duration, 0)})
            {scene.mood && <span className="rounded-full bg-slate-100 px-2 py-0.5 dark:bg-slate-800">{scene.mood}</span>}
          </div>
          <div className="flex gap-1">
            {canUpload && (
              <>
                <input
                  ref={fileRef}
                  type="file"
                  accept="image/png,image/jpeg,image/webp"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) onUpload(f)
                    e.target.value = ''
                  }}
                />
                <Button variant="ghost" size="sm" loading={uploading} icon={<Upload className="h-3.5 w-3.5" />} onClick={() => fileRef.current?.click()}>
                  Image
                </Button>
              </>
            )}
            {canEdit && (
              <Button variant="ghost" size="sm" icon={<Pencil className="h-3.5 w-3.5" />} onClick={onEdit}>
                Edit
              </Button>
            )}
          </div>
        </div>
        <div>
          <p className="bn text-[1.02rem] text-slate-900 dark:text-slate-50">{scene.narration}</p>
          <p className="mt-1 text-xs">
            <WordBudget count={scene.word_count} scene={scene} />
          </p>
        </div>
        {scene.subtitle_text && (
          <p className="bn inline-block rounded-lg bg-amber-50 px-2 py-1 text-sm font-semibold text-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
            “{scene.subtitle_text}”
          </p>
        )}
        <p className="text-sm text-slate-600 dark:text-slate-300">{scene.description}</p>
        <details className="group text-xs text-slate-500 dark:text-slate-400">
          <summary className="cursor-pointer font-medium text-slate-600 select-none hover:text-brand-600 dark:text-slate-300">Visual direction</summary>
          <div className="mt-2 space-y-2">
            <p>
              <span className="font-semibold">Prompt:</span> {scene.visual_prompt}
            </p>
            <p className="flex gap-1">
              <Users className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {scene.character_description}
            </p>
            <p className="flex gap-1">
              <Camera className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {scene.camera_direction}
            </p>
            <p className="flex gap-1">
              <Lightbulb className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {scene.lighting}
            </p>
            <p>
              <span className="font-semibold">Transition:</span> {scene.transition}
            </p>
          </div>
        </details>
        {voice && (
          <div className="flex items-center gap-2">
            <audio controls preload="none" src={voice} className="h-8 w-full max-w-sm" />
            {scene.voice_duration !== null && <span className="text-xs text-slate-500 tabular-nums">{formatSeconds(scene.voice_duration)}</span>}
          </div>
        )}
      </div>
    </article>
  )
}

export default function StoryboardTab({ project, reload }: TabProps) {
  const { hasRole } = useAuth()
  const editor = hasRole('editor')
  const acts = new Set(project.available_actions)
  const scenes = project.story?.scenes ?? []
  const action = useAction()
  const [editing, setEditing] = useState<SceneOut | null>(null)
  const [form, setForm] = useState<Required<SceneUpdate> | null>(null)
  const [regenOpen, setRegenOpen] = useState(false)
  const [feedback, setFeedback] = useState('')
  const [notice, setNotice] = useState<string | null>(null)

  if (scenes.length === 0) {
    return (
      <EmptyState icon={<Clapperboard className="h-10 w-10" />} title={isRunning(project.status) ? 'Scenes are being directed…' : 'No storyboard yet'}>
        The Scene Director agent turns the story into exactly 7 timed scenes with visual prompts and Bangla narration.
      </EmptyState>
    )
  }

  const openEdit = (s: SceneOut) => {
    setEditing(s)
    setForm({
      narration: s.narration,
      subtitle_text: s.subtitle_text,
      description: s.description,
      visual_prompt: s.visual_prompt,
      character_description: s.character_description,
      camera_direction: s.camera_direction,
      lighting: s.lighting,
      mood: s.mood,
      transition: s.transition,
    })
  }

  const saveScene = async () => {
    if (!editing || !form) return
    const changes: SceneUpdate = {}
    for (const f of SCENE_FIELDS) if (form[f.key] !== editing[f.key]) changes[f.key] = form[f.key]
    if (Object.keys(changes).length === 0) {
      setEditing(null)
      return
    }
    const res = await action.run('scene', () => api.editScene(project.id, editing.id, changes))
    if (res) {
      setEditing(null)
      setNotice(`Scene ${res.scene_number} saved. Re-run QA before approving.`)
      await reload()
    }
  }

  const upload = async (scene: SceneOut, file: File) => {
    const res = await action.run(`up-${scene.id}`, () => api.uploadSceneImage(project.id, scene.id, file))
    if (res) {
      setNotice(`Custom image uploaded for scene ${scene.scene_number}. It will be used instead of a generated image.`)
      await reload()
    }
  }

  const regenerate = async () => {
    const res = await action.run('regen', () => api.regenerateStoryboard(project.id, feedback))
    if (res) {
      setRegenOpen(false)
      setFeedback('')
      await reload()
    }
  }

  const total = scenes.reduce((sum, s) => sum + s.duration, 0)

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-slate-500 dark:text-slate-400">
          {scenes.length} scenes · {total.toFixed(0)}s total · 1080×1920 (9:16)
        </p>
        {editor && acts.has('regenerate_storyboard') && (
          <Button variant="secondary" icon={<RefreshCw className="h-4 w-4" />} onClick={() => setRegenOpen(true)}>
            Regenerate storyboard
          </Button>
        )}
      </div>
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />
      {notice && (
        <Banner kind="success" onClose={() => setNotice(null)}>
          {notice}
        </Banner>
      )}
      {(project.media?.placeholder_images ?? 0) > 0 && (
        <Banner kind="warning">
          {project.media!.placeholder_images} scene(s) use placeholder cards, not AI-generated images. Upload your own images or configure ComfyUI in Settings.
        </Banner>
      )}
      <div className="grid gap-4 xl:grid-cols-2">
        {scenes.map((s) => (
          <SceneCard
            key={s.id}
            scene={s}
            canEdit={editor && acts.has('edit_scenes')}
            canUpload={editor && acts.has('upload_image')}
            uploading={action.busy === `up-${s.id}`}
            onEdit={() => openEdit(s)}
            onUpload={(f) => void upload(s, f)}
          />
        ))}
      </div>

      <Modal
        open={!!editing}
        wide
        title={editing ? `Edit scene ${editing.scene_number}` : ''}
        onClose={() => setEditing(null)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setEditing(null)}>
              Cancel
            </Button>
            <Button loading={action.busy === 'scene'} onClick={() => void saveScene()}>
              Save scene
            </Button>
          </>
        }
      >
        {form &&
          editing &&
          SCENE_FIELDS.map((f) => (
            <Field
              key={f.key}
              label={f.label}
              hint={
                f.key === 'subtitle_text' ? (
                  `${form.subtitle_text.length}/80`
                ) : f.key === 'narration' ? (
                  <span aria-live="polite">
                    <WordBudget count={wordCount(form.narration)} scene={editing} /> · recommended {editing.word_budget_min}–{editing.word_budget_max}, Story QA
                    limit {editing.word_hard_limit}
                  </span>
                ) : undefined
              }
            >
              {f.rows === 1 ? (
                <input className={`input ${f.bangla ? 'bn' : ''}`} maxLength={f.max} value={form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
              ) : (
                <textarea className={`input ${f.bangla ? 'bn' : ''}`} rows={f.rows} maxLength={f.max} value={form[f.key]} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
              )}
            </Field>
          ))}
      </Modal>

      <Modal
        open={regenOpen}
        title="Regenerate storyboard"
        onClose={() => setRegenOpen(false)}
        footer={
          <>
            <Button variant="secondary" onClick={() => setRegenOpen(false)}>
              Cancel
            </Button>
            <Button loading={action.busy === 'regen'} icon={<RefreshCw className="h-4 w-4" />} onClick={() => void regenerate()}>
              Regenerate
            </Button>
          </>
        }
      >
        <p className="text-sm text-slate-600 dark:text-slate-300">
          The Scene Director re-creates all 7 scenes from the current story text, then QA runs again. Manual scene edits will be replaced.
        </p>
        <Field label="Notes for the director (optional)">
          <textarea className="input bn" rows={4} maxLength={4000} value={feedback} onChange={(e) => setFeedback(e.target.value)} placeholder="e.g. make scene 3 more intimate; shorter narration in scene 5" />
        </Field>
      </Modal>
    </div>
  )
}
