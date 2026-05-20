import { QueryClient } from '@tanstack/react-query'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // Data is considered fresh for 5 s; background refetch after that
      staleTime: 5_000,
      // Retry failed requests once before surfacing the error
      retry: 1,
      // Do not refetch on window focus in development (reduce noise)
      refetchOnWindowFocus: import.meta.env.PROD,
    },
  },
})
