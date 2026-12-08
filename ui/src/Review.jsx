import { useEffect, useState } from 'react'
import { api, money, when, num } from './api.js'
import Status, { Emph } from './Status.jsx'

export default function Review({ id, tick, refresh, notify, me }) {
  const [inv, setInv] = useState(null)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState('')
  const [viewing, setViewing] = useState(null)

  useEffect(() => { setInv(null); api.get(`/api/invoices/${id}`).then(setInv).catch((e) => setError(e.message)) }, [id, tick, me?.id])
  if (error) return <div className="panel">{error}</div>
  if (!inv) return <div className="muted">Loading…</div>

  const x = inv.extraction || {}
  const checks = inv.checks || []
  const security = checks.find((c) => c.code === 'security' && c.outcome === 'fail')
  const split = checks.find((c) => c.code === 'split' && c.outcome === 'fail')
  const dup = checks.find((c) => c.code === 'duplicate' && c.outcome === 'fail')
  const counts = ['fail', 'pass', 'skip'].map((o) => checks.filter((c) => c.outcome === o).length)
  const canDecide = inv.status === 'Needs Review'
  const canApprove = canDecide && inv.approval_blockers.length === 0

  const alerts = []
  if (security) alerts.push({ key: 'security', icon: '⚠', title: 'Instructions aimed at the automation',
    short: 'Ignored and kept out of the ERP',
    body: <>{security.data.text.map((t, i) => <q key={i} style={{ display: 'block', fontStyle: 'italic' }}>{t}</q>)}
      <p className="sub" style={{ marginBottom: 0 }}>A person decides whether this vendor and invoice are genuine.</p></> })
  if (split) alerts.push({ key: 'split', icon: '∑', title: `Possible split: ${split.data.related.length + 1} invoices add up to ${money(split.data.combined)}`,
    short: 'A Manager must approve', body: <SplitPanel inv={inv} split={split} onView={setViewing} /> })
  if (dup && dup.data.source === 'batch') alerts.push({ key: 'dup', icon: '⧉', title: `Duplicate of ${num(dup.data.ref)} ${dup.data.invoice_number}`,
    short: 'Not paid twice', body: <button className="btn small" onClick={() => setViewing(Number(dup.data.ref))}>View {num(dup.data.ref)} (read only)</button> })

  const act = async (kind) => {
    setBusy(kind)
    try {
      const out = await api.post(`/api/invoices/${id}/${kind}`, kind === 'recheck' ? undefined : { text: note })
      notify(`${num(id)}: ${out.status}. ${out.reason}`)
      setNote('')
      refresh()
    } catch (e) { notify(e.message) } finally { setBusy('') }
  }

  return (
    <>
      <section className="title-row">
        <div className="grow">
          <div className="eyebrow"><a href="#/invoices">← Invoices</a> · {inv.file_name} · {inv.meta?.method === 'fixture' ? 'stored read (offline)' : `read by ${inv.meta?.model} from the ${inv.meta?.method}`}</div>
          <h1>{num(inv.id)} {inv.vendor_name} <span className="muted" style={{ fontWeight: 500 }}>· {inv.invoice_number || 'no invoice number'}</span></h1>
        </div>
        <Status s={inv.status} />
        {inv.needs_manager && canDecide && <span className="chip neutral">Needs a Manager</span>}
        {inv.spot_check && <span className="chip neutral">Spot check</span>}
      </section>

      {alerts.length > 0 && (
        <section className="attention" role="region" aria-label="Needs attention">
          <div className="attention-head">{alerts.length === 1 ? '1 thing needs attention' : `${alerts.length} things need attention`}</div>
          {alerts.map((a) => (
            <details key={a.key} className="alert-row">
              <summary><span className="tag" aria-hidden="true">{a.icon}</span><strong>{a.title}</strong><span className="muted">· {a.short}</span><span className="chev" aria-hidden="true">›</span></summary>
              <div className="alert-body">{a.body}</div>
            </details>
          ))}
        </section>
      )}

      <section className="review">
        <div className="panel" style={{ padding: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '4px 6px 10px' }}>
            <h2>The invoice</h2><a className="btn small" href={`/api/invoices/${id}/pdf`} target="_blank" rel="noreferrer">Open PDF ↗</a></div>
          <img className="page-img" alt={`First page of ${inv.file_name}`} src={`/api/invoices/${id}/page.png`} />
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
          <div className="panel">
            <div style={{ display: 'flex', justifyContent: 'space-between' }}><h2>Checks</h2>
              <span className="sub">{counts[0]} failed · {counts[1]} passed · {counts[2]} skipped</span></div>
            <div className="checks" style={{ marginTop: 8 }}>
              {checks.map((c) => (
                <div key={c.code} className="check">
                  <span className={`mark ${c.outcome === 'fail' ? (c.severity === 'reject' ? 'reject' : 'fail') : c.outcome}`}>
                    {c.outcome === 'pass' ? '✓' : c.outcome === 'skip' ? '–' : c.severity === 'reject' ? '✕' : '!'}</span>
                  <div><div style={{ fontWeight: 600 }}>{c.label}</div><div className="muted" style={{ fontSize: 13 }}>{c.outcome === 'fail' ? <Emph text={c.message} /> : c.message.replaceAll('**', '')}</div></div>
                </div>
              ))}
            </div>
          </div>

          <Decision inv={inv} canDecide={canDecide} canApprove={canApprove} note={note} setNote={setNote} act={act} busy={busy} />

          <details className="panel fold">
            <summary><h2>What we read</h2>
              <span className="sub">{x.invoice_number || 'no number'} · {x.invoice_date || 'no date'} · <strong>{money(x.total)}</strong> · {(x.line_items || []).length} line item{(x.line_items || []).length === 1 ? '' : 's'}</span>
              <span className="chev" aria-hidden="true">›</span></summary>
            <dl className="fields">
              <dt>Vendor</dt><dd>{x.vendor_name} {inv.vendor_id ? <span className="muted">({inv.vendor_id})</span> : null}</dd>
              <dt>EIN</dt><dd>{x.vendor_ein || '—'}</dd>
              <dt>Invoice number</dt><dd>{x.invoice_number || <span className="muted">missing</span>}</dd>
              <dt>Date</dt><dd>{x.invoice_date || '—'}</dd>
              <dt>PO</dt><dd>{x.po_number || '—'}</dd>
              <dt>Subtotal</dt><dd>{money(x.subtotal)}</dd>
              <dt>Tax</dt><dd>{money(x.tax)}</dd>
              <dt>Total</dt><dd style={{ fontWeight: 700 }}>{money(x.total)}</dd>
              <dt>Language</dt><dd>{(x.language || '').toUpperCase()}</dd>
              {x.other_notes?.length ? <><dt>Notes</dt><dd>{x.other_notes.join(' · ')}</dd></> : null}
            </dl>
            <div className="scroll" style={{ marginTop: 14 }}>
              <table>
                <thead><tr><th>Item</th><th>Description</th><th className="num">Qty</th><th className="num">Unit</th><th className="num">Amount</th></tr></thead>
                <tbody>{(x.line_items || []).map((li, i) => (
                  <tr key={i}><td className="mono">{li.sku || '—'}</td><td>{li.description}</td><td className="num">{li.quantity ?? '—'}</td><td className="num">{money(li.unit_price)}</td><td className="num">{money(li.amount)}</td></tr>
                ))}</tbody>
              </table>
            </div>
          </details>

          <details className="panel fold">
            <summary><h2>History</h2>
              <span className="sub">{inv.history.length} events · last: {inv.history.at(-1)?.action.replace('_', ' ')}, {inv.history.length ? when(inv.history.at(-1).at) : ''}</span>
              <span className="chev" aria-hidden="true">›</span></summary>
            <div className="timeline" style={{ marginTop: 8 }}>
              {inv.history.map((e) => (
                <div key={e.id} className="ev"><span className="t">{when(e.at)}</span>
                  <div><strong>{e.action.replace('_', ' ')}</strong> · {e.actor}{e.role !== 'system' ? ` (${e.role})` : ''}<div className="muted"><Emph text={e.message} /></div></div></div>
              ))}
            </div>
            <div className="sub" style={{ marginTop: 8 }}>Rules: {inv.config_version} · ERP data: {inv.reference_source}{inv.erp_reference ? ` · ERP reference “${inv.erp_reference}”` : ''}</div>
          </details>
        </div>
      </section>

      {viewing && <ReadOnlyDrawer invoiceId={inv.id} relatedId={viewing} onClose={() => { setViewing(null); refresh() }} />}
    </>
  )
}

