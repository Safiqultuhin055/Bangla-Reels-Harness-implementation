import { MessageSquare, PencilLine, ShieldCheck, ThumbsDown, ThumbsUp, Wand2 } from 'lucide-react'
import { useState } from 'react'
import { Banner, Button, Card, EmptyState, ErrorBanner, Field, PassFail } from '../../components/ui'
import { useAction } from '../../hooks/useAsync'
import { useAuth } from '../../hooks/useAuth'
import { api } from '../../services/api'
import type { ApprovalOut, QAIssue, QAReport } from '../../types/api'
import { formatDate, humanize } from '../../utils/format'
import type { TabProps } from './ProjectPage'

const SEVERITY: Record<QAIssue['severity'], string> = {
  critical: 'border-red-300 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200',
  major: 'border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200',
  minor: 'border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800/50 dark:text-slate-200',
}

const DECISION: Record<ApprovalOut['decision'], { label: string; cls: string }> = {
  approved: { label: 'Approved', cls: 'text-emerald-700 dark:text-emerald-300' },
  rejected: { label: 'Rejected', cls: 'text-red-700 dark:text-red-300' },
  revision_requested: { label: 'Revision requested', cls: 'text-amber-700 dark:text-amber-300' },
}

function ScoreBar({ label, value }: { label: string; value: number }) {
  const color = value >= 7 ? 'bg-emerald-500' : value >= 5 ? 'bg-amber-500' : 'bg-red-500'
  return (
    <div>
      <div className="flex justify-between text-xs">
        <span className="text-slate-600 dark:text-slate-300">{humanize(label)}</span>
        <span className="font-semibold tabular-nums">{value}/10</span>
      </div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
        <div className={`h-full ${color}`} style={{ width: `${value * 10}%` }} />
      </div>
    </div>
  )
}

