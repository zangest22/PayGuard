import { DECISION } from '../format'

export const Shield = ({ color = '#0071e3', check = '#fff', ...p }) => (
  <svg viewBox="0 0 32 32" aria-hidden="true" {...p}>
    <path d="M16 2 4 7v8c0 7.5 5.1 13.4 12 15 6.9-1.6 12-7.5 12-15V7z" fill={color} />
    <path d="m10.5 16 3.8 3.8 7.4-7.6" fill="none" stroke={check} strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

export function Segmented({ options, value, onChange, label }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <button key={v} type="button" aria-pressed={v === value} onClick={() => onChange(v)}>{text}</button>
      ))}
    </div>
  )
}

// Decision always shown as dot + word, never colour alone.
export const DecisionBadge = ({ decision }) => {
  const d = DECISION[decision] || { label: decision, cls: '' }
  return <span className={`badge ${d.cls}`}><span className={`dot ${d.cls}`} />{d.label}</span>
}

export const StatusBadge = ({ status, outcome }) => {
  if (status === 'resolved') {
    return outcome === 'confirmed_fraud'
      ? <span className="badge bad">✕ Confirmed fraud</span>
      : <span className="badge good">✓ False alarm</span>
  }
  return <span className="badge">{status === 'in_review' ? 'In review' : 'Open'}</span>
}

export const ErrorBox = ({ error }) => error ? <div className="error" role="alert">{error.message}</div> : null

export const Skeleton = ({ h = 20, w = '100%', style }) => <div className="skeleton" style={{ height: h, width: w, ...style }} />
