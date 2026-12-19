// Single place that talks to the backend. Every page uses `api`, never fetch() directly.
// That keeps token handling, error formatting, and 401 (expired session) handling consistent.

const TOKEN_KEY = 'servicedesk.token'

// The token lives in localStorage so the session survives a page refresh or browser restart.
// Trade-off: any XSS bug could read it. React escapes output by default and we render no raw
// HTML, and the token expires after the backend's ACCESS_TOKEN_MINUTES.
export const tokenStore = {
  key: TOKEN_KEY,
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
}

let unauthorizedHandler = () => {}
export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn
}

export class ApiError extends Error {
  constructor(status, message) {
    super(message)
    this.status = status // 0 = could not reach the server at all
  }
}

// FastAPI returns `detail` as a string for our own errors and as a list for validation errors.
function messageFrom(detail, status) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail
      .map((d) => (d.msg ? d.msg.replace(/^Value error, /, '') : 'Invalid input'))
      .join('; ')
  }
  return `Request failed (HTTP ${status})`
}

async function request(path, { method = 'GET', json, form, params, auth = true } = {}) {
  const headers = {}
  const token = tokenStore.get()
  if (auth && token) headers.Authorization = `Bearer ${token}`

  let body
  if (json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(json)
  } else if (form) {
    body = new URLSearchParams(form) // the login endpoint expects form encoding
  }

  const cleaned = Object.entries(params ?? {}).filter(([, v]) => v !== '' && v != null)
  const query = cleaned.length ? `?${new URLSearchParams(cleaned)}` : ''

  let response
  try {
    response = await fetch(`/api${path}${query}`, { method, headers, body })
  } catch {
    throw new ApiError(0, 'Cannot reach the server. Check that the backend is running.')
  }

  // A 401 while we hold a token means it expired or was revoked: sign the user out.
  // (A 401 from the login form itself has auth:false, so it is just "wrong password".)
  if (response.status === 401 && auth && token) unauthorizedHandler()

  if (!response.ok) {
    let detail
    try {
      detail = (await response.json()).detail
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(response.status, messageFrom(detail, response.status))
  }
  return response.status === 204 ? null : response.json()
}

// fetch() cannot report upload progress, so file uploads use XMLHttpRequest.
// Resolves with the parsed JSON, rejects with the same ApiError the other calls use.
function upload(path, file, fields = {}, onProgress = () => {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `/api${path}`)
    const token = tokenStore.get()
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`)
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(Math.round((e.loaded / e.total) * 100))
    xhr.onerror = () => reject(new ApiError(0, 'Cannot reach the server. Check that the backend is running.'))
    xhr.onload = () => {
      let body = null
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        /* not JSON */
      }
      if (xhr.status === 401 && token) unauthorizedHandler()
      if (xhr.status >= 200 && xhr.status < 300) resolve(body)
      else reject(new ApiError(xhr.status, messageFrom(body?.detail, xhr.status)))
    }
    const form = new FormData()
    form.append('file', file)
    Object.entries(fields).forEach(([k, v]) => form.append(k, v))
    xhr.send(form)
  })
}

export const api = {
  get: (path, params) => request(path, { params }),
  post: (path, json) => request(path, { method: 'POST', json }),
  patch: (path, json) => request(path, { method: 'PATCH', json }),
  put: (path, json) => request(path, { method: 'PUT', json }),
  delete: (path) => request(path, { method: 'DELETE' }),
  upload,
  login: (email, password) =>
    request('/auth/login', { method: 'POST', form: { username: email, password }, auth: false }),
}
