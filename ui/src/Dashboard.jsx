import { useEffect, useState } from 'react'
import { api, money, when, num, CHECK_LABELS } from './api.js'

export default function Dashboard({ tick, refresh, me }) {
  const [s, setS] = useState(null)
  const [cfg, setCfg] = useState(null)
  useEffect(() => { api.get('/api/summary').then(setS); api.get('/api/config').then(setCfg) }, [tick])
  if (!s) return <div className="muted">Loading…</div>

  const waiting = s.counts['Needs Review'] || 0
  const auto = s.total ? Math.round((s.decided_by_system / s.total) * 100) : 0
  const maxReason = Math.max(1, ...s.waiting_reasons.map((r) => r[1]))
  const readNote = (id) => api.post(`/api/notifications/${id}/read`).then(refresh)

  return (
    <>
      <section className="title-row">
        <div style={{ flex: '1 1 420px' }}>
          <div className="eyebrow">{new Date().toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric' })} · {s.total} invoices</div>
          <h1>{waiting === 0 ? 'Nothing is waiting for a person' : `${waiting} invoice${waiting > 1 ? 's are' : ' is'} waiting for a person`}</h1>
        </div>
        {cfg && <div className="pill-info"><span className="dot" style={{ background: cfg.erp_mode === 'live' ? 'var(--postedDot)' : 'var(--reviewDot)' }} />
          {cfg.erp_mode === 'live' ? 'ACME ERP live' : 'Offline mode'} · {cfg.config_version}</div>}
        {waiting > 0 && <a className="btn primary" href={`#/invoices/${s.queue[0].id}`}>Start reviewing →</a>}
      </section>

      {s.notifications.map((n) => (
        <div key={n.id} className="alert">
          <strong>ERP changed</strong>
          <div className="grow">{n.message}{n.affected?.length ? <> · affects {n.affected.map((id) => <a key={id} href={`#/invoices/${id}`} style={{ color: 'var(--accentText)', fontWeight: 600, marginLeft: 6 }}>{num(id)}</a>)}. Open it and press Re-check.</> : null}</div>
          <button className="btn small" onClick={() => readNote(n.id)}>Dismiss</button>
        </div>
      ))}

      <section className="cards">
        <Card label="Needs Review" chip="waiting" cls="s-Needs" n={waiting}
              sub={`${money(s.amounts['Needs Review'])} in total · ${s.needs_manager} need${s.needs_manager === 1 ? 's' : ''} a Manager`} />
        <Card label="Posted" chip="in ERP" cls="s-Posted" n={s.counts.Posted || 0} sub={`${money(s.amounts.Posted)} posted to ACME ERP`} />
        <Card label="Rejected" chip="not paid" cls="s-Rejected" n={s.counts.Rejected || 0} sub={`${money(s.amounts.Rejected)} not paid`} />
        <div className="card">
          <div className="muted" style={{ fontWeight: 500 }}>Decided with no human</div>
          <div className="big">{auto}%</div>
          <div className="bar"><div style={{ width: `${auto}%`, background: 'var(--accent)' }} /></div>
          <div className="sub" style={{ marginTop: 8 }}>{s.decided_by_system} of {s.total} invoices</div>
        </div>
      </section>

      <section className="cols">
        <div className="col-main">
          <div className="panel">
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><h2>Review queue</h2><a href="#/invoices" style={{ color: 'var(--accentText)', fontWeight: 600, fontSize: 13 }}>See all invoices</a></div>
            <div className="scroll" style={{ marginTop: 12 }}>
              <table style={{ minWidth: 560 }}>
                <thead><tr><th>#</th><th>Vendor</th><th>Why it's waiting</th><th className="num">Total</th><th>Who</th></tr></thead>
                <tbody>
                  {s.queue.map((r) => (
                    <tr key={r.id} className="click" onClick={() => { window.location.hash = `#/invoices/${r.id}` }}>
                      <td className="muted">{num(r.id)}</td>
                      <td><a href={`#/invoices/${r.id}`} style={{ fontWeight: 600 }}>{r.vendor_name}</a><div className="muted" style={{ fontSize: 12 }}>{r.invoice_number || 'no invoice number'}</div></td>
                      <td>{r.security && '⚠ '}{r.failed.map((c) => CHECK_LABELS[c] || c).join(' · ')}</td>
                      <td className="num"><strong>{money(r.total)}</strong></td>
                      <td><span className="chip neutral">{r.needs_manager ? 'Manager' : 'Clerk'}</span></td>
                    </tr>
                  ))}
                  {!s.queue.length && <tr><td colSpan="5" className="muted">Queue is empty.</td></tr>}
                </tbody>
              </table>
            </div>
          </div>
          {s.spot_checks.length > 0 && (
            <div className="glass">
              <h2>Spot checks</h2>
              <p className="sub">A random {`2%`} of auto-posted invoices, for a Manager to look over after the fact.</p>
              {s.spot_checks.map((r) => <div key={r.id}><a href={`#/invoices/${r.id}`} style={{ fontWeight: 600 }}>{num(r.id)} {r.vendor_name} · {r.invoice_number}</a> <span className="muted">{money(r.total)}</span></div>)}
            </div>
          )}
        </div>
        <div className="col-side">
          <div className="glass">
            <h2 style={{ marginBottom: 14 }}>Why invoices are waiting</h2>
            {s.waiting_reasons.map(([code, n]) => (
              <div key={code} style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 10, fontSize: 13 }}>
                <span style={{ flex: '0 0 160px' }}>{CHECK_LABELS[code] || code}</span>
                <div className="bar grow"><div style={{ width: `${(n / maxReason) * 100}%`, background: 'var(--reviewDot)' }} /></div>
                <span style={{ width: 16, textAlign: 'right', fontWeight: 600 }}>{n}</span>
              </div>
            ))}
            {!s.waiting_reasons.length && <div className="muted">Nothing waiting.</div>}
          </div>
          <div className="glass">
            <h2 style={{ marginBottom: 6 }}>Latest activity</h2>
            {s.activity.map((a) => (
              <div key={a.id} style={{ display: 'flex', gap: 12, padding: '10px 0', borderTop: '1px solid var(--line)', fontSize: 13 }}>
                <span className="muted" style={{ flex: '0 0 92px' }}>{when(a.at)}</span>
                <div><div style={{ fontWeight: 600 }}>{a.invoice_id ? <a href={`#/invoices/${a.invoice_id}`}>{num(a.invoice_id)} </a> : null}{a.action.replace('_', ' ')}</div>
                  <div className="muted">{a.actor} · {a.message.replaceAll('**', '').slice(0, 90)}</div></div>
              </div>
            ))}
            <a href="#/audit" style={{ color: 'var(--accentText)', fontWeight: 600, fontSize: 13 }}>Full audit trail</a>
          </div>
        </div>
      </section>
      {me?.role === 'manager' && (
        <div className="sub" style={{ textAlign: 'right' }}>
          Managers only · model cost ${s.model.cost_usd.toFixed(4)} for {s.model.reads} reads
          {s.model.reads ? ` · $${(s.model.cost_usd / s.model.reads).toFixed(4)} per invoice · ${s.model.avg_seconds} s per read` : ''}
        </div>
      )}
    </>
  )
}

function Card({ label, chip, cls, n, sub }) {
  return (
    <div className="card">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}><span className="muted" style={{ fontWeight: 500 }}>{label}</span><span className={`chip ${cls}`}>{chip}</span></div>
      <div className="big">{n}</div>
      <div className="sub">{sub}</div>
    </div>
  )
}
