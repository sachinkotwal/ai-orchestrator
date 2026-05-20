import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { cancelJob, getJob, getJobs, retryJob } from '../api/jobs'
import type { ListJobsParams } from '../api/jobs'
import { TERMINAL_STATUSES } from '../types/job'

export function useJobs(params?: ListJobsParams) {
  return useQuery({
    queryKey: ['jobs', params ?? {}],
    queryFn: () => getJobs(params),
    refetchInterval: 7_000,
  })
}

export function useJob(jobId: string | undefined) {
  return useQuery({
    queryKey: ['job', jobId],
    queryFn: () => getJob(jobId!),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const data = query.state.data
      if (data && TERMINAL_STATUSES.has(data.status)) return false
      return 3_000
    },
  })
}

export function useCancelJob() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (jobId: string) => cancelJob(jobId),
    onSuccess: (_data, jobId) => {
      qc.invalidateQueries({ queryKey: ['jobs'] })
      qc.invalidateQueries({ queryKey: ['job', jobId] })
    },
  })
}

export function useRetryJob() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (jobId: string) => retryJob(jobId),
    onSuccess: (_data, jobId) => {
      qc.invalidateQueries({ queryKey: ['jobs'] })
      qc.invalidateQueries({ queryKey: ['job', jobId] })
    },
  })
}
