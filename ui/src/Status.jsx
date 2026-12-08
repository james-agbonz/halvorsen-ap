export default function Status({ s }) {
  const icon = { Posted: '✓', 'Needs Review': '◷', Rejected: '✕' }[s] || '…'
  return <span className={`chip s-${s.split(' ')[0]}`}>{icon} {s}</span>
}

// Reasons mark their key number with **…**; show it bold.
export function Emph({ text }) {
  if (!text) return null
  return String(text).split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part))
}
