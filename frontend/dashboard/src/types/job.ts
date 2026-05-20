export type JobStatus =
  | 'SUBMITTED'
  | 'VALIDATED'
  | 'QUEUED'
  | 'DISPATCHING'
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'FAILED'
  | 'CANCELLED'

export const TERMINAL_STATUSES = new Set<JobStatus>(['SUCCEEDED', 'FAILED', 'CANCELLED'])
export const ACTIVE_STATUSES   = new Set<JobStatus>(['SUBMITTED', 'VALIDATED', 'QUEUED', 'DISPATCHING', 'RUNNING'])

export interface Job {
  id: string
  name: string
  job_type: string
  priority: string
  status: JobStatus
  image_uri: string | null
  command: string | null
  args: Record<string, unknown>
  env: Record<string, string> | null
  resources: Record<string, unknown> | null
  submitted_by: string | null
  cancel_requested: boolean
  created_at: string
  queued_at: string | null
  started_at: string | null
  completed_at: string | null
}

export interface JobAttempt {
  id: string
  attempt_number: number
  status: string
  worker_id: string | null
  launcher_type: string | null
  started_at: string | null
  completed_at: string | null
  exit_code: number | null
  failure_reason: string | null
  logs_path: string | null
}

export interface JobEvent {
  id: string
  event_type: string
  message: string
  payload: Record<string, unknown> | null
  created_at: string
}

export interface JobDetail extends Job {
  attempts: JobAttempt[]
  events: JobEvent[]
}

export interface PaginatedJobsResponse {
  items: Job[]
  total: number
  limit: number
  offset: number
}

export interface MetricsSummary {
  total_jobs: number
  by_status: Record<string, number>
  queue_depth: number
  timestamp: string
}

export const STATUS_LABELS: Record<JobStatus, string> = {
  SUBMITTED:   'Submitted',
  VALIDATED:   'Validated',
  QUEUED:      'Queued',
  DISPATCHING: 'Dispatching',
  RUNNING:     'Running',
  SUCCEEDED:   'Succeeded',
  FAILED:      'Failed',
  CANCELLED:   'Cancelled',
}

export const STATUS_COLORS: Record<JobStatus, string> = {
  SUBMITTED:   'bg-gray-100 text-gray-600',
  VALIDATED:   'bg-gray-100 text-gray-700',
  QUEUED:      'bg-yellow-100 text-yellow-700',
  DISPATCHING: 'bg-blue-50 text-blue-600',
  RUNNING:     'bg-blue-100 text-blue-700',
  SUCCEEDED:   'bg-green-100 text-green-700',
  FAILED:      'bg-red-100 text-red-700',
  CANCELLED:   'bg-orange-100 text-orange-700',
}

export const PRIORITY_LABELS: Record<string, string> = {
  low:    'Low',
  normal: 'Normal',
  high:   'High',
}

export const PRIORITY_COLORS: Record<string, string> = {
  low:    'text-gray-400',
  normal: 'text-gray-600',
  high:   'text-red-600 font-semibold',
}
