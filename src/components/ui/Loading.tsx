/** A small spinner with a label, shown while a list, card or page waits for its data. */
export function Loading({ label = 'Loading…' }: { label?: string }) {
  return <span className="loading" role="status" aria-live="polite"><i className="spin" aria-hidden="true" />{label}</span>
}
