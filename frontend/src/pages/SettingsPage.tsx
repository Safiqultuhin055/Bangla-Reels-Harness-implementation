import { Bot, CheckCircle2, Cpu, HardDrive, ListChecks, Mic, Play, Save, Server, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Banner, Button, Card, ErrorBanner, Field, KeyValue, PageSkeleton } from '../components/ui'
import { useAction, useAsync } from '../hooks/useAsync'
import { useAuth } from '../hooks/useAuth'
import { api } from '../services/api'
import type { LLMProvider, OllamaTestResult, RuntimeSettings, SettingsUpdate } from '../types/api'

const SAMPLE_TEXT = 'মা প্রতিদিন ভোরে উঠে রান্না করতেন। কেউ জানত না, তিনি নিজে কী খেতেন। আজ রাহাত বুঝতে পারছে, মায়ের ভালোবাসা কত গভীর ছিল।'

const PROVIDERS: { id: LLMProvider; label: string; blurb: string }[] = [
  { id: 'ollama', label: 'Local (Ollama)', blurb: 'Free and offline on this PC. Slow on a laptop CPU (about 30 min per story).' },
  { id: 'gemini', label: 'Gemini API key', blurb: 'Google AI in the cloud. About 1–2 min per story; free-tier limits apply.' },
]

function diff(a: RuntimeSettings, b: RuntimeSettings): SettingsUpdate {
  const out: Record<string, unknown> = {}
  for (const key of Object.keys(b) as (keyof RuntimeSettings)[]) {
    if (a[key] !== b[key]) out[key] = b[key]
  }
  return out as SettingsUpdate
}

