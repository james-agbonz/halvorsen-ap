import { useEffect, useState } from 'react'
import { api, setUser } from './api.js'
import Dashboard from './Dashboard.jsx'
import Invoices from './Invoices.jsx'
import Review from './Review.jsx'
import Audit from './Audit.jsx'

const store = {
  get: (k, d) => { try { return localStorage.getItem(k) ?? d } catch { return d } },
  set: (k, v) => { try { localStorage.setItem(k, v) } catch { /* private mode */ } },
}

function useHash() {
  const [hash, setHash] = useState(window.location.hash || '#/')
  useEffect(() => {
    const on = () => { setHash(window.location.hash || '#/'); window.scrollTo(0, 0) }
    window.addEventListener('hashchange', on)
    return () => window.removeEventListener('hashchange', on)
  }, [])
  return hash
}

export default function App() {
  const hash = useHash()
  const [dark, setDark] = useState(store.get('dark', '0') === '1')
  const [users, setUsers] = useState([])
  const [user, setUserState] = useState(store.get('user', 'marcus.lee'))
  const [waiting, setWaiting] = useState(null)
  const [toast, setToast] = useState('')
  const [tick, setTick] = useState(0)          // bump to reload data after an action

  setUser(user)
  useEffect(() => { api.get('/api/users').then(setUsers) }, [])
  useEffect(() => { api.get('/api/summary').then((s) => setWaiting(s.counts['Needs Review'] || 0)).catch(() => {}) }, [tick, hash])
  useEffect(() => { if (toast) { const t = setTimeout(() => setToast(''), 4000); return () => clearTimeout(t) } }, [toast])

  const me = users.find((u) => u.id === user)
  const ctx = { user, me, tick, refresh: () => setTick((t) => t + 1), notify: (t) => setToast(String(t).replaceAll('**', '')) }
  const [, route, id] = hash.split('/')
  const search = (e) => { e.preventDefault(); window.location.hash = `#/invoices?q=${encodeURIComponent(e.target.q.value)}` }

  let page
  if (route === 'invoices' && id) page = <Review id={Number(id)} {...ctx} />
  else if (route?.startsWith('invoices')) page = <Invoices {...ctx} hash={hash} />
  else if (route === 'audit') page = <Audit {...ctx} />
  else page = <Dashboard {...ctx} />
  const on = (r) => (route?.split('?')[0] === r ? 'on' : '')

  return (
    <div className={`app ${dark ? 'dark' : ''}`}>
      <div className="glow" style={{ width: 620, height: 620, background: 'var(--glow)', top: -220, right: -120 }} />
      <div className="glow" style={{ width: 480, height: 480, background: 'var(--glow2)', bottom: -160, left: -140 }} />
      <div className="page">
        <header className="shell">
          <a href="#/" className="brand"><span className="logo">H</span>Halvorsen AP</a>
          <nav className="nav">
            <a href="#/" className={on('') || on(undefined)}>Dashboard</a>
            <a href="#/invoices" className={on('invoices')}>Invoices</a>
            <a href="#/invoices?status=Needs%20Review">Review queue {waiting ? <span className="count">{waiting}</span> : null}</a>
            <a href="#/audit" className={on('audit')}>Audit trail</a>
          </nav>
          <div className="grow" />
          <form className="search" onSubmit={search}>
            <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></svg>
            <input name="q" aria-label="Search invoices" placeholder="Search vendor, invoice or PO" />
          </form>
          <button className="iconbtn" aria-label="Switch light or dark" onClick={() => { setDark(!dark); store.set('dark', dark ? '0' : '1') }}>
            {dark ? '☀' : '☾'}
          </button>
          <label className="who" title="Demo sign-in. In production this comes from the company's single sign-on.">
            <span className="avatar">{me ? me.name.split(' (')[0].split(' ').map((w) => w[0]).slice(0, 2).join('') : '?'}</span>
            <select aria-label="Signed in as" value={user} onChange={(e) => { setUserState(e.target.value); store.set('user', e.target.value) }}>
              {users.map((u) => <option key={u.id} value={u.id}>{u.name} · {u.role === 'manager' ? 'Manager' : 'Clerk'}</option>)}
            </select>
          </label>
        </header>
        {page}
      </div>
      {toast && <div className="toast" role="status">{toast}</div>}
    </div>
  )
}
