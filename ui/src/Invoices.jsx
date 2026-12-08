import { useEffect, useRef, useState } from 'react'
import { api, money, num } from './api.js'
import Status, { Emph } from './Status.jsx'

const FILTERS = ['', 'Needs Review', 'Posted', 'Rejected']

export default function Invoices({ hash, tick, refresh, notify }) {
  const params = new URLSearchParams(hash.split('?')[1] || '')
  const status = params.get('status') || ''
  const q = params.get('q') || ''
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const file = useRef()

  useEffect(() => {
    api.get(`/api/invoices?status=${encodeURIComponent(status)}&q=${encodeURIComponent(q)}`).then(setRows)
  }, [status, q, tick])

  const go = (s) => { window.location.hash = `#/invoices?status=${encodeURIComponent(s)}${q ? `&q=${encodeURIComponent(q)}` : ''}` }
  const upload = async (e) => {
    if (!e.target.files.length) return
    setBusy(true)
    try {
      const out = await api.upload(e.target.files)
      notify(out.map((r) => `${r.file_name}: ${r.status}`).join(' · '))
      refresh()
    } catch (err) { notify(err.message) } finally { setBusy(false); e.target.value = '' }
  }

  return (
    <>
      <section className="title-row">
        <div className="grow"><div className="eyebrow">{q ? `Search: “${q}”` : 'All invoices, in the order received'}</div><h1>Invoices</h1></div>
        <input ref={file} type="file" accept="application/pdf" multiple hidden onChange={upload} />
        <button className="btn primary" disabled={busy} onClick={() => file.current.click()}>{busy ? 'Reading…' : 'Upload PDFs'}</button>
      </section>
      <div className="filters" role="tablist">
        {FILTERS.map((f) => <button key={f} role="tab" aria-selected={status === f} className={status === f ? 'on' : ''} onClick={() => go(f)}>{f || 'All'}</button>)}
      </div>
      <div className="panel scroll">
        <table style={{ minWidth: 820 }}>
          <thead><tr><th>#</th><th>File</th><th>Vendor</th><th>Invoice</th><th>Date</th><th>PO</th><th className="num">Total</th><th>Status</th><th>Reason</th></tr></thead>
          <tbody>
            {(rows || []).map((r) => (
              <tr key={r.id} className="click" onClick={() => { window.location.hash = `#/invoices/${r.id}` }}>
                <td className="muted">{num(r.id)}</td>
                <td className="muted">{r.file_name}</td>
                <td style={{ fontWeight: 600 }}>{r.vendor_name}{r.language && r.language !== 'en' ? <span className="chip neutral" style={{ marginLeft: 6 }}>{r.language.toUpperCase()}</span> : null}</td>
                <td style={{ whiteSpace: "nowrap" }}>{r.invoice_number || <span className="muted">none</span>}</td>
                <td style={{ whiteSpace: "nowrap" }}>{r.invoice_date}</td>
                <td style={{ whiteSpace: "nowrap" }}>{r.po_number || <span className="muted">—</span>}</td>
                <td className="num"><strong>{money(r.total)}</strong></td>
                <td><Status s={r.status} />{r.needs_manager && r.status === 'Needs Review' ? <span className="chip neutral" style={{ marginLeft: 4 }}>Manager</span> : null}</td>
                <td style={{ maxWidth: 320 }}>{r.security ? '⚠ ' : ''}<Emph text={r.reason} /></td>
              </tr>
            ))}
            {rows && !rows.length && <tr><td colSpan="9" className="muted">No invoices here.</td></tr>}
          </tbody>
        </table>
      </div>
    </>
  )
}
