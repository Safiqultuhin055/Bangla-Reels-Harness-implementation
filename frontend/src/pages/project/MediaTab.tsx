import { CheckCircle2, Clapperboard, Image, Mic, Music, Play, Subtitles, Trash2, Upload, Wand2, XCircle } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'
import { Banner, Button, Card, ErrorBanner, ProgressBar } from '../../components/ui'
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api } from '../../services/api'
import type { RenderQuality } from '../../types/api'
import { formatDate, humanize } from '../../utils/format'
import type { TabProps } from './ProjectPage'

function Meter({ icon, label, done, total, extra }: { icon: ReactNode; label: string; done: number; total: number; extra?: ReactNode }) {
  const pct = total ? Math.round((done / total) * 100) : 0
  return (
    <div className="rounded-xl border border-slate-200 p-4 dark:border-slate-800">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-2 text-sm font-medium">
          {icon}
          {label}
        </span>
        <span className="text-sm font-semibold tabular-nums">
          {done}/{total}
        </span>
      </div>
      <div className="mt-3">
        <ProgressBar value={pct} tone={pct === 100 ? 'emerald' : 'brand'} />
      </div>
      {extra && <div className="mt-2 text-xs text-slate-500 dark:text-slate-400">{extra}</div>}
    </div>
  )
}

