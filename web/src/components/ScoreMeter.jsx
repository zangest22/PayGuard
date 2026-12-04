// Score 0–1 against the two thresholds. Fill colour follows the decision; the word is shown beside it.
export default function ScoreMeter({ score, decision }) {
  const color = decision === 'hold' ? 'var(--hold)' : decision === 'step_up' ? 'var(--step)' : 'var(--ink-3)'
  return (
    <div>
      <div className="meter" aria-label={`Risk score ${score.toFixed(2)}`}>
        <i style={{ width: `${Math.min(1, score) * 100}%`, background: color }} />
        <span className="tick" style={{ left: '40%' }} />
        <span className="tick" style={{ left: '70%' }} />
      </div>
      <div className="meter-legend" style={{ position: 'relative', height: 14 }}>
        <span>0</span>
        <span style={{ position: 'absolute', left: '40%', transform: 'translateX(-50%)' }}>step-up 0.40</span>
        <span style={{ position: 'absolute', left: '70%', transform: 'translateX(-50%)' }}>hold 0.70</span>
        <span>1</span>
      </div>
    </div>
  )
}
