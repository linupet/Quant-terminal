import { useCallback, useEffect, useRef, useState } from 'react'

export type PollState<T> = {
  data: T | undefined
  error: Error | undefined
  loading: boolean
  updatedAt: Date | undefined
  refresh: () => void
}

/**
 * Hämtar data direkt och sedan var `intervalMs` millisekund. Hämtningen pausas när fliken
 * är dold och görs om när den syns igen. Senaste lyckade data behålls vid fel.
 */
export function usePolling<T>(fetcher: () => Promise<T>, intervalMs: number): PollState<T> {
  const [data, setData] = useState<T>()
  const [error, setError] = useState<Error>()
  const [loading, setLoading] = useState(true)
  const [updatedAt, setUpdatedAt] = useState<Date>()
  const fetcherRef = useRef(fetcher)
  useEffect(() => {
    fetcherRef.current = fetcher
  }, [fetcher])
  const alive = useRef(true)

  const load = useCallback(async () => {
    try {
      const value = await fetcherRef.current()
      if (!alive.current) return
      setData(value)
      setError(undefined)
      setUpdatedAt(new Date())
    } catch (e) {
      if (!alive.current) return
      setError(e instanceof Error ? e : new Error(String(e)))
    } finally {
      if (alive.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    alive.current = true
    void load()
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') void load()
    }, intervalMs)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void load()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      alive.current = false
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [load, intervalMs])

  return { data, error, loading, updatedAt, refresh: () => void load() }
}
