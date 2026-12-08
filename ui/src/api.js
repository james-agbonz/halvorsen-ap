// Every call sends the signed-in user. The server enforces roles; the UI only mirrors them.
let currentUser = ''
export const setUser = (id) => { currentUser = id }

async function call(method, path, body, isForm) {
  const res = await fetch(path, {
    method,
    headers: { 'X-User': currentUser, ...(body && !isForm ? { 'Content-Type': 'application/json' } : {}) },
    body: body ? (isForm ? body : JSON.stringify(body)) : undefined,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`)
  return data
}

export const api = {
  get: (p) => call('GET', p),
  post: (p, b) => call('POST', p, b),
  upload: (files) => { const f = new FormData(); [...files].forEach((x) => f.append('files', x)); return call('POST', '/api/upload', f, true) },
}

export const money = (v) => (v == null ? '—' : Number(v).toLocaleString('en-US', { style: 'currency', currency: 'USD' }))
export const when = (iso) => new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z')
  .toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
export const num = (id) => `#${String(id).padStart(2, '0')}`

export const CHECK_LABELS = {
  duplicate: 'Duplicate', vendor: 'Unknown vendor', required: 'Missing fields', math: "Total doesn't add up",
  lines: "Lines don't add up", currency: 'Not USD', date: 'Future date', po: 'PO problem',
  limit: 'Over $5,000', split: 'Possible split', security: 'Text aimed at the system',
}
