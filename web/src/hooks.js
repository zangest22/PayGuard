import { useCallback, useEffect, useState } from 'react'
import { api } from './api'

// Load data from the API; re-runs when `deps` change. `reload()` refetches.
export function useApi(key, path, params, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  const reload = useCallback(() => setTick((t) => t + 1), [])

  useEffect(() => {
    let alive = true
    setState((s) => ({ ...s, loading: true }))
    api(key, path, { params })
      .then((data) => alive && setState({ data, error: null, loading: false }))
      .catch((error) => alive && setState((s) => ({ data: s.data, error, loading: false })))
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, path, tick, ...deps])

  return { ...state, reload }
}

// A revoked or expired key mid-session sends the user back to sign-in.
export function useAuthGuard(error, onAuthError) {
  useEffect(() => { if (error?.status === 401) onAuthError() }, [error, onAuthError])
}
