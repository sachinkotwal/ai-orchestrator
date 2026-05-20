import { useHealth, useMetrics } from '../hooks/useHealth'

function StatusDot({ ok }: { ok: boolean }) {
  return (
    <span
      className={`inline-block w-3 h-3 rounded-full shrink-0 ${ok ? 'bg-green-500' : 'bg-red-500'}`}
    />
  )
}

function MetricCard({ label, value, sub }: { label: string; value: React.ReactNode; sub?: string }) {
  return (
    <div className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg p-5">
      <p className="text-xs font-medium text-gray-500 uppercase tracking-wider mb-1">{label}</p>
      <p className="text-3xl font-bold text-gray-900">{value}</p>
      {sub && <p className="text-xs text-gray-400 mt-1">{sub}</p>}
    </div>
  )
}

const STATUS_ORDER = [
  'SUBMITTED', 'VALIDATED', 'QUEUED', 'DISPATCHING', 'RUNNING',
  'SUCCEEDED', 'FAILED', 'CANCELLED',
]

const STATUS_DOT_COLORS: Record<string, string> = {
  SUBMITTED:   'bg-gray-300',
  VALIDATED:   'bg-gray-400',
  QUEUED:      'bg-yellow-400',
  DISPATCHING: 'bg-blue-300',
  RUNNING:     'bg-blue-500',
  SUCCEEDED:   'bg-green-500',
  FAILED:      'bg-red-500',
  CANCELLED:   'bg-orange-400',
}

export default function Health() {
  const { data: health, isLoading: healthLoading, error: healthError, dataUpdatedAt } = useHealth()
  const { data: metrics, isLoading: metricsLoading, error: metricsError } = useMetrics()

  const lastChecked = dataUpdatedAt ? new Date(dataUpdatedAt).toLocaleTimeString() : null
  const apiUp = Boolean(health && health.status === 'ok')

  return (
    <div>
      <h1 className="text-2xl font-semibold text-gray-900 mb-6">System Health</h1>

      {/* Service status card */}
      <section className="mb-6">
        <h2 className="text-xs font-medium text-gray-500 uppercase tracking-wider mb-3">API Service</h2>
        <div className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg p-5 max-w-sm">
          {healthLoading && <p className="text-sm text-gray-400">Checking…</p>}

          {healthError && (
            <div className="flex items-center gap-3">
              <StatusDot ok={false} />
              <div>
                <p className="text-sm font-medium text-gray-900">API Unreachable</p>
                <p className="text-xs text-gray-400 mt-0.5">Could not connect to the backend.</p>
              </div>
            </div>
          )}

          {health && (
            <div className="space-y-3">
              <div className="flex items-center gap-3">
                <StatusDot ok={apiUp} />
                <div>
                  <p className="text-sm font-semibold text-gray-900">
                    {apiUp ? 'Operational' : health.status}
                  </p>
                  <p className="text-xs text-gray-500">
                    {health.service} · v{health.version}
                  </p>
                </div>
              </div>
              {lastChecked && (
                <p className="text-xs text-gray-400">Last checked: {lastChecked}</p>
              )}
            </div>
          )}
        </div>
      </section>

      {/* Metrics summary */}
      <section>
        <h2 className="text-xs font-medium text-gray-500 uppercase tracking-wider mb-3">Metrics</h2>

        {metricsLoading && <p className="text-sm text-gray-400">Loading metrics…</p>}

        {metricsError && (
          <div className="rounded-md bg-red-50 border border-red-200 p-4 text-sm text-red-700 max-w-sm">
            Could not load metrics. Is the API running?
          </div>
        )}

        {metrics && (
          <div className="space-y-6">
            {/* Top-line cards */}
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              <MetricCard
                label="Total Jobs"
                value={metrics.total_jobs}
              />
              <MetricCard
                label="Queue Depth"
                value={metrics.queue_depth}
                sub="jobs waiting in Redis"
              />
              <MetricCard
                label="Running"
                value={metrics.by_status['RUNNING'] ?? 0}
                sub="currently executing"
              />
            </div>

            {/* By-status breakdown */}
            <div className="bg-white shadow ring-1 ring-black ring-opacity-5 rounded-lg overflow-hidden">
              <div className="px-5 py-3 border-b border-gray-100 bg-gray-50">
                <h3 className="text-sm font-semibold text-gray-700">Jobs by Status</h3>
              </div>
              <ul className="divide-y divide-gray-100">
                {STATUS_ORDER.filter((s) => (metrics.by_status[s] ?? 0) > 0 || true).map((status) => {
                  const count = metrics.by_status[status] ?? 0
                  const total = metrics.total_jobs || 1
                  const pct   = Math.round((count / total) * 100)
                  return (
                    <li key={status} className="px-5 py-3 flex items-center gap-4">
                      <span
                        className={`w-2.5 h-2.5 rounded-full shrink-0 ${STATUS_DOT_COLORS[status] ?? 'bg-gray-300'}`}
                      />
                      <span className="text-sm text-gray-700 w-28 font-mono">{status}</span>
                      <div className="flex-1 bg-gray-100 rounded-full h-1.5 overflow-hidden">
                        <div
                          className="h-1.5 rounded-full bg-brand-400 transition-all"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <span className="text-sm font-medium text-gray-900 w-8 text-right">{count}</span>
                    </li>
                  )
                })}
              </ul>
              <div className="px-5 py-2 border-t border-gray-100 text-xs text-gray-400">
                Snapshot at {metrics.timestamp ? new Date(metrics.timestamp).toLocaleString() : '—'}
                · auto-refreshes every 10 s
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  )
}
