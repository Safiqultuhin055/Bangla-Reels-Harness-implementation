import { Loader2 } from 'lucide-react'
import type { ProjectStatus } from '../types/api'
import { isRunning } from '../hooks/usePolling'

export const STATUS_META: Record<ProjectStatus, { label: string; cls: string }> = {
  draft: { label: 'Draft', cls: 'bg-slate-100 text-slate-700 ring-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:ring-slate-700' },
  generating_story: { label: 'Generating story', cls: 'bg-violet-100 text-violet-800 ring-violet-300 dark:bg-violet-950 dark:text-violet-200 dark:ring-violet-800' },
  awaiting_approval: { label: 'Awaiting approval', cls: 'bg-amber-100 text-amber-900 ring-amber-300 dark:bg-amber-950 dark:text-amber-200 dark:ring-amber-800' },
  revising: { label: 'Revising', cls: 'bg-fuchsia-100 text-fuchsia-800 ring-fuchsia-300 dark:bg-fuchsia-950 dark:text-fuchsia-200 dark:ring-fuchsia-800' },
  approved: { label: 'Approved', cls: 'bg-teal-100 text-teal-800 ring-teal-300 dark:bg-teal-950 dark:text-teal-200 dark:ring-teal-800' },
  generating_media: { label: 'Generating media', cls: 'bg-sky-100 text-sky-800 ring-sky-300 dark:bg-sky-950 dark:text-sky-200 dark:ring-sky-800' },
  media_ready: { label: 'Media ready', cls: 'bg-cyan-100 text-cyan-800 ring-cyan-300 dark:bg-cyan-950 dark:text-cyan-200 dark:ring-cyan-800' },
  rendering: { label: 'Rendering', cls: 'bg-indigo-100 text-indigo-800 ring-indigo-300 dark:bg-indigo-950 dark:text-indigo-200 dark:ring-indigo-800' },
  completed: { label: 'Completed', cls: 'bg-emerald-100 text-emerald-800 ring-emerald-300 dark:bg-emerald-950 dark:text-emerald-200 dark:ring-emerald-800' },
  rejected: { label: 'Rejected', cls: 'bg-rose-100 text-rose-800 ring-rose-300 dark:bg-rose-950 dark:text-rose-200 dark:ring-rose-800' },
  failed: { label: 'Failed', cls: 'bg-red-100 text-red-800 ring-red-300 dark:bg-red-950 dark:text-red-200 dark:ring-red-800' },
}

export const ALL_STATUSES = Object.keys(STATUS_META) as ProjectStatus[]

export function StatusBadge({ status }: { status: ProjectStatus }) {
  const meta = STATUS_META[status] ?? { label: status, cls: 'bg-slate-100 text-slate-700 ring-slate-300' }
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap ring-1 ring-inset ${meta.cls}`}>
      {isRunning(status) && <Loader2 className="h-3 w-3 animate-spin" />}
      {meta.label}
    </span>
  )
}
