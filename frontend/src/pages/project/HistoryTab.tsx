import { RefreshCw, Timer } from 'lucide-react'
import { Button, Card, ErrorBanner, PassFail, Skeleton } from '../../components/ui'
import { useAsync } from '../../hooks/useAsync'
import { api } from '../../services/api'
import { formatDate, formatSeconds } from '../../utils/format'
import type { TabProps } from './ProjectPage'

export default function HistoryTab({ project }: TabProps) {
  const { data, error, loading, reload } = useAsync(() => api.projectHistory(project.id), [project.id, project.status])

  if (loading && !data) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex justify-end">
        <Button variant="secondary" size="sm" icon={<RefreshCw className="h-3.5 w-3.5" />} loading={loading} onClick={() => void reload()}>
          Refresh
        </Button>
      </div>
      <ErrorBanner error={error} />
      {data && (
        <>
          <Card title="Story versions">
            {data.story_versions.length === 0 ? (
              <p className="text-sm text-slate-500">No story versions yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-slate-500 uppercase">
                    <tr>
                      <th className="py-2 pr-4">Version</th>
                      <th className="py-2 pr-4">Title</th>
                      <th className="py-2 pr-4">Source</th>
                      <th className="py-2 pr-4">QA</th>
                      <th className="py-2 pr-4">Revision notes</th>
                      <th className="py-2">Created</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.story_versions.map((v) => (
                      <tr key={v.id} className="align-top">
                        <td className="py-2 pr-4 font-semibold whitespace-nowrap">
                          v{v.version}
                          {v.is_current && <span className="ml-1 rounded bg-brand-100 px-1.5 text-xs text-brand-700 dark:bg-brand-600/20 dark:text-brand-200">current</span>}
                        </td>
                        <td className="bn py-2 pr-4">{v.title}</td>
                        <td className="py-2 pr-4">{v.source}</td>
                        <td className="py-2 pr-4">
                          <PassFail passed={v.qa_passed} />
                        </td>
                        <td className="bn max-w-xs py-2 pr-4 text-xs whitespace-pre-line text-slate-500">{v.revision_feedback || '—'}</td>
                        <td className="py-2 text-xs whitespace-nowrap text-slate-500">{formatDate(v.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="AI generation log">
            {data.generation_logs.length === 0 ? (
              <p className="text-sm text-slate-500">No AI calls recorded yet.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-slate-500 uppercase">
                    <tr>
                      <th className="py-2 pr-4">When</th>
                      <th className="py-2 pr-4">Agent</th>
                      <th className="py-2 pr-4">Model</th>
                      <th className="py-2 pr-4">Result</th>
                      <th className="py-2 pr-4">Attempts</th>
                      <th className="py-2 pr-4">Tokens (in/out)</th>
                      <th className="py-2">Latency</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {data.generation_logs.map((l) => (
                      <tr key={l.id} className="align-top">
                        <td className="py-2 pr-4 text-xs whitespace-nowrap text-slate-500">{formatDate(l.created_at)}</td>
                        <td className="py-2 pr-4 font-medium">{l.agent}</td>
                        <td className="py-2 pr-4 text-xs">{l.model || '—'}</td>
                        <td className="py-2 pr-4">
                          <PassFail passed={l.status === 'success'} label={l.status} />
                          {l.error_message && <div className="mt-1 max-w-sm text-xs text-red-600 dark:text-red-400">{l.error_message}</div>}
                        </td>
                        <td className="py-2 pr-4 tabular-nums">{l.attempts}</td>
                        <td className="py-2 pr-4 text-xs tabular-nums">
                          {l.prompt_tokens ?? '—'} / {l.completion_tokens ?? '—'}
                        </td>
                        <td className="py-2 text-xs tabular-nums">{l.latency_ms !== null ? `${(l.latency_ms / 1000).toFixed(1)}s` : '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="Audit trail">
            {data.audit.length === 0 ? (
              <p className="text-sm text-slate-500">No events.</p>
            ) : (
              <ol className="relative space-y-4 border-l border-slate-200 pl-5 dark:border-slate-800">
                {data.audit.map((a) => (
                  <li key={a.id} className="relative">
                    <span className="absolute top-1.5 -left-[25px] h-2.5 w-2.5 rounded-full bg-brand-500 ring-4 ring-white dark:ring-slate-900" />
                    <p className="bn text-sm">
                      {a.message || a.action}
                      {a.duration_s != null && (
                        <span className="ml-2 inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 align-middle text-xs tabular-nums text-slate-600 dark:bg-slate-800 dark:text-slate-300" title="Time this step took">
                          <Timer className="h-3 w-3" />
                          {formatSeconds(a.duration_s)}
                        </span>
                      )}
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      <code className="rounded bg-slate-100 px-1 dark:bg-slate-800">{a.action}</code>
                      {a.actor_email && <> · {a.actor_email}</>} · {formatDate(a.created_at)}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </Card>
        </>
      )}
    </div>
  )
}