export default function MediaTab({ project, reload }: TabProps) {
  const { hasRole } = useAuth()
  const editor = hasRole('editor')
  const acts = new Set(project.available_actions)
  const media = project.media
  const latest = project.renders[0]
  const action = useAction()
  const musicRef = useRef<HTMLInputElement>(null)
  const [regenImages, setRegenImages] = useState(false)
  const [regenVoice, setRegenVoice] = useState(false)
  const [renderAfter, setRenderAfter] = useState(true)
  const [quality, setQuality] = useState<RenderQuality | ''>('')
  const [notice, setNotice] = useState<string | null>(null)

  const job = async (name: string, fn: () => Promise<{ message: string }>) => {
    const res = await action.run(name, fn)
    if (res) {
      setNotice(res.message)
      await reload()
    }
  }

  const uploadMusic = async (file: File) => {
    const res = await action.run('music', () => api.uploadMusic(project.id, file))
    if (res) {
      setNotice(`Music attached (${res.original_name ?? 'audio'}, ${res.duration_seconds?.toFixed(0) ?? '?'}s).`)
      await reload()
    }
  }

  if (!project.approved && !media?.images_ready && !media?.voices_ready) {
    return (
      <Banner kind="info">
        Media production unlocks after a human approves the story and storyboard in the Approval Center. This keeps image, voice and
        rendering work from running on content nobody has reviewed.
      </Banner>
    )
  }

  const running = isRunning(project.status)
  const subtitlesDone = media?.subtitles_ready ? 1 : 0

  return (
    <div className="space-y-6">
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />
      {notice && (
        <Banner kind="success" onClose={() => setNotice(null)}>
          {notice}
        </Banner>
      )}
      {(media?.placeholder_images ?? 0) > 0 && (
        <Banner kind="warning">
          {media!.placeholder_images} of {media!.scenes_total} scene images are <strong>placeholder cards</strong> (labelled gradients), not AI-generated
          artwork. Upload real images per scene in the Storyboard tab or switch the image provider to ComfyUI in Settings.
        </Banner>
      )}
      {project.status === 'failed' && <Banner kind="error"><span className="bn">{project.status_message}</span></Banner>}

      {media && (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <Meter icon={<Image className="h-4 w-4 text-sky-500" />} label="Scene images" done={media.images_ready} total={media.scenes_total} />
          <Meter icon={<Mic className="h-4 w-4 text-violet-500" />} label="Bangla voice" done={media.voices_ready} total={media.scenes_total} />
          <Meter icon={<Subtitles className="h-4 w-4 text-amber-500" />} label="Subtitles" done={subtitlesDone} total={1} extra={media.subtitles_ready ? 'SRT + burned-in ASS' : 'Created during rendering'} />
          <Meter
            icon={<Clapperboard className="h-4 w-4 text-emerald-500" />}
            label="Render"
            done={latest?.status === 'completed' ? 1 : 0}
            total={1}
            extra={latest ? `${latest.quality} · ${humanize(latest.status)}` : 'Not rendered yet'}
          />
        </div>
      )}

      {running && (
        <Card title="Current job">
          <div className="space-y-2">
            <div className="flex justify-between text-sm">
              <span className="bn">{project.status_message}</span>
              <span className="tabular-nums">{project.progress}%</span>
            </div>
            <ProgressBar value={project.progress} />
          </div>
        </Card>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={<span className="flex items-center gap-2"><Wand2 className="h-4 w-4" /> Generate media</span>}>
          {editor && acts.has('generate_media') ? (
            <div className="space-y-4">
              <p className="text-sm text-slate-600 dark:text-slate-300">
                Creates missing scene images and Bangla narration. Existing voice tracks are reused when the narration hasn&apos;t changed; uploaded images are always kept.
              </p>
              <div className="space-y-2 text-sm">
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={regenImages} onChange={(e) => setRegenImages(e.target.checked)} className="h-4 w-4 accent-brand-600" />
                  Regenerate generated images
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={regenVoice} onChange={(e) => setRegenVoice(e.target.checked)} className="h-4 w-4 accent-brand-600" />
                  Re-synthesize all voice tracks
                </label>
                <label className="flex items-center gap-2">
                  <input type="checkbox" checked={renderAfter} onChange={(e) => setRenderAfter(e.target.checked)} className="h-4 w-4 accent-brand-600" />
                  Render the video afterwards
                </label>
              </div>
              {renderAfter && (
                <select className="input" value={quality} onChange={(e) => setQuality(e.target.value as RenderQuality | '')} aria-label="Render quality">
                  <option value="">Default quality (Settings)</option>
                  <option value="preview">Preview 540×960 (fast)</option>
                  <option value="final">Final 1080×1920</option>
                </select>
              )}
              <Button
                icon={<Wand2 className="h-4 w-4" />}
                loading={action.busy === 'media'}
                onClick={() =>
                  void job('media', () =>
                    api.generateMedia(project.id, {
                      regenerate_images: regenImages,
                      regenerate_voice: regenVoice,
                      render_after: renderAfter,
                      quality: renderAfter && quality ? quality : null,
                    }),
                  )
                }
              >
                Generate media
              </Button>
            </div>
          ) : (
            <p className="text-sm text-slate-500">{running ? 'A job is running…' : 'Not available in the current state.'}</p>
          )}
        </Card>

        <Card title={<span className="flex items-center gap-2"><Play className="h-4 w-4" /> Render video</span>}>
          {editor && acts.has('render') ? (
            <div className="space-y-4">
              <p className="text-sm text-slate-600 dark:text-slate-300">
                FFmpeg composes the scenes (Ken Burns motion, transitions), narration, optional music and Bangla subtitles into an H.264/AAC MP4, then the
                Final Video QA agent validates it.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button variant="secondary" loading={action.busy === 'preview'} onClick={() => void job('preview', () => api.render(project.id, 'preview'))}>
                  Preview render (540×960)
                </Button>
                <Button loading={action.busy === 'final'} onClick={() => void job('final', () => api.render(project.id, 'final'))}>
                  Final render (1080×1920)
                </Button>
              </div>
            </div>
          ) : (
            <p className="text-sm text-slate-500">
              {running ? 'A job is running…' : 'Rendering becomes available once every scene has an image and a voice track.'}
            </p>
          )}
        </Card>

        <Card title={<span className="flex items-center gap-2"><Music className="h-4 w-4" /> Background music</span>}>
          <div className="space-y-3">
            <p className="text-sm">
              {media?.music_attached ? (
                <span className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-emerald-500" /> {media.music_name ?? 'Music attached'}</span>
              ) : (
                <span className="text-slate-500">No music attached — narration only.</span>
              )}
            </p>
            <p className="text-xs text-slate-500">Use only licensed or your own audio (MP3, WAV, M4A, AAC, OGG, FLAC; ≥ 5 s). It is ducked under the narration automatically.</p>
            {editor && acts.has('upload_music') && (
              <div className="flex flex-wrap gap-2">
                <input
                  ref={musicRef}
                  type="file"
                  accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/*"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    if (f) void uploadMusic(f)
                    e.target.value = ''
                  }}
                />
                <Button variant="secondary" size="sm" icon={<Upload className="h-3.5 w-3.5" />} loading={action.busy === 'music'} onClick={() => musicRef.current?.click()}>
                  {media?.music_attached ? 'Replace music' : 'Upload music'}
                </Button>
                {media?.music_attached && (
                  <Button
                    variant="ghost"
                    size="sm"
                    icon={<Trash2 className="h-3.5 w-3.5" />}
                    loading={action.busy === 'rm-music'}
                    onClick={async () => {
                      const r = await action.run('rm-music', async () => {
                        await api.removeMusic(project.id)
                        return true
                      })
                      if (r) await reload()
                    }}
                  >
                    Remove
                  </Button>
                )}
              </div>
            )}
          </div>
        </Card>

        <Card title="Latest render">
          {latest ? (
            <div className="space-y-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                {latest.status === 'completed' ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                ) : latest.status === 'failed' ? (
                  <XCircle className="h-4 w-4 text-red-500" />
                ) : null}
                <span className="font-medium">{humanize(latest.status)}</span>
                <span className="text-slate-500">· {latest.quality} · started {formatDate(latest.created_at)}</span>
              </div>
              {(latest.status === 'rendering' || latest.status === 'validating' || latest.status === 'queued') && <ProgressBar value={latest.progress} />}
              {latest.error && <Banner kind="error">{latest.error}</Banner>}
            </div>
          ) : (
            <p className="text-sm text-slate-500">No render yet.</p>
          )}
        </Card>
      </div>
    </div>
  )
}
