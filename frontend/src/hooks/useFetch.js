import { useCallback, useEffect, useState } from 'react'

// Runs `fetcher()` whenever `deps` change (or reload() is called).
// Returns { data, loading, error, reload }.
//
// "Loading" is derived by comparing the request we want (key) with the last one that finished,
// so there is no synchronous setState inside the effect. While a newer request is in flight the
// previous data stays on screen, so tables do not flash empty.
export function useFetch(fetcher, deps) {
  const [tick, setTick] = useState(0)
  const [result, setResult] = useState({ key: null, data: null, error: null })
  const key = JSON.stringify([...deps, tick])

  useEffect(() => {
    let cancelled = false // ignore answers that arrive after the page or filters changed
    fetcher()
      .then((data) => !cancelled && setResult({ key, data, error: null }))
      .catch((error) => !cancelled && setResult({ key, data: null, error }))
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  const settled = result.key === key
  const reload = useCallback(() => setTick((t) => t + 1), [])
  return { data: result.data, error: settled ? result.error : null, loading: !settled, reload }
}