function Decision({ inv, canDecide, canApprove, note, setNote, act, busy }) {
  if (!canDecide) {
    return (
      <div className="panel">
        <h2>Decision</h2>
        <p style={{ margin: '8px 0 0' }}><Status s={inv.status} /> {inv.status === 'Posted' ? <>as ERP invoice <strong>{inv.erp_id}</strong></> : ''} · by {inv.decided_by || 'system'}</p>
        <p className="muted" style={{ marginBottom: 0 }}><Emph text={inv.reason} /></p>
      </div>
    )
  }
  const vendorMissing = inv.checks.some((c) => c.code === 'vendor' && c.outcome === 'fail')
  const noNumber = inv.checks.some((c) => c.code === 'required' && c.outcome === 'fail')
  const mathOff = inv.checks.some((c) => c.code === 'math' && c.outcome === 'fail')
  return (
    <div className="panel">
      <h2>Decision</h2>
      <label htmlFor="note" className="sub" style={{ display: 'block', margin: '10px 0 6px' }}>Note (required): why it's OK to pay, or why not</label>
      <textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Goods received, price agreed with buyer" />
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 12 }}>
        <button className="btn primary" disabled={!canApprove || !note.trim() || !!busy} onClick={() => act('approve')}>
          {busy === 'approve' ? 'Posting…' : 'Approve and post to ERP'}</button>
        <button className="btn danger" disabled={!note.trim() || !!busy} onClick={() => act('reject')}>{busy === 'reject' ? 'Rejecting…' : 'Reject'}</button>
        <button className="btn" disabled={!!busy} onClick={() => act('recheck')} title="Read the ERP again and rerun the checks">{busy === 'recheck' ? 'Checking…' : 'Re-check'}</button>
      </div>
      {inv.approval_blockers.length > 0 && (
        <>
          <div className="sub" style={{ marginTop: 12, fontWeight: 600 }}>You can't approve this because:</div>
          <ul className="blockers">{inv.approval_blockers.map((b) => <li key={b}><Emph text={b} /></li>)}</ul>
        </>
      )}
      {(vendorMissing || noNumber || mathOff) && (
        <p className="sub" style={{ marginBottom: 0 }}>
          Next step: {vendorMissing ? 'ask Procurement to add the vendor, then Re-check. ' : ''}
          {noNumber || mathOff ? 'ask the vendor for a corrected invoice, then reject this one. We never change what the vendor billed.' : ''}
        </p>
      )}
    </div>
  )
}

