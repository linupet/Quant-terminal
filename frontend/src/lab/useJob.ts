import { useCallback, useEffect, useRef, useState } from 'react'

/** Ett jobb i backend: svep eller walk-forward (samma kö och samma förlopp). */
export type JobOut = {
  id: string
  status: string
  done: number
  total: number
  error?: string | null
}

export type JobState<J, R> =
  | { phase: 'idle' }
  | { phase: 'running'; job: J }
  | { phase: 'done'; result: R }
  | { phase: 'failed'; error: unknown }

export type JobApi<Req, J extends JobOut, R> = {
  start: (request: Req) => Promise<J>
  job: (id: string) => Promise<J>
  result: (id: string) => Promise<R>
  /** Sökväg för förloppet, till exempel /api/ws/sweeps/. */
  wsPath: string
  /** Fältet med resultatets id i jobbet och i WebSocket-meddelandet "done". */
  resultKey: keyof J & string
  label: string
}

const POLL_MS = 1000

function wsUrl(path: string, jobId: string): string {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${location.host}${path}${jobId}`
}

/**
 * Startar ett jobb och följer förloppet över WebSocket. Om WebSocket inte går att öppna
 * (till exempel bakom en proxy utan stöd) frågas servern i stället en gång per sekund.
 */
export function useJob<Req, J extends JobOut, R>(spec: JobApi<Req, J, R>) {
  const [state, setState] = useState<JobState<J, R>>({ phase: 'idle' })
  const socket = useRef<WebSocket | null>(null)
  const timer = useRef<ReturnType<typeof setInterval> | undefined>(undefined)
  const alive = useRef(true)
  // Specifikationen är en konstant per jobbtyp (svep, walk-forward) och byts inte.
  const api = useRef(spec)

  const stop = useCallback(() => {
    socket.current?.close()
    socket.current = null
    clearInterval(timer.current)
  }, [])

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
      stop()
    }
  }, [stop])

  const finish = useCallback(
    async (resultId: string) => {
      stop()
      try {
        const result = await api.current.result(resultId)
        if (alive.current) setState({ phase: 'done', result })
      } catch (error) {
        if (alive.current) setState({ phase: 'failed', error })
      }
    },
    [stop],
  )

  const poll = useCallback(
    (jobId: string) => {
      clearInterval(timer.current)
      timer.current = setInterval(() => {
        void api.current
          .job(jobId)
          .then((job) => {
            if (!alive.current) return
            const resultId = job[api.current.resultKey] as unknown
            if (job.status === 'done' && typeof resultId === 'string') void finish(resultId)
            else if (job.status === 'failed') {
              stop()
              const message = job.error ?? `${api.current.label} misslyckades`
              setState({ phase: 'failed', error: new Error(message) })
            } else setState({ phase: 'running', job })
          })
          .catch((error: unknown) => {
            stop()
            if (alive.current) setState({ phase: 'failed', error })
          })
      }, POLL_MS)
    },
    [finish, stop],
  )

  const start = useCallback(
    async (request: Req) => {
      stop()
      let job: J
      try {
        job = await api.current.start(request)
      } catch (error) {
        setState({ phase: 'failed', error })
        return
      }
      setState({ phase: 'running', job })
      let ended = false
      try {
        const ws = new WebSocket(wsUrl(api.current.wsPath, job.id))
        socket.current = ws
        ws.onmessage = (event) => {
          const msg = JSON.parse(String(event.data)) as Record<string, unknown> & { type: string }
          if (!alive.current) return
          if (msg.type === 'progress') setState({ phase: 'running', job: msg as unknown as J })
          else if (msg.type === 'done') {
            ended = true
            void finish(String(msg[api.current.resultKey]))
          } else {
            ended = true
            stop()
            setState({ phase: 'failed', error: new Error(String(msg.message)) })
          }
        }
        ws.onerror = () => {
          if (!ended) poll(job.id)
        }
        ws.onclose = () => {
          if (!ended && alive.current) poll(job.id) // anslutningen bröts: fortsätt med att fråga
        }
      } catch {
        poll(job.id)
      }
    },
    [finish, poll, stop],
  )

  const show = useCallback((result: R) => setState({ phase: 'done', result }), [])

  return { state, start, show }
}