export default function SettingsPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('admin')
  const canTest = hasRole('editor')
  const { data, error, loading, setData } = useAsync(() => api.getSettings(), [])
  const [form, setForm] = useState<RuntimeSettings | null>(null)
  const [saved, setSaved] = useState(false)
  const [ollama, setOllama] = useState<OllamaTestResult | null>(null)
  const [models, setModels] = useState<string[] | null>(null)
  const [sample, setSample] = useState(SAMPLE_TEXT)
  const [audioUrl, setAudioUrl] = useState<string | null>(null)
  const action = useAction()

  useEffect(() => {
    if (data) setForm(data.runtime)
  }, [data])

  useEffect(() => () => {
    if (audioUrl) URL.revokeObjectURL(audioUrl)
  }, [audioUrl])

  if (loading && !data) return <PageSkeleton />
  if (!data || !form) return <ErrorBanner error={error ?? 'Settings unavailable'} />

  const set = <K extends keyof RuntimeSettings>(k: K, v: RuntimeSettings[K]) => {
    setSaved(false)
    setForm({ ...form, [k]: v })
  }
  const changes = diff(data.runtime, form)
  const dirty = Object.keys(changes).length > 0
  const ro = !isAdmin
  const modelKey = form.llm_provider === 'gemini' ? 'gemini_model' : 'ollama_model'

  const save = async () => {
    const res = await action.run('save', () => api.updateSettings(changes))
    if (res) {
      setData(res)
      setSaved(true)
    }
  }
  const testOllama = async () => {
    setOllama(null)
    const res = await action.run('ollama', () => api.ollamaTest())
    if (res) setOllama(res)
  }
  const listModels = async () => {
    const res = await action.run('models', () => api.ollamaModels())
    if (res) setModels(res.models)
  }
  const preview = async () => {
    const url = await action.run('tts', () => api.ttsPreview(sample, form.tts_engine, form.tts_speed))
    if (url) setAudioUrl(url)
  }

  const engine = data.tts_engines.find((e) => e.name === form.tts_engine)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Settings</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Runtime options stored in the database. Secrets (API keys, DB password) live only in <code>backend/.env</code>.
          </p>
        </div>
        {isAdmin && (
          <Button icon={<Save className="h-4 w-4" />} disabled={!dirty} loading={action.busy === 'save'} onClick={() => void save()}>
            Save changes
          </Button>
        )}
      </div>

      {ro && <Banner kind="info">Read-only view. Only administrators can change settings.</Banner>}
      {saved && <Banner kind="success" onClose={() => setSaved(false)}>Settings saved.</Banner>}
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />

      <div className="grid gap-6 lg:grid-cols-2 [&>*]:min-w-0">
        {/* ---------------------------------------------------- Story AI provider */}
        <Card title={<span className="flex items-center gap-2"><Bot className="h-4 w-4" /> Story AI (text)</span>}>
          <div className="space-y-4">
            <Field label="Provider" hint="Keys stay in backend/.env. Switching applies to the next AI step.">
              <div className="grid gap-2 sm:grid-cols-2">
                {PROVIDERS.map((p) => {
                  const info = data.llm_providers?.[p.id]
                  const active = form.llm_provider === p.id
                  return (
                    <label
                      key={p.id}
                      className={`flex cursor-pointer gap-3 rounded-lg border p-3 text-sm ${
                        active ? 'border-brand-500 bg-brand-50 dark:bg-brand-950/30' : 'border-slate-200 dark:border-slate-800'
                      } ${ro ? 'cursor-default' : ''}`}
                    >
                      <input type="radio" name="llm_provider" className="mt-1 accent-brand-600" disabled={ro} checked={active} onChange={() => set('llm_provider', p.id)} />
                      <span className="min-w-0">
                        <span className="block font-medium">{p.id === 'ollama' && info && !info.local ? 'Ollama Cloud (API key)' : p.label}</span>
                        <span className="block text-xs text-slate-500 dark:text-slate-400">{p.blurb}</span>
                        <span className="mt-1 flex items-center gap-1 text-xs">
                          {info?.configured ? (
                            <><CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" /> {info.local ? 'Local server, no key needed' : 'API key configured'}</>
                          ) : (
                            <><XCircle className="h-3.5 w-3.5 text-red-500" /> Set <code>{info?.key_env ?? 'API key'}</code> in backend/.env, then restart</>
                          )}
                        </span>
                      </span>
                    </label>
                  )
                })}
              </div>
            </Field>
            <KeyValue
              items={[
                ['Endpoint', data.llm_providers?.[form.llm_provider]?.base_url ?? String(data.environment.ollama_base_url ?? '—')],
                ['Timeout', `${(form.llm_provider === 'gemini' ? data.environment.gemini_timeout_seconds : data.environment.ollama_timeout_seconds) ?? '—'} s`],
              ]}
            />
            <Field label="Model" hint={form.llm_provider === 'gemini' ? 'Free Gemini keys work with Flash models (e.g. gemini-flash-latest). Pro models need billing.' : 'Must exist on the Ollama server. Use “List models” to see what is available.'}>
              <input
                className="input"
                list="llm-models"
                disabled={ro}
                value={form[modelKey]}
                onChange={(e) => set(modelKey, e.target.value)}
                placeholder={form.llm_provider === 'gemini' ? 'e.g. gemini-flash-latest' : 'e.g. bangla-gemma4-12b'}
              />
              <datalist id="llm-models">
                {(models ?? []).map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </Field>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" size="sm" disabled={!canTest} loading={action.busy === 'ollama'} onClick={() => void testOllama()} icon={<Server className="h-3.5 w-3.5" />}>
                Test connection
              </Button>
              <Button variant="secondary" size="sm" disabled={!canTest} loading={action.busy === 'models'} onClick={() => void listModels()} icon={<ListChecks className="h-3.5 w-3.5" />}>
                List models
              </Button>
            </div>
            {dirty && (changes.llm_provider !== undefined || changes[modelKey] !== undefined) && (
              <p className="text-xs text-amber-600">Save first — the connection test and model list use the saved provider and model.</p>
            )}
            {ollama && (
              <Banner kind={ollama.ok ? 'success' : 'warning'}>
                <div className="font-medium">{ollama.message ?? (ollama.ok ? 'Connected' : 'Not ready')}</div>
                <div className="mt-1 space-y-0.5 text-xs">
                  {ollama.models_available !== undefined && <div>Models visible to key: {ollama.models_available}</div>}
                  {ollama.model_listed === false && <div>Selected model was not in the model list.</div>}
                  {ollama.models_error && <div>Model list: {ollama.models_error}</div>}
                  {ollama.latency_ms !== undefined && <div>Latency: {ollama.latency_ms} ms</div>}
                  {ollama.reply_excerpt && <div className="bn">Reply: {ollama.reply_excerpt}</div>}
                </div>
              </Banner>
            )}
            {models && (
              <div className="max-h-40 overflow-y-auto rounded-lg border border-slate-200 p-2 text-xs dark:border-slate-800">
                {models.length === 0 ? 'No models returned.' : models.map((m) => (
                  <button key={m} type="button" disabled={ro} className="block w-full rounded px-2 py-1 text-left hover:bg-slate-100 disabled:cursor-default dark:hover:bg-slate-800" onClick={() => set(modelKey, m)}>
                    {m}
                  </button>
                ))}
              </div>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label={`Creativity (temperature): ${form.llm_temperature.toFixed(2)}`}>
                <input type="range" min={0} max={1.5} step={0.05} disabled={ro} value={form.llm_temperature} onChange={(e) => set('llm_temperature', Number(e.target.value))} className="w-full accent-brand-600" />
              </Field>
              <Field label="Max automatic QA revisions" hint="Before handing the story to a human">
                <select className="input" disabled={ro} value={form.max_qa_auto_revisions} onChange={(e) => set('max_qa_auto_revisions', Number(e.target.value))}>
                  {[0, 1, 2, 3].map((n) => (
                    <option key={n} value={n}>{n}</option>
                  ))}
                </select>
              </Field>
            </div>
          </div>
        </Card>

        {/* ---------------------------------------------------- TTS */}
        <Card title={<span className="flex items-center gap-2"><Mic className="h-4 w-4" /> Bangla voice (local TTS)</span>}>
          <div className="space-y-4">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="text-slate-500 uppercase">
                  <tr>
                    <th className="py-1 pr-3">Engine</th>
                    <th className="py-1 pr-3">Status</th>
                    <th className="py-1 pr-3">Quality</th>
                    <th className="py-1">License</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {data.tts_engines.map((e) => (
                    <tr key={e.name} className={e.name === form.tts_engine ? 'font-semibold' : ''}>
                      <td className="py-2 pr-3">{e.name}</td>
                      <td className="py-2 pr-3">
                        <span className={e.available ? 'text-emerald-600' : 'text-red-600'}>{e.available ? 'available' : 'unavailable'}</span>
                        <div className="font-normal text-slate-500">{e.detail}</div>
                      </td>
                      <td className="py-2 pr-3 font-normal">{e.quality}</td>
                      <td className={`py-2 font-normal ${/NC|non-commercial/i.test(e.license) ? 'text-amber-600' : ''}`}>{e.license}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {engine && /NC|non-commercial/i.test(engine.license) && (
              <Banner kind="warning">
                <strong>{engine.name}</strong> voices are licensed {engine.license}. Monetised Facebook reels may count as commercial use —
                check the license or switch engines before publishing commercially.
              </Banner>
            )}
            {form.tts_engine === 'gemini' && (
              <Banner kind="info">
                Gemini voice is natural and emotional, but it runs in Google's cloud (narration text is sent to Google). A free key allows
                only about <strong>10 voice requests per day</strong> (one Reel needs 7). Enable billing on the key for regular use. If the
                quota runs out, finished scenes are kept and Retry continues later.
              </Banner>
            )}
            {engine && !engine.available && (
              <Banner kind="error">Selected engine is unavailable: {engine.detail}. Media generation will fail (no voice is substituted automatically).</Banner>
            )}
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Engine">
                <select className="input" disabled={ro} value={form.tts_engine} onChange={(e) => set('tts_engine', e.target.value as RuntimeSettings['tts_engine'])}>
                  <option value="mms">MMS (facebook/mms-tts-ben)</option>
                  <option value="espeak">espeak-ng (bn)</option>
                  <option value="piper">Piper (custom Bangla voice)</option>
                  <option value="gemini">Gemini (cloud, natural Bangla)</option>
                </select>
              </Field>
              <Field label={`Speaking speed: ${form.tts_speed.toFixed(2)}×`}>
                <input type="range" min={0.7} max={1.3} step={0.05} disabled={ro} value={form.tts_speed} onChange={(e) => set('tts_speed', Number(e.target.value))} className="w-full accent-brand-600" />
              </Field>
            </div>
            <Field label="Voice override" hint="Gemini voice name (e.g. Kore, Puck, Charon), espeak voice name or Piper .onnx path; leave empty for the engine default">
              <input className="input" disabled={ro} value={form.tts_voice} onChange={(e) => set('tts_voice', e.target.value)} />
            </Field>
            <Field label="Preview text (Bangla)">
              <textarea className="input bn min-h-20" maxLength={500} value={sample} onChange={(e) => setSample(e.target.value)} />
            </Field>
            <div className="flex flex-wrap items-center gap-3">
              <Button variant="secondary" size="sm" disabled={!canTest || sample.trim().length < 2} loading={action.busy === 'tts'} onClick={() => void preview()} icon={<Play className="h-3.5 w-3.5" />}>
                Preview voice
              </Button>
              <span className="text-xs text-slate-500">First MMS run downloads the model (~150 MB) and can take a minute.</span>
            </div>
            {audioUrl && <audio controls src={audioUrl} className="w-full" autoPlay />}
          </div>
        </Card>

        {/* ---------------------------------------------------- media output */}
        <Card title={<span className="flex items-center gap-2"><Cpu className="h-4 w-4" /> Media output</span>}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Image provider" hint={form.image_provider === 'placeholder' ? 'Labelled gradient cards — not AI images' : 'Requires a running ComfyUI server'}>
              <select className="input" disabled={ro} value={form.image_provider} onChange={(e) => set('image_provider', e.target.value as RuntimeSettings['image_provider'])}>
                <option value="placeholder">Placeholder cards (local)</option>
                <option value="comfyui">ComfyUI</option>
              </select>
            </Field>
            <Field label="Default render quality">
              <select className="input" disabled={ro} value={form.default_render_quality} onChange={(e) => set('default_render_quality', e.target.value as RuntimeSettings['default_render_quality'])}>
                <option value="final">Final 1080×1920</option>
                <option value="preview">Preview 540×960 (fast)</option>
              </select>
            </Field>
            <Field label="Subtitle font" hint="Must contain Bengali glyphs: Nirmala UI on Windows, Noto Sans Bengali on Linux">
              <input className="input" disabled={ro} value={form.subtitle_font} onChange={(e) => set('subtitle_font', e.target.value)} />
            </Field>
            <Field label={`Subtitle size: ${form.subtitle_font_size}px`}>
              <input type="range" min={24} max={120} step={2} disabled={ro} value={form.subtitle_font_size} onChange={(e) => set('subtitle_font_size', Number(e.target.value))} className="w-full accent-brand-600" />
            </Field>
            <Field label={`Transition: ${form.transition_seconds.toFixed(2)}s`}>
              <input type="range" min={0} max={1.5} step={0.05} disabled={ro} value={form.transition_seconds} onChange={(e) => set('transition_seconds', Number(e.target.value))} className="w-full accent-brand-600" />
            </Field>
            <Field label={`Music volume: ${Math.round(form.music_volume * 100)}%`}>
              <input type="range" min={0} max={1} step={0.01} disabled={ro} value={form.music_volume} onChange={(e) => set('music_volume', Number(e.target.value))} className="w-full accent-brand-600" />
            </Field>
            <Field label={`Duration tolerance: ±${form.duration_tolerance_seconds.toFixed(1)}s`} hint="Final video QA fails outside this window">
              <input type="range" min={0.5} max={10} step={0.5} disabled={ro} value={form.duration_tolerance_seconds} onChange={(e) => set('duration_tolerance_seconds', Number(e.target.value))} className="w-full accent-brand-600" />
            </Field>
            <label className="flex items-center gap-2 self-end pb-2 text-sm">
              <input type="checkbox" disabled={ro} checked={form.show_onscreen_text} onChange={(e) => set('show_onscreen_text', e.target.checked)} className="h-4 w-4 accent-brand-600" />
              Show on-screen Bangla text per scene
            </label>
          </div>
        </Card>

        {/* ---------------------------------------------------- system */}
        <Card title={<span className="flex items-center gap-2"><HardDrive className="h-4 w-4" /> FFmpeg & storage</span>}>
          <KeyValue
            items={[
              ['FFmpeg', data.ffmpeg.found ? `found (${data.ffmpeg.version ?? 'unknown version'})` : 'NOT FOUND — install FFmpeg'],
              ['FFmpeg path', data.ffmpeg.custom_path ? 'custom (FFMPEG_PATH)' : 'from PATH'],
              ['Disk free', `${data.storage.free_gb} GB of ${data.storage.total_gb} GB`],
              ['Max upload', `${data.storage.max_upload_mb} MB`],
              ['Environment', String(data.environment.app_env ?? '—')],
              ['MMS model', String(data.environment.tts_mms_model ?? '—')],
              ['ComfyUI URL', String(data.environment.comfyui_url ?? '—')],
              ['Ollama retries', String(data.environment.ollama_max_retries ?? '—')],
              ['Gemini retries', String(data.environment.gemini_max_retries ?? '—')],
            ]}
          />
        </Card>
      </div>
    </div>
  )
}