function SplitPanel({ inv, split, onView }) {
  const rel = split.data.related
  const combined = Number(split.data.combined)
  const limit = 5000
  const parts = [...rel.map((r) => ({ ...r, mine: false })), { id: inv.id, label: `${num(inv.id)} this invoice`, total: inv.total, date: inv.invoice_date, mine: true }]
    .sort((a, b) => a.date.localeCompare(b.date))
  let left = 0
  return (
    <div className="panel" style={{ padding: 16 }}>
      <p className="sub" style={{ margin: 0 }}>Each is under the {money(limit)} limit; together they are <strong>{money(combined - limit)}</strong> over. Every invoice from this EIN in the 7-day window is listed.</p>
      <div className="split-bar" aria-hidden="true">
        {parts.map((p, i) => {
          const w = (Number(p.total) / combined) * 100
          const seg = <div key={p.id} className="seg" style={{ left: `${left}%`, width: `${w}%`, background: p.mine ? 'var(--reviewBg)' : 'var(--chip)', color: p.mine ? 'var(--reviewInk)' : 'var(--ink)', borderRight: i < parts.length - 1 ? '2px solid var(--panelSolid)' : 0 }}>{num(p.id)}</div>
          left += w
          return seg
        })}
        <div className="limit" style={{ left: `${(limit / combined) * 100}%` }}><span>▲ {money(limit)} limit</span></div>
      </div>
      <div className="scroll">
        <table>
          <thead><tr><th>Invoice</th><th>Date</th><th>Status</th><th className="num">Total</th><th /></tr></thead>
          <tbody>
            {parts.map((p) => (
              <tr key={p.id}>
                <td style={{ fontWeight: 600 }}>{p.mine ? `${num(p.id)} ${inv.invoice_number || '(no number)'}` : p.label}</td>
                <td>{p.date}</td>
                <td>{p.mine ? <Status s={inv.status} /> : <Status s={p.status} />}</td>
                <td className="num">{money(p.total)}</td>
                <td className="num">{p.mine ? <span className="muted">this invoice</span> : <button className="btn small" onClick={() => onView(p.id)}>View (read only)</button>}</td>
              </tr>
            ))}
            <tr><td colSpan="3" style={{ fontWeight: 700 }}>Together</td><td className="num" style={{ fontWeight: 700 }}>{money(combined)}</td><td className="num muted">{money(combined - limit)} over</td></tr>
          </tbody>
        </table>
      </div>
    </div>
  )
}

function ReadOnlyDrawer({ invoiceId, relatedId, onClose }) {
  const [v, setV] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { api.get(`/api/invoices/${invoiceId}/related/${relatedId}`).then(setV).catch((e) => setErr(e.message)) }, [invoiceId, relatedId])
  useEffect(() => { const k = (e) => e.key === 'Escape' && onClose(); window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [onClose])
  return (
    <div className="drawer-back" onClick={onClose}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="Related invoice, view only" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <span className="lock">🔒 View only</span><div className="grow" />
          <button className="iconbtn" aria-label="Close" onClick={onClose}>✕</button>
        </div>
        {err && <div className="panel">{err}</div>}
        {v && (
          <>
            <h1 style={{ fontSize: 26 }}>{num(v.id)} {v.vendor_name} · {v.invoice_number}</h1>
            <dl className="fields panel">
              <dt>Status</dt><dd><Status s={v.status} /></dd>
              <dt>Date</dt><dd>{v.invoice_date}</dd>
              <dt>PO</dt><dd>{v.po_number || '—'}</dd>
              <dt>Total</dt><dd style={{ fontWeight: 700 }}>{money(v.total)}</dd>
              <dt>ERP invoice</dt><dd>{v.erp_id || '—'}</dd>
              <dt>Decided by</dt><dd>{v.decided_by || '—'}</dd>
            </dl>
            <div className="panel" style={{ padding: 12 }}>
              <img className="page-img" alt={`First page of ${v.file_name}`} src={`/api/invoices/${invoiceId}/related/${relatedId}/page.png`} />
            </div>
            <p className="sub">No actions here. To act on {num(v.id)}, open it from its own record with the right role. Opening this view is written to the audit trail.</p>
          </>
        )}
      </aside>
    </div>
  )
}
