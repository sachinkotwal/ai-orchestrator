import { apiFetch } from './client'
import type { Job, JobDetail, MetricsSummary, PaginatedJobsResponse } from '../types/job'

const BASE = '/api/v1'

export interface ListJobsParams {
  status?: string
  job_type?: string
  limit?: number
  offset?: number
}

export const getJobs = (params?: ListJobsParams): Promise<PaginatedJobsResponse> => {
  const q = new URLSearchParams()
  if (params?.status)   q.set('status',   params.status)
  if (params?.job_type) q.set('job_type', params.job_type)
  if (params?.limit != null)   q.set('limit',    String(params.limit))
  if (params?.offset != null)  q.set('offset',   String(params.offset))
  const qs = q.toString()
  return apiFetch<PaginatedJobsResponse>(`${BASE}/jobs${qs ? `?${qs}` : ''}`)
}

export const getJob = (jobId: string): Promise<JobDetail> =>
  apiFetch<JobDetail>(`${BASE}/jobs/${jobId}`)

export const cancelJob = (jobId: string): Promise<Job> =>
  apiFetch<Job>(`${BASE}/jobs/${jobId}/cancel`, { method: 'POST' })

export const retryJob = (jobId: string): Promise<Job> =>
  apiFetch<Job>(`${BASE}/jobs/${jobId}/retry`, { method: 'POST' })

export const getMetrics = (): Promise<MetricsSummary> =>
  apiFetch<MetricsSummary>('/metrics/summary')

export interface HealthStatus {
  status: string
  service: string
  version: string
}

export const getHealth = (): Promise<HealthStatus> =>
  apiFetch<HealthStatus>('/health')
