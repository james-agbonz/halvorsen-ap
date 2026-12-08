import { useEffect, useState } from 'react'
import { api, when, num } from './api.js'
import { Emph } from './Status.jsx'

export default function Audit({ tick }) {
  const [rows, setRows] = useState(null)
  const [filter, setFilter] = useState('')
  useEffect(() => { api.get('/api/audit?limit=500').then(setRows) }, [tick])
  const shown = (rows || []).filter((r) => !filter || `${r.action} ${r.actor} ${r.message} ${r.invoice_id}`.toLowerCase().includes(filter.toLowerCase()))
  return (
    <>
      <section className="title-row">
        <div className="grow"><div className="eyebrow">Append-only: the database refuses edits and deletes</div><h1>Audit trail</h1></div>
        <input aria-label="Filter the audit trail" placeholder="Filter by user, action or invoice" value={filter} onChange={(e) => setFilter(e.target.value)}
               style={{ height: 44, padding: '0 14px', borderRadius: 12, border: '1px solid var(--line)', background: 'var(--field)', minWidth: 260 }} />
      </section>
      <div className="panel scroll">
        <table style={{ minWidth: 820 }}>
          <thead><tr><th>When</th><th>Invoice</th><th>Who</th><th>Action</th><th>Detail</th><th>Rules</th></tr></thead>
          <tbody>
            {shown.map((r) => (
              <tr key={r.id}>
                <td className="muted" style={{ whiteSpace: 'nowrap' }}>{when(r.at)}</td>
                <td>{r.invoice_id ? <a href={`#/invoices/${r.invoice_id}`} style={{ fontWeight: 600 }}>{num(r.invoice_id)}</a> : '—'}</td>
                <td>{r.actor}<div className="muted" style={{ fontSize: 12 }}>{r.role}</div></td>
                <td><span className="chip neutral">{r.action.replace('_', ' ')}</span></td>
                <td><Emph text={r.message} /></td>
                <td className="muted mono">{r.config_version}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
