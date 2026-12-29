import { api } from '../api/client'
import type { SweepDetailOut, SweepJobOut, SweepRequest } from '../api/schema'
import { useJob, type JobApi, type JobState } from './useJob'

export type SweepState = JobState<SweepJobOut, SweepDetailOut>

const SWEEP: JobApi<SweepRequest, SweepJobOut, SweepDetailOut> = {
  start: (request) => api.startSweep(request),
  job: (id) => api.sweepJob(id),
  result: (id) => api.sweep(id),
  wsPath: '/api/ws/sweeps/',
  resultKey: 'sweep_id',
  label: 'svepet',
}

/** Startar ett svep och följer förloppet (se useJob). */
export function useSweepJob() {
  return useJob(SWEEP)
}
