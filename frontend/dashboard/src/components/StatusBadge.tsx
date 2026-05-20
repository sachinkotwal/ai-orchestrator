import type { JobStatus } from '../types/job'
import { STATUS_COLORS, STATUS_LABELS } from '../types/job'

interface Props {
  status: JobStatus | string
}

export default function StatusBadge({ status }: Props) {
  const color = STATUS_COLORS[status as JobStatus] ?? 'bg-gray-100 text-gray-700'
  const label = STATUS_LABELS[status as JobStatus] ?? status
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium ${color}`}>
      {label}
    </span>
  )
}
