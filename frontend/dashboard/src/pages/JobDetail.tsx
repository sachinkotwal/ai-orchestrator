import { Link, useParams } from 'react-router-dom'
import StatusBadge from '../components/StatusBadge'
import { useCancelJob, useJob, useRetryJob } from '../hooks/useJobs'
import { ACTIVE_STATUSES, PRIORITY_COLORS, PRIORITY_LABELS, TERMINAL_STATUSES } from '../types/job'
import type { JobAttempt, JobEvent } from '../types/job'

function fmt(dt: string | null | undefined): string {
  if (!dt) return '—'
  return new Date(dt).toLocaleString()
}

function MetaRow({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="px-4 py-3 sm:grid sm:grid-cols-3 sm:gap-4 border-b border-gray-100 last:border-0">
      <dt className="text-sm font-medium text-gray-500">{label}</dt>
      <dd className="mt-1 text-sm text-gray-900 sm:col-span-2 sm:mt-0 font-mono break-all">
        {value ?? '—'}
      </dd>
    </div>
  )
}

function AttemptsSection({ attempts }: { attempts: JobAttempt[] }) {
  if (attempts.length === 0) {
    return (
      <div className="text-sm text-gray-400 py-4 text-center">No attempts recorded yet.</div>
    )
  }
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full divide-y divide-gray-100 text-sm">
        <thead className="bg-gray-50">
          <tr>
            {['#', 'Status', 'Worker ID', 'Launcher', 'Started', 'Completed', 'Exit', 'Failure'].map((h) => (
              <th key={h} className="px-4 py-2 text-left text-xs font-medium text-gray-500 uppercase tracking-wider whitespace-nowrap">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100 bg-white">
          {attempts.map((a) => (
            <tr key={a.id}>
              <td className="px-4 py-2 font-mono text-gray-500">{a.attempt_number}</td>
              <td className="px-4 py-2">
                <StatusBadge status={a.status} />
              </td>
              <td className="px-4 py-2 font-mono text-xs text-gray-500 truncate max-w-[120px]">
                {a.worker_id ?? '—'}
              </td>
              <td className="px-4 py-2 text-gray-500">{a.launcher_type ?? '—'}</td>
              <td className="px-4 py-2 text-gray-500 whitespace-nowrap">{fmt(a.started_at)}</td>
              <td className="px-4 py-2 text-gray-500 whitespace-nowrap">{fmt(a.completed_at)}</td>
              <td className="px-4 py-2 font-mono text-gray-500">{a.exit_code ?? '—'}</td>
              <td className="px-4 py-2 text-red-500 text-xs max-w-[200px] truncate">
                {a.failure_reason ?? '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const EVENT_COLORS: Record<string, string> = {
  STATUS_CHANGED: 'bg-brand-100 text-brand-700',
  HEARTBEAT:      'bg-gray-100 text-gray-600',
  ERROR:          'bg-red-100 text-red-700',
  CANCEL_REQUESTED: 'bg-orange-100 text-orange-700',
}

function EventTimeline({ events }: { events: JobEvent[] }) {
  if (events.length === 0) {
    return <div className="text-sm text-gray-400 py-4 text-center">No events yet.</div>
  }
  return (
    <ol className="space-y-0">
      {events.map((ev, idx) => (
        <li key={ev.id} className="flex gap-4 pb-4 last:pb-0">
          <div className="flex flex-col items-center">
            <div className="w-2.5 h-2.5 rounded-full bg-brand-400 mt-1 shrink-0" />
            {idx < events.length - 1 && (
              <div className="w-px flex-1 bg-gray-200 mt-1" />
            )}
          </div>
          <div className="flex-1 min-w-0 pb-0">
            <div className="flex items-center gap-2 flex-wrap">
              <span
                className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-mono font-medium ${EVENT_COLORS[ev.event_type] ?? 'bg-gray-100 text-gray-600'}`}
              >
                {ev.event_type}
              </span>
              <span className="text-xs text-gray-400">{fmt(ev.created_at)}</span>
            </div>
            <p className="text-sm text-gray-700 mt-0.5">{ev.message}</p>
            {ev.payload && Object.keys(ev.payload).length > 0 && (
              <pre className="mt-1 text-xs text-gray-400 bg-gray-50 rounded px-2 py-1 overflow-x-auto">
                {JSON.stringify(ev.payload, null, 2)}
              </pre>
            )}
          </div>
        </li>
      ))}
    </ol>
  )
}

export default function JobDetail() {
  const { jobId } = useParams<{ jobId: string }>()
  const { data: job, isLoading, error } = useJob(jobId)
  const cancelMutation  = useCancelJob()
  const retryMutation   = useRetryJob()

  if (isLoading) {
    return <p className="text-gray-400 text-sm py-8 text-center">Loading…</p>
  }

  if (error || !job) {
    return (
      <div className="rounded-md bg-red-50 border border-red-200 p-4 text-sm text-red-700">
        Job not found or API unavailable.{' '}
        <Link to="/jobs" className="underline">Back to jobs</Link>
      </div>
    )
  }

  const isActive   = ACTIVE_STATUSES.has(job.status)
  const isTerminal = TERMINAL_STATUSES.has(job.status)
  const canCancel  = isActive && !job.cancel_requested
  const canRetry   = job.status === 'FAILED' || job.status === 'CANCELLED'

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link to="/jobs" className="text-sm text-brand-600 hover:underline">
        ← Back to jobs
      </Link>

      {/* Header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold text-gray-900">{job.name}</h1>
          <StatusBadge status={job.status} />
          {job.cancel_requested && job.status === 'RUNNING' && (
            <span className="text-xs text-orange-500 font-medium">cancelling…</span>
          )}
        </div>

        {/* Action buttons */}
        <div className="flex gap-2">
          {canCancel && (
            <button
              onClick={() => cancelMutation.mutate(job.id)}
              disabled={cancelMutation.isPending}
              className="px-3 py-1.5 text-sm font-medium text-white bg-red-500 hover:bg-red-600 rounded-md disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {cancelMutation.isPending ? 'Cancelling…' : 'Cancel'}
            </button>
          )}
          {canRetry && (
            <button
              onClick={() => retryMutation.mutate(job.id)}
              disabled={retryMutation.isPending}
              className="px-3 py-1.5 text-sm font-medium text-white bg-brand-600 hover:bg-brand-700 rounded-md disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {retryMutation.isPending ? 'Retrying…' : 'Retry'}
            </button>
          )}
        </div>
      </div>

      {(cancelMutation.error || retryMutation.error) && (
        <div className="rounded-md bg-red-50 border border-red-200 p-3 text-sm text-red-700">
          {cancelMutation.error
            ? `Cancel failed: ${(cancelMutation.error as Error).message}`
            : `Retry failed: ${(retryMutation.error as Error).message}`}
        </div>
      )}

      {/* Metadata */}
      <section className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
          <h2 className="text-sm font-semibold text-gray-700">Details</h2>
        </div>
        <dl>
          <MetaRow label="Job ID"      value={job.id} />
          <MetaRow label="Type"        value={job.job_type} />
          <MetaRow label="Priority"    value={
            <span className={PRIORITY_COLORS[job.priority]}>
              {PRIORITY_LABELS[job.priority] ?? job.priority}
            </span>
          } />
          <MetaRow label="Image"       value={job.image_uri} />
          <MetaRow label="Command"     value={job.command} />
          <MetaRow label="Submitted by" value={job.submitted_by} />
          <MetaRow label="Created"     value={fmt(job.created_at)} />
          <MetaRow label="Queued"      value={fmt(job.queued_at)} />
          <MetaRow label="Started"     value={fmt(job.started_at)} />
          <MetaRow label="Completed"   value={fmt(job.completed_at)} />
          {!isTerminal && (
            <div className="px-4 py-2 text-xs text-gray-400 border-t border-gray-100">
              Auto-refreshing every 3 s
            </div>
          )}
        </dl>
      </section>

      {/* Args */}
      {job.args && Object.keys(job.args).length > 0 && (
        <section className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
            <h2 className="text-sm font-semibold text-gray-700">Args</h2>
          </div>
          <pre className="px-4 py-3 text-xs text-gray-700 overflow-x-auto">
            {JSON.stringify(job.args, null, 2)}
          </pre>
        </section>
      )}

      {/* Env vars */}
      {job.env && Object.keys(job.env).length > 0 && (
        <section className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
          <div className="px-4 py-3 border-b border-gray-100 bg-gray-50">
            <h2 className="text-sm font-semibold text-gray-700">Environment</h2>
          </div>
          <dl className="divide-y divide-gray-100">
            {Object.entries(job.env).map(([k, v]) => (
              <div key={k} className="px-4 py-2 sm:grid sm:grid-cols-3 sm:gap-4">
                <dt className="text-xs font-mono text-gray-500">{k}</dt>
                <dd className="text-xs font-mono text-gray-900 sm:col-span-2 break-all">{v}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}

      {/* Attempts */}
      <section className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-100 bg-gray-50 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-gray-700">Attempts</h2>
          <span className="text-xs text-gray-400">{job.attempts.length} total</span>
        </div>
        <AttemptsSection attempts={job.attempts} />
      </section>

      {/* Events timeline */}
      <section className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
        <div className="px-4 py-3 border-b border-gray-100 bg-gray-50 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-gray-700">Events</h2>
          <span className="text-xs text-gray-400">{job.events.length} total</span>
        </div>
        <div className="px-4 py-4">
          <EventTimeline events={job.events} />
        </div>
      </section>
    </div>
  )
}
