import { Download, Film, Subtitles } from 'lucide-react'
import { useState } from 'react'
import { Banner, ButtonLink, Card, EmptyState, KeyValue, PassFail } from '../../components/ui'
import { mediaUrl } from '../../services/api'
import type { RenderOut } from '../../types/api'
import { formatBytes, formatDate, formatSeconds, humanize } from '../../utils/format'
import type { TabProps } from './ProjectPage'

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

export default function VideoTab({ project }: TabProps) {
  const playable = project.renders.filter((r) => r.validation_report !== null)
  const defaultRender = playable.find((r) => r.status === 'completed') ?? playable[0]
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const selected = playable.find((r) => r.id === selectedId) ?? defaultRender

  if (!selected) {
    return (
      <EmptyState icon={<Film className="h-10 w-10" />} title="No video yet">
        After approval, media production and rendering create a 9:16 MP4. Validated videos appear here.
      </EmptyState>
    )
  }

  return (
    <div className="space-y-6">
      <Card title="Video preview">
        <RenderDetails render={selected} />
      </Card>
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
