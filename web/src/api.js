// Thin client for the PayGuard API. Every call carries the API key; the API enforces roles,
// rate limits and the audit log, so the browser is never trusted with more than its key allows.
const BASE = import.meta.env.DEV ? '/api' : ''

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status
  }
}

export async function api(key, path, { method = 'GET', body, params } = {}) {
  const url = new URL(BASE + path, window.location.origin)
  for (const [k, v] of Object.entries(params || {})) {
    if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v)
  }
  let res
  try {
    res = await fetch(url, {
      method,
      headers: { 'X-API-Key': key, ...(body ? { 'Content-Type': 'application/json' } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the PayGuard API. Is it running?')
  }
  if (!res.ok) {
    let detail = res.statusText
    try {
      const d = (await res.json()).detail
      if (typeof d === 'string') detail = d
    } catch { /* not JSON */ }
    throw new ApiError(res.status, detail)
  }
  return res.json()
}