function QAReportView({ report, stale }: { report: QAReport; stale: boolean }) {
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <PassFail passed={report.passed} label={report.passed ? 'QA passed' : 'QA failed'} />
        {report.overall_score !== null && <span className="text-sm font-semibold">Overall {report.overall_score.toFixed(1)}/10</span>}
        {!report.is_safe && <span className="rounded-full bg-red-600 px-2 py-0.5 text-xs font-bold text-white">UNSAFE CONTENT</span>}
        {report.model && <span className="text-xs text-slate-500">reviewed by {report.model}</span>}
        <span className="text-xs text-slate-400">{formatDate(report.generated_at)}</span>
      </div>
      {stale && <Banner kind="warning">Content changed after this report was generated. Run QA again for an up-to-date review.</Banner>}
      {!report.llm_review_available && <Banner kind="warning">AI editorial review unavailable: {report.llm_error ?? 'unknown reason'}. Only rule-based checks ran.</Banner>}
      {report.summary && <p className="text-sm text-slate-700 dark:text-slate-200">{report.summary}</p>}

      {Object.keys(report.scores).length > 0 && (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {Object.entries(report.scores).map(([k, v]) => (
            <ScoreBar key={k} label={k} value={v} />
          ))}
        </div>
      )}

      <div>
        <h3 className="label">Checks</h3>
        <ul className="grid gap-2 sm:grid-cols-2">
          {report.checks.map((c) => (
            <li key={c.name} className="flex items-start gap-2 rounded-lg border border-slate-200 p-2.5 text-sm dark:border-slate-800">
              <PassFail passed={c.passed} label={c.passed ? 'OK' : 'Fail'} />
              <div className="min-w-0">
                <div className="font-medium">{humanize(c.name)}</div>
                <div className="text-xs break-words text-slate-500 dark:text-slate-400">{c.detail}</div>
              </div>
            </li>
          ))}
        </ul>
      </div>

      <div>
        <h3 className="label">Issues ({report.issues.length})</h3>
        {report.issues.length === 0 ? (
          <p className="text-sm text-slate-500">No issues reported.</p>
        ) : (
          <ul className="space-y-2">
            {report.issues.map((i, idx) => (
              <li key={idx} className={`rounded-lg border p-3 text-sm ${SEVERITY[i.severity]}`}>
                <div className="flex flex-wrap items-center gap-2 text-xs font-semibold uppercase">
                  <span>{i.severity}</span>
                  <span className="opacity-70">· {i.category}</span>
                  {i.scene_number && <span className="opacity-70">· scene {i.scene_number}</span>}
                  {i.source && <span className="opacity-50">· {i.source === 'llm' ? 'AI review' : 'rule'}</span>}
                </div>
                <p className="bn mt-1">{i.description}</p>
                {i.suggestion && <p className="bn mt-1 text-xs opacity-80">→ {i.suggestion}</p>}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export default function ApprovalTab({ project, reload }: TabProps) {
  const { hasRole } = useAuth()
  const editor = hasRole('editor')
  const acts = new Set(project.available_actions)
  const story = project.story
  const action = useAction()
  const [feedback, setFeedback] = useState('')
  const [target, setTarget] = useState<'story' | 'scenes'>('story')
  const [result, setResult] = useState<string | null>(null)

  const decide = async (kind: 'approve' | 'reject' | 'revise') => {
    if (kind === 'revise' && feedback.trim().length < 3) {
      action.setError('Please describe what should change (feedback is required for a revision).')
      return
    }
    if (kind === 'reject' && !window.confirm('Reject this story? The workflow ends and a new story must be generated.')) return
    const res = await action.run(kind, () =>
      kind === 'approve'
        ? api.approve(project.id, feedback)
        : kind === 'reject'
          ? api.reject(project.id, feedback)
          : api.requestRevision(project.id, feedback, target),
    )
    if (res) {
      setResult(res.message)
      setFeedback('')
      await reload()
    }
  }

  const canDecide = editor && acts.has('approve')
  // Server-computed budgets (same rule as Story QA): these scenes' voice-over cannot fit its time slot.
  const overLimit = (story?.scenes ?? []).filter((s) => s.word_count > s.word_hard_limit)

  const reopen = async () => {
    if (!window.confirm(
        'Reopen this approved story for editing? A new version is created (the approved one is kept) ' +
        'and it must be approved again before a new video is made. Unchanged images and voices are reused.',
      ))
      return
    const res = await action.run('reopen', () => api.reopen(project.id))
    if (res) {
      setResult(res.message)
      await reload()
    }
  }

  return (
    <div className="space-y-6">
      <ErrorBanner error={action.error} onClose={() => action.setError(null)} />
      {result && (
        <Banner kind="success" onClose={() => setResult(null)}>
          {result}
        </Banner>
      )}

      <Card
        title="Story QA report"
        actions={
          editor &&
          acts.has('run_qa') && (
            <Button
              variant="secondary"
              size="sm"
              icon={<Wand2 className="h-3.5 w-3.5" />}
              loading={action.busy === 'qa'}
              onClick={async () => {
                const r = await action.run('qa', () => api.runQa(project.id))
                if (r) await reload()
              }}
            >
              Run QA again
            </Button>
          )
        }
      >
        {story?.qa_report ? (
          <QAReportView report={story.qa_report} stale={story.qa_stale} />
        ) : (
          <EmptyState icon={<ShieldCheck className="h-8 w-8" />} title="No QA report yet">
            The Story QA agent checks emotion, consistency, Bangla grammar, continuity, narration timing, duplicates and safety.
          </EmptyState>
        )}
      </Card>

      <Card title="Human decision">
        {canDecide ? (
          <div className="space-y-4">
            <Banner kind="info">
              Approving starts image generation, Bangla voice synthesis, subtitles and rendering. Review the Story and Storyboard tabs
              first — nothing expensive runs until you approve.
            </Banner>
            {story && story.qa_passed === false && <Banner kind="warning">QA did not pass. You can still approve, revise, or reject.</Banner>}
            <Field label="Feedback / notes" hint="Required for a revision request; optional for approve/reject.">
              <textarea className="input bn" rows={4} maxLength={4000} value={feedback} onChange={(e) => setFeedback(e.target.value)} placeholder="কী পরিবর্তন করতে চান লিখুন… / What should change?" />
            </Field>
            <Field label="Revision target">
              <div className="flex flex-wrap gap-4 text-sm">
                <label className="flex items-center gap-2">
                  <input type="radio" name="target" checked={target === 'story'} onChange={() => setTarget('story')} className="accent-brand-600" />
                  Rewrite story (then new scenes)
                </label>
                <label className="flex items-center gap-2">
                  <input type="radio" name="target" checked={target === 'scenes'} onChange={() => setTarget('scenes')} className="accent-brand-600" />
                  Storyboard only (keep story text)
                </label>
              </div>
            </Field>
            {overLimit.length > 0 && (
              <Banner kind="warning">
                Narration is too long for its time slot in {overLimit.length === 1 ? 'scene' : 'scenes'}{' '}
                {overLimit.map((s) => `${s.scene_number} (${s.word_count} words, limit ${s.word_hard_limit})`).join(', ')}. Story QA
                fails such scenes and the video will overrun {project.duration_seconds} s (Video QA: duration_target). Shorten the
                narration in the Storyboard tab first, or approve anyway.
              </Banner>
            )}
            <div className="flex flex-wrap gap-2">
              <Button variant="success" icon={<ThumbsUp className="h-4 w-4" />} loading={action.busy === 'approve'} disabled={!!action.busy} onClick={() => void decide('approve')}>
                Approve
              </Button>
              <Button variant="secondary" icon={<MessageSquare className="h-4 w-4" />} loading={action.busy === 'revise'} disabled={!!action.busy} onClick={() => void decide('revise')}>
                Request revision
              </Button>
              <Button variant="danger" icon={<ThumbsDown className="h-4 w-4" />} loading={action.busy === 'reject'} disabled={!!action.busy} onClick={() => void decide('reject')}>
                Reject
              </Button>
            </div>
          </div>
        ) : editor && acts.has('reopen') ? (
          <div className="space-y-3">
            <p className="text-sm text-slate-500">
              The current story version is approved and locked. To change narration, subtitles or scenes (for example when Video QA
              reports the video is too long), reopen it as a new version and approve again.
            </p>
            <Button variant="secondary" icon={<PencilLine className="h-4 w-4" />} loading={action.busy === 'reopen'} disabled={!!action.busy} onClick={() => void reopen()}>
              Edit &amp; re-approve
            </Button>
          </div>
        ) : (
          <p className="text-sm text-slate-500">
            {project.status === 'awaiting_approval'
              ? 'You have read-only access.'
              : project.approved
                ? 'The current story version is approved.'
                : 'Decisions are possible when the project is awaiting approval.'}
          </p>
        )}
      </Card>

      <Card title="Approval history">
        {project.approvals.length === 0 ? (
          <p className="text-sm text-slate-500">No decisions recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-slate-500 uppercase">
                <tr>
                  <th className="py-2 pr-4">When</th>
                  <th className="py-2 pr-4">Decision</th>
                  <th className="py-2 pr-4">Version</th>
                  <th className="py-2 pr-4">By</th>
                  <th className="py-2">Feedback</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {project.approvals.map((a) => (
                  <tr key={a.id} className="align-top">
                    <td className="py-2 pr-4 text-xs whitespace-nowrap text-slate-500">{formatDate(a.created_at)}</td>
                    <td className={`py-2 pr-4 font-semibold whitespace-nowrap ${DECISION[a.decision].cls}`}>{DECISION[a.decision].label}</td>
                    <td className="py-2 pr-4">{a.story_version ? `v${a.story_version}` : '—'}</td>
                    <td className="py-2 pr-4 text-xs">{a.decided_by_email ?? '—'}</td>
                    <td className="bn py-2 whitespace-pre-line">{a.feedback || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  )
}
