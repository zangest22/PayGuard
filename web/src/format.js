const TZ = 'Africa/Lusaka'

// The API stores naive UTC times; show them in Zambian time.
const asDate = (s) => new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s : s + 'Z')

export const kwacha = (n, digits = 0) =>
  'K' + Number(n).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })

export const count = (n) => Number(n).toLocaleString('en-US')

export const pct = (x, digits = 1) => (x * 100).toFixed(digits) + '%'

export const when = (s) =>
  asDate(s).toLocaleString('en-GB', { timeZone: TZ, day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

export const day = (iso) =>
  new Date(iso + 'T12:00:00Z').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

export const RULES = {
  SIM_SWAP_24H: 'SIM changed in the last 24 h',
  SIM_SWAP_72H: 'SIM changed in the last 72 h',
  CASHOUT_AFTER_SWAP: 'Cash-out soon after a SIM change',
  RAPID_CASHOUT: 'Several cash-outs in a short time',
  CASHOUT_VALUE_BURST: 'Large total cashed out quickly',
  NEW_RECIPIENT_LARGE: 'Large amount to a new recipient',
  AMOUNT_ANOMALY: 'Much larger than usual',
  MULE_FAN_IN: 'Recipient paid by many new senders',
  RETURN_OF_RECENT_CREDIT: 'Sending back a recent credit ("wrong number" scam)',
  ODD_HOUR: 'Unusual hour',
  ML_ANOMALY: 'Unusual pattern (machine learning)',
}
export const ruleLabel = (r) => RULES[r] || r

export const DECISION = {
  hold: { label: 'Held', cls: 'hold' },
  step_up: { label: 'Step-up', cls: 'step' },
  allow: { label: 'Allowed', cls: 'allow' },
}
