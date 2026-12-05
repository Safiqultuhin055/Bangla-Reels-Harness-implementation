import { useEffect, useRef } from 'react'
import { api } from '../services/api'
import type { ProjectStatus, ProjectStatusOut } from '../types/api'

/** Statuses during which a background job is running and the UI should poll. */
export const RUNNING_STATUSES: ProjectStatus[] = ['generating_story', 'revising', 'approved', 'generating_media', 'rendering']

export function isRunning(status: ProjectStatus | undefined | null): boolean {
  return !!status && RUNNING_STATUSES.includes(status)
}

/**
 * Polls GET /projects/{id}/status every `intervalMs` while the project is running.
 * `onTick` receives every status payload (for live progress); `onStatusChange` fires when
 * the status value changes so the caller can refetch the full detail.
 */
export function useProjectPolling(
  projectId: string | undefined,
  status: ProjectStatus | undefined,
  onTick: (s: ProjectStatusOut) => void,
  onStatusChange: () => void,
  intervalMs = 2500,
): void {
  const tickRef = useRef(onTick)
  const changeRef = useRef(onStatusChange)
  tickRef.current = onTick
  changeRef.current = onStatusChange

  useEffect(() => {
    if (!projectId || !isRunning(status)) return
    let cancelled = false
    let timer: number | undefined
    const last = status

    const poll = async () => {
      try {
        const s = await api.projectStatus(projectId)
        if (cancelled) return
        tickRef.current(s)
        if (s.status !== last) {
          changeRef.current()
          return // effect re-runs with the new status
        }
      } catch {
        /* transient error - keep polling */
      }
      if (!cancelled) timer = window.setTimeout(poll, intervalMs)
    }
    timer = window.setTimeout(poll, intervalMs)
    return () => {
      cancelled = true
      if (timer) window.clearTimeout(timer)
    }
  }, [projectId, status, intervalMs])
}
