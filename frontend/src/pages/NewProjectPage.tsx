import { Sparkles } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { Banner, Button, Card, ErrorBanner, Field } from '../components/ui'
import { useAuth } from '../hooks/useAuth'
import { api, errorMessage } from '../services/api'
import type { ProjectCreate } from '../types/api'

const CATEGORIES = ['পারিবারিক', 'অনুপ্রেরণামূলক', 'বন্ধুত্ব', 'ভালোবাসা', 'মা-বাবা', 'সামাজিক', 'শিক্ষামূলক', 'গ্রামীণ জীবন']
const TONES = ['heart-touching', 'hopeful', 'bittersweet', 'nostalgic', 'inspiring', 'tragic but uplifting']

export const EMPTY_PROJECT: ProjectCreate = {
  title: '',
  topic: '',
  category: 'পারিবারিক',
  target_audience: 'Bangla-speaking Facebook users, 18-45',
  emotional_tone: 'heart-touching',
  moral_message: '',
  language: 'bn',
  duration_seconds: 60,
}

export function ProjectForm({ value, onChange, disabled }: { value: ProjectCreate; onChange: (v: ProjectCreate) => void; disabled?: boolean }) {
  const set = <K extends keyof ProjectCreate>(k: K, v: ProjectCreate[K]) => onChange({ ...value, [k]: v })
  return (
    <div className="grid gap-5 md:grid-cols-2">
      <Field label="Project title">
        <input className="input bn" required minLength={2} maxLength={200} disabled={disabled} value={value.title} onChange={(e) => set('title', e.target.value)} placeholder="মায়ের শেষ চিঠি" />
      </Field>
      <Field label="Story category">
        <input className="input bn" list="categories" maxLength={100} disabled={disabled} value={value.category} onChange={(e) => set('category', e.target.value)} />
        <datalist id="categories">
          {CATEGORIES.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
      </Field>
      <div className="md:col-span-2">
        <Field label="Story topic / idea" hint="Describe the premise in Bangla or English. The AI writes an original Bangla story from it.">
          <textarea className="input bn min-h-28" required minLength={5} maxLength={2000} disabled={disabled} value={value.topic} onChange={(e) => set('topic', e.target.value)} placeholder="A son working abroad finds an unsent letter from his late mother…" />
        </Field>
      </div>
      <Field label="Target audience">
        <input className="input bn" maxLength={200} disabled={disabled} value={value.target_audience} onChange={(e) => set('target_audience', e.target.value)} />
      </Field>
      <Field label="Emotional tone">
        <input className="input" list="tones" maxLength={100} disabled={disabled} value={value.emotional_tone} onChange={(e) => set('emotional_tone', e.target.value)} />
        <datalist id="tones">
          {TONES.map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
      </Field>
      <div className="md:col-span-2">
        <Field label="Moral / message">
          <input className="input bn" maxLength={1000} disabled={disabled} value={value.moral_message} onChange={(e) => set('moral_message', e.target.value)} placeholder="মায়ের ভালোবাসার কোনো তুলনা নেই" />
        </Field>
      </div>
      <Field label="Language">
        <select className="input" value="bn" disabled>
          <option value="bn">বাংলা (Bangla)</option>
        </select>
      </Field>
      <Field label={`Video duration: ${value.duration_seconds} seconds`} hint="7 scenes, timing scales 1:2:2:2:2:2:1 (default 60s = 5s hook, 5×10s, 5s ending).">
        <input
          type="range"
          min={30}
          max={90}
          step={5}
          disabled={disabled}
          value={value.duration_seconds}
          onChange={(e) => set('duration_seconds', Number(e.target.value))}
          className="mt-2 w-full accent-brand-600"
        />
      </Field>
    </div>
  )
}

export default function NewProjectPage() {
  const navigate = useNavigate()
  const { hasRole } = useAuth()
  const [form, setForm] = useState<ProjectCreate>(EMPTY_PROJECT)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const canCreate = hasRole('editor')

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const project = await api.createProject(form)
      navigate(`/projects/${project.id}`)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold">New Reel Project</h1>
        <p className="text-sm text-slate-500 dark:text-slate-400">
          Describe the story. Generation runs only when you click “Generate story” on the next screen, and nothing is
          rendered until you approve it.
        </p>
      </div>
      {!canCreate && <Banner kind="warning">Your role is read-only (viewer). Ask an admin for editor access.</Banner>}
      <form onSubmit={submit}>
        <Card>
          <div className="space-y-5">
            <ErrorBanner error={error} />
            <ProjectForm value={form} onChange={setForm} disabled={!canCreate} />
            <div className="flex justify-end">
              <Button type="submit" loading={busy} disabled={!canCreate} icon={<Sparkles className="h-4 w-4" />}>
                Create project
              </Button>
            </div>
          </div>
        </Card>
      </form>
    </div>
  )
}
