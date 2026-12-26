import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { SweepDetailOut, SweepJobOut, SweepRequest } from '../api/schema'

export type SweepState =
  | { phase: 'idle' }
  | { phase: 'running'; job: SweepJobOut }
  | { phase: 'done'; result: SweepDetailOut }
  | { phase: 'failed'; error: unknown }

type Message =
  | ({ type: 'progress' } & SweepJobOut)
  | { type: 'done'; sweep_id: string }
  | { type: 'error'; message: string }

const POLL_MS = 1000

function wsUrl(jobId: string): string {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${location.host}/api/ws/sweeps/${jobId}`
}

/**
 * Startar ett svep och följer förloppet över WebSocket. Om WebSocket inte går att öppna
 * (till exempel bakom en proxy utan stöd) frågas servern i stället en gång per sekund.
 */
export function useSweepJob() {
  const [state, setState] = useState<SweepState>({ phase: 'idle' })
  const socket = useRef<WebSocket | null>(null)
  const timer = useRef<ReturnType<typeof setInterval> | undefined>(undefined)
  const alive = useRef(true)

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
    async (sweepId: string) => {
      stop()
      try {
        const result = await api.sweep(sweepId)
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
        void api
          .sweepJob(jobId)
          .then((job) => {
            if (!alive.current) return
            if (job.status === 'done' && job.sweep_id) void finish(job.sweep_id)
            else if (job.status === 'failed') {
              stop()
              setState({ phase: 'failed', error: new Error(job.error ?? 'svepet misslyckades') })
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
    async (request: SweepRequest) => {
      stop()
      let job: SweepJobOut
      try {
        job = await api.startSweep(request)
      } catch (error) {
        setState({ phase: 'failed', error })
        return
      }
      setState({ phase: 'running', job })
      let ended = false
      try {
        const ws = new WebSocket(wsUrl(job.id))
        socket.current = ws
        ws.onmessage = (event) => {
          const msg = JSON.parse(String(event.data)) as Message
          if (!alive.current) return
          if (msg.type === 'progress') setState({ phase: 'running', job: msg })
          else if (msg.type === 'done') {
            ended = true
            void finish(msg.sweep_id)
          } else {
            ended = true
            stop()
            setState({ phase: 'failed', error: new Error(msg.message) })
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

  const show = useCallback((result: SweepDetailOut) => setState({ phase: 'done', result }), [])

  return { state, start, show }
}
