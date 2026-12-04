import { ruleLabel } from '../format'

export default function Reasons({ reasons }) {
  return (
    <ul className="reasons">
      {reasons.map((r) => (
        <li key={r.rule}>
          <div><b>{ruleLabel(r.rule)}</b><span className="muted">{r.message}</span></div>
          <span className="w">+{r.weight.toFixed(2)}</span>
        </li>
      ))}
    </ul>
  )
}
