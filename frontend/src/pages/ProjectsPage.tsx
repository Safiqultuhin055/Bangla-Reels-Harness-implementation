import { ChevronLeft, ChevronRight, Copy, FolderOpen, PlusCircle, Search } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ALL_STATUSES, STATUS_META, StatusBadge } from '../components/StatusBadge'
import { Button, ButtonLink, Card, EmptyState, ErrorBanner, ProgressBar, Skeleton } from '../components/ui'
import { useAction, useAsync } from '../hooks/useAsync'
import { useAuth } from '../hooks/useAuth'
import { isRunning } from '../hooks/usePolling'
import { api } from '../services/api'
import { formatDate } from '../utils/format'

const PAGE_SIZE = 15

export default function ProjectsPage() {
  const navigate = useNavigate()
  const { hasRole } = useAuth()
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? ''
  const q = params.get('q') ?? ''
  const page = Math.max(1, Number(params.get('page') ?? 1) || 1)
  const [search, setSearch] = useState(q)
  const { data, error, loading } = useAsync(() => api.listProjects({ status, q, page, page_size: PAGE_SIZE }), [status, q, page])
  const action = useAction()

  useEffect(() => setSearch(q), [q])

  const update = (next: Record<string, string>) => {
    const merged = new URLSearchParams(params)
    for (const [k, v] of Object.entries(next)) {
      if (v) merged.set(k, v)
      else merged.delete(k)
    }
    setParams(merged)
  }

  const duplicate = async (id: string) => {
    const copy = await action.run(`dup-${id}`, () => api.duplicateProject(id, true))
    if (copy) navigate(`/projects/${copy.id}`)
  }

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold">Projects</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">All reels, newest activity first</p>
        </div>
        {hasRole('editor') && (
          <ButtonLink to="/projects/new" icon={<PlusCircle className="h-4 w-4" />}>
            New Reel
          </ButtonLink>
        )}
      </div>

      <Card>
        <div className="flex flex-col gap-3 sm:flex-row">
          <form
            className="relative flex-1"
            onSubmit={(e) => {
              e.preventDefault()
              update({ q: search.trim(), page: '' })
            }}
          >
            <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
            <input className="input bn pl-9" placeholder="Search title or topic…" value={search} onChange={(e) => setSearch(e.target.value)} />
          </form>
          <select className="input sm:w-56" value={status} onChange={(e) => update({ status: e.target.value, page: '' })} aria-label="Filter by status">
            <option value="">All statuses</option>
            {ALL_STATUSES.map((s) => (
              <option key={s} value={s}>
                {STATUS_META[s].label}
              </option>
            ))}
          </select>
        </div>
      </Card>

      <ErrorBanner error={error ?? action.error} onClose={action.error ? () => action.setError(null) : undefined} />

      {loading && !data ? (
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : data && data.items.length === 0 ? (
        <EmptyState icon={<FolderOpen className="h-10 w-10" />} title="No projects found">
          {status || q ? 'Try clearing the filters.' : 'Create your first emotional Bangla reel.'}
        </EmptyState>
      ) : (
        data && (
          <div className="card overflow-hidden">
            {/* table on md+, cards on mobile */}
            <table className="hidden w-full text-sm md:table">
              <thead className="bg-slate-50 text-left text-xs font-semibold tracking-wide text-slate-500 uppercase dark:bg-slate-900/60 dark:text-slate-400">
                <tr>
                  <th className="px-5 py-3">Project</th>
                  <th className="px-5 py-3">Status</th>
                  <th className="px-5 py-3">Duration</th>
                  <th className="px-5 py-3">Updated</th>
                  <th className="px-5 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {data.items.map((p) => (
                  <tr key={p.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/40">
                    <td className="max-w-md px-5 py-3">
                      <Link to={`/projects/${p.id}`} className="bn font-semibold text-slate-900 hover:text-brand-600 dark:text-white">
                        {p.title}
                      </Link>
                      {p.story_title && p.story_title !== p.title && <div className="bn truncate text-xs text-slate-500">গল্প: {p.story_title}</div>}
                      <div className="bn truncate text-xs text-slate-500 dark:text-slate-400">{p.topic}</div>
                    </td>
                    <td className="px-5 py-3">
                      <StatusBadge status={p.status} />
                      {isRunning(p.status) && (
                        <div className="mt-2 w-32">
                          <ProgressBar value={p.progress} />
                        </div>
                      )}
                    </td>
                    <td className="px-5 py-3 tabular-nums">{p.duration_seconds}s</td>
                    <td className="px-5 py-3 text-xs text-slate-500 dark:text-slate-400">
                      {formatDate(p.updated_at)}
                      {p.owner_email && <div>{p.owner_email}</div>}
                    </td>
                    <td className="px-5 py-3 text-right whitespace-nowrap">
                      <ButtonLink to={`/projects/${p.id}`} variant="secondary" size="sm">
                        Open
                      </ButtonLink>{' '}
                      {hasRole('editor') && (
                        <Button variant="ghost" size="sm" icon={<Copy className="h-3.5 w-3.5" />} loading={action.busy === `dup-${p.id}`} onClick={() => void duplicate(p.id)}>
                          Duplicate
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="divide-y divide-slate-100 md:hidden dark:divide-slate-800">
              {data.items.map((p) => (
                <li key={p.id} className="space-y-2 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <Link to={`/projects/${p.id}`} className="bn font-semibold">
                      {p.title}
                    </Link>
                    <StatusBadge status={p.status} />
                  </div>
                  <p className="bn line-clamp-2 text-xs text-slate-500">{p.topic}</p>
                  {isRunning(p.status) && <ProgressBar value={p.progress} />}
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>
                      {p.duration_seconds}s · {formatDate(p.updated_at)}
                    </span>
                    {hasRole('editor') && (
                      <Button variant="ghost" size="sm" icon={<Copy className="h-3.5 w-3.5" />} loading={action.busy === `dup-${p.id}`} onClick={() => void duplicate(p.id)}>
                        Duplicate
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
            <div className="flex items-center justify-between border-t border-slate-100 px-5 py-3 text-sm dark:border-slate-800">
              <span className="text-slate-500">
                {data.total} project{data.total === 1 ? '' : 's'} · page {page} of {totalPages}
              </span>
              <div className="flex gap-2">
                <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => update({ page: String(page - 1) })} icon={<ChevronLeft className="h-4 w-4" />}>
                  Prev
                </Button>
                <Button variant="secondary" size="sm" disabled={page >= totalPages} onClick={() => update({ page: String(page + 1) })}>
                  Next <ChevronRight className="h-4 w-4" />
                </Button>
              </div>
            </div>
          </div>
        )
      )}
    </div>
  )
}
