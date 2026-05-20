import { useNavigate } from 'react-router-dom'
import StatusBadge from '../components/StatusBadge'
import { useJobs } from '../hooks/useJobs'
import { PRIORITY_COLORS, PRIORITY_LABELS } from '../types/job'

function fmt(dt: string | null | undefined): string {
  if (!dt) return '—'
  return new Date(dt).toLocaleString()
}

function shortId(id: string): string {
  return id.slice(0, 8)
}

const COLUMNS = [
  'Job ID', 'Name', 'Type', 'Status', 'Priority', 'Created', 'Started', 'Completed',
]

export default function Jobs() {
  const navigate = useNavigate()
  const { data, isLoading, error, dataUpdatedAt } = useJobs()
  const jobs = data?.items ?? []
  const lastRefresh = dataUpdatedAt ? new Date(dataUpdatedAt).toLocaleTimeString() : null

  return (
    <div>
      <div className="flex items-center justify-between mb-6">
        <div>
          <h1 className="text-2xl font-semibold text-gray-900">Jobs</h1>
          {data && (
            <p className="text-sm text-gray-400 mt-0.5">
              {data.total} job{data.total !== 1 ? 's' : ''}
              {lastRefresh && <span> · refreshed {lastRefresh}</span>}
            </p>
          )}
        </div>
        <button
          disabled
          className="px-4 py-2 text-sm font-medium text-white bg-brand-600 rounded-md opacity-50 cursor-not-allowed"
          title="Submit jobs via the API — POST /api/v1/jobs"
        >
          New Job
        </button>
      </div>

      {isLoading && (
        <p className="text-gray-400 text-sm py-8 text-center">Loading jobs…</p>
      )}

      {error && (
        <div className="rounded-md bg-red-50 border border-red-200 p-4 text-sm text-red-700">
          Failed to load jobs. Is the API running?
        </div>
      )}

      {!isLoading && !error && jobs.length === 0 && (
        <div className="text-center py-20 text-gray-400 border border-dashed border-gray-200 rounded-lg">
          <p className="text-lg font-medium">No jobs yet</p>
          <p className="text-sm mt-1">Submit jobs via the API to see them here.</p>
          <code className="text-xs text-gray-500 mt-3 block">POST /api/v1/jobs</code>
        </div>
      )}

      {jobs.length > 0 && (
        <div className="overflow-x-auto shadow ring-1 ring-black ring-opacity-5 rounded-lg">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50">
              <tr>
                {COLUMNS.map((h) => (
                  <th
                    key={h}
                    className="px-4 py-3 text-left text-xs font-medium text-gray-500 uppercase tracking-wider whitespace-nowrap"
                  >
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-100">
              {jobs.map((job) => (
                <tr
                  key={job.id}
                  onClick={() => navigate(`/jobs/${job.id}`)}
                  className="hover:bg-gray-50 transition-colors cursor-pointer"
                >
                  <td className="px-4 py-3 text-xs font-mono text-gray-400 whitespace-nowrap">
                    {shortId(job.id)}
                  </td>
                  <td className="px-4 py-3 text-sm font-medium text-brand-600 whitespace-nowrap">
                    {job.name}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-600 font-mono whitespace-nowrap">
                    {job.job_type}
                  </td>
                  <td className="px-4 py-3 whitespace-nowrap">
                    <StatusBadge status={job.status} />
                    {job.cancel_requested && job.status === 'RUNNING' && (
                      <span className="ml-1 text-xs text-orange-500">(cancelling)</span>
                    )}
                  </td>
                  <td className={`px-4 py-3 text-sm whitespace-nowrap ${PRIORITY_COLORS[job.priority] ?? ''}`}>
                    {PRIORITY_LABELS[job.priority] ?? job.priority}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500 whitespace-nowrap">
                    {fmt(job.created_at)}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500 whitespace-nowrap">
                    {fmt(job.started_at)}
                  </td>
                  <td className="px-4 py-3 text-sm text-gray-500 whitespace-nowrap">
                    {fmt(job.completed_at)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
