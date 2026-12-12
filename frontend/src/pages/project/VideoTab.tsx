import { Check, Copy, Download, Film, RefreshCw, Sparkles, Subtitles } from 'lucide-react'
import { useRef, useState, type ReactNode, type RefObject } from 'react'
import { Banner, Button, ButtonLink, Card, EmptyState, ErrorBanner, KeyValue, PassFail, Spinner } from '../../components/ui'
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { isRunning } from '../../hooks/usePolling'
import { api, mediaUrl } from '../../services/api'
import type { RenderOut } from '../../types/api'
import { formatBytes, formatDate, formatSeconds, humanize } from '../../utils/format'
import type { TabProps } from './ProjectPage'

/**
 * Clipboard API first (it needs a secure context: https or localhost). Otherwise the legacy copy command on a
 * hidden, selected textarea. Returns false when neither worked.
 */
async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
      return true
    }
  } catch {
    /* permission denied - try the fallback */
  }
  const area = document.createElement('textarea')
  area.value = text
  area.setAttribute('readonly', '')
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  let ok = false
  try {
    ok = document.execCommand('copy')
  } catch {
    ok = false
  }
  area.remove()
  return ok
}

/** Copies `text`; when copying is impossible it selects the text of `target` so the user can press Ctrl+C. */
function CopyButton({ text, target, label = 'Copy' }: { text: string; target: RefObject<HTMLElement | null>; label?: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'manual'>('idle')
  const onClick = async () => {
    const ok = await copyText(text)
    if (!ok && target.current) {
      const range = document.createRange()
      range.selectNodeContents(target.current)
      const selection = window.getSelection()
      selection?.removeAllRanges()
      selection?.addRange(range)
    }
    setState(ok ? 'copied' : 'manual')
    window.setTimeout(() => setState('idle'), 2500)
  }
  return (
    <Button
      size="sm"
      variant="ghost"
      icon={state === 'copied' ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
      onClick={() => void onClick()}
    >
      {state === 'copied' ? 'Copied' : state === 'manual' ? 'Selected - press Ctrl+C' : label}
    </Button>
  )
}

function CopyField({ label, text, children }: { label: string; text: string; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null)
  return (
    <div>
      <div className="flex items-center justify-between gap-2">
        <h3 className="label">{label}</h3>
        <CopyButton text={text} target={ref} />
      </div>
      <div ref={ref} className="bn min-w-0 break-words text-sm text-slate-800 dark:text-slate-100">
        {children}
      </div>
    </div>
  )
}

/** Facebook post copy for the approved story: generate / regenerate, then copy each part. */
function SocialCopyCard({ project, reload }: TabProps) {
  const { hasRole } = useAuth()
  const action = useAction()
  const postRef = useRef<HTMLPreElement>(null)
  const copy = project.story?.social_copy ?? null
  const pending = !!copy?.pending
  const canEdit = hasRole('editor')
  const allowed = project.available_actions.includes('social_copy')
  const title = copy?.title ?? ''
  const caption = copy?.caption ?? ''
  const hashtags = (copy?.hashtags ?? []).join(' ')
  const post = `${caption}\n\n${hashtags}`
  const hasCopy = !!title && !!caption

  const generate = async () => {
    const res = await action.run('social', () => api.generateSocialCopy(project.id))
    if (res !== undefined) await reload()
  }

  return (
    <Card
      title="Facebook post"
      actions={
        canEdit && (
          <Button
            size="sm"
            variant={hasCopy ? 'secondary' : 'primary'}
            icon={hasCopy ? <RefreshCw className="h-4 w-4" /> : <Sparkles className="h-4 w-4" />}
            loading={pending || action.busy === 'social'}
            disabled={!allowed}
            onClick={() => void generate()}
          >
            {pending ? 'Writing…' : hasCopy ? 'Regenerate' : 'Generate'}
          </Button>
        )
      }
    >
      <div className="space-y-4">
        <ErrorBanner error={action.error} onClose={() => action.setError(null)} />
        {pending && <Spinner label="Writing the Bangla title, caption and hashtags…" />}
        {!pending && copy?.error && (
          <Banner kind="error">
            The post could not be written: {copy.error}
            {hasCopy && ' The previous copy is kept below.'}
          </Banner>
        )}
        {canEdit && !allowed && !pending && isRunning(project.status) && (
          <p className="text-xs text-slate-500">Available when the running job has finished.</p>
        )}
        {hasCopy ? (
          <>
            <CopyField label="Title" text={title}>
              {title}
            </CopyField>
            <CopyField label="Caption" text={caption}>
              <p className="whitespace-pre-line">{caption}</p>
            </CopyField>
            <CopyField label="Hashtags" text={hashtags}>
              <p className="text-brand-700 dark:text-brand-200">{hashtags}</p>
            </CopyField>
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
              <span className="text-xs text-slate-500">
                {copy?.model ?? 'AI'} · {formatDate(copy?.generated_at)}
              </span>
              {/* Exactly the "Copy all" text for its select-and-Ctrl+C fallback; the fields above also contain
                  their labels and Copy buttons, which must not end up in the post. */}
              <pre ref={postRef} aria-hidden="true" className="sr-only" style={{ whiteSpace: 'pre-wrap' }}>
                {post}
              </pre>
              <CopyButton text={post} target={postRef} label="Copy all" />
            </div>
          </>
        ) : (
          !pending &&
          !copy?.error && (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Write a Bangla title, a short caption that ends with a gentle call to action, and 5–12 Bangla and English hashtags
              for posting this Reel on Facebook. Uses the active text AI; the project status is not affected.
            </p>
          )
        )}
      </div>
    </Card>
  )
}

function RenderDetails({ render }: { render: RenderOut }) {
  const video = mediaUrl(render.video_url)
  const report = render.validation_report
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,360px)_1fr]">
      <div className="mx-auto w-full max-w-[360px]">
        {video ? (
          <div className="overflow-hidden rounded-2xl bg-black shadow-lg ring-1 ring-slate-900/10">
            <video key={render.id} src={video} controls playsInline preload="metadata" className="aspect-[9/16] w-full bg-black object-contain" />
          </div>
        ) : (
          <div className="flex aspect-[9/16] items-center justify-center rounded-2xl bg-slate-200 text-sm text-slate-500 dark:bg-slate-800">Video not available</div>
        )}
        <div className="mt-3 flex flex-wrap justify-center gap-2">
          {render.download_url && render.validation_passed && (
            <ButtonLink to={mediaUrl(render.download_url)!} download icon={<Download className="h-4 w-4" />}>
              Download MP4
            </ButtonLink>
          )}
          {render.srt_url && (
            <ButtonLink to={mediaUrl(render.srt_url)!} download variant="secondary" icon={<Subtitles className="h-4 w-4" />}>
              SRT subtitles
            </ButtonLink>
          )}
        </div>
      </div>

      <div className="space-y-5">
        <div className="flex flex-wrap items-center gap-2">
          <PassFail passed={render.validation_passed} label={render.validation_passed ? 'Validation passed' : render.validation_passed === false ? 'Validation failed' : 'Not validated'} />
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium capitalize dark:bg-slate-800">{render.quality}</span>
        </div>
        {(render.placeholder_images ?? 0) > 0 && (
          <Banner kind="warning">This video contains {render.placeholder_images} placeholder scene image(s) — not AI-generated artwork.</Banner>
        )}
        {render.error && <Banner kind="error">{render.error}</Banner>}
        <KeyValue
          items={[
            ['Duration', formatSeconds(render.duration_seconds, 2)],
            ['Resolution', render.width && render.height ? `${render.width}×${render.height} (9:16)` : '—'],
            ['Video codec', render.video_codec ?? '—'],
            ['Audio', render.has_audio ? `yes (${render.audio_codec ?? '?'})` : 'no'],
            ['Subtitles', render.has_subtitles ? 'burned in + SRT' : 'no'],
            ['File size', formatBytes(render.file_size_bytes)],
            ['Rendered', formatDate(render.finished_at ?? render.created_at)],
          ]}
        />
        {report && (
          <div>
            <h3 className="label">Final video QA</h3>
            <ul className="space-y-1.5">
              {report.checks.map((c) => (
                <li key={c.name} className="flex items-start gap-2 text-sm">
                  <PassFail passed={c.passed} label={c.passed ? 'OK' : c.critical ? 'Fail' : 'Warn'} />
                  <span className="font-medium">{humanize(c.name)}</span>
                  <span className="min-w-0 break-words text-slate-500 dark:text-slate-400">— {c.detail}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  )
}

export default function VideoTab({ project, reload }: TabProps) {
  const playable = project.renders.filter((r) => r.validation_report !== null)
  const defaultRender = playable.find((r) => r.status === 'completed') ?? playable[0]
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const selected = playable.find((r) => r.id === selectedId) ?? defaultRender
  const social = project.approved ? <SocialCopyCard project={project} reload={reload} /> : null

  if (!selected) {
    return (
      <div className="space-y-6">
        <EmptyState icon={<Film className="h-10 w-10" />} title="No video yet">
          After approval, media production and rendering create a 9:16 MP4. Validated videos appear here.
        </EmptyState>
        {social}
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <Card title="Video preview">
        <RenderDetails render={selected} />
      </Card>
      {social}
      {project.renders.length > 1 && (
        <Card title="Render history">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-slate-500 uppercase">
                <tr>
                  <th className="py-2 pr-4">Started</th>
                  <th className="py-2 pr-4">Quality</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Duration</th>
                  <th className="py-2 pr-4">QA</th>
                  <th className="py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {project.renders.map((r) => (
                  <tr key={r.id} className={r.id === selected.id ? 'bg-brand-50/60 dark:bg-brand-600/10' : ''}>
                    <td className="py-2 pr-4 text-xs whitespace-nowrap">{formatDate(r.created_at)}</td>
                    <td className="py-2 pr-4 capitalize">{r.quality}</td>
                    <td className="py-2 pr-4">{humanize(r.status)}</td>
                    <td className="py-2 pr-4 tabular-nums">{formatSeconds(r.duration_seconds)}</td>
                    <td className="py-2 pr-4">
                      <PassFail passed={r.validation_passed} />
                    </td>
                    <td className="py-2 text-right">
                      {r.validation_report && r.id !== selected.id && (
                        <button type="button" className="text-xs font-medium text-brand-600 hover:underline" onClick={() => setSelectedId(r.id)}>
                          View
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}
