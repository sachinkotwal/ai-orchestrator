import { useQuery } from '@tanstack/react-query'
import { getHealth, getMetrics } from '../api/jobs'

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: getHealth,
    refetchInterval: 10_000,
  })
}

export function useMetrics() {
  return useQuery({
    queryKey: ['metrics'],
    queryFn: getMetrics,
    refetchInterval: 10_000,
  })
}
