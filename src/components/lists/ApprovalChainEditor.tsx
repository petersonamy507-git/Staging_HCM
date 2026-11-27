import { APPROVER_ROLES, LEVEL_COUNTS, type Chain, type ChainLevel } from '../../lib/chains'
import { useApp } from '../../state/AppProvider'

const blankLevel: ChainLevel = { type: 'other', role: APPROVER_ROLES[0] }

/** Approval Level Type, Approval Type (number of levels) and, per level, Select Type with its approver. */
export function ApprovalChainEditor({ value, onChange, maxLevels = 5 }: { value: Chain; onChange: (next: Chain) => void; maxLevels?: number }) {
  const app = useApp()
  const people = app.employees.filter((item) => item.accountStatus === 'Active').map((item) => `${item.name} (${item.code})`).sort((a, b) => a.localeCompare(b))
  const setLevel = (index: number, patch: Partial<ChainLevel>) => onChange({ ...value, levels: value.levels.map((level, at) => (at === index ? { ...level, ...patch } : level)) })
  const setCount = (count: number) => onChange({ ...value, levels: Array.from({ length: count }, (_, at) => value.levels[at] ?? blankLevel) })

  return (
    <div className="chain-editor">
      <label className="field">
        <span>Approval Level Type</span>
        <select className="input" value={value.mode === 'auto' ? 'Auto Approved' : 'Multi Level'} onChange={(event) => onChange(event.target.value === 'Auto Approved' ? { mode: 'auto', levels: [] } : { mode: 'multi', levels: value.levels.length ? value.levels : [blankLevel] })}>
          <option>Auto Approved</option>
          <option>Multi Level</option>
        </select>
      </label>
      {value.mode === 'multi' ? (
        <>
          <label className="field">
            <span>Approval Type</span>
            <select className="input" value={value.levels.length} onChange={(event) => setCount(Number(event.target.value))}>
              {LEVEL_COUNTS.slice(0, maxLevels).map((label, index) => <option key={label} value={index + 1}>{label}</option>)}
            </select>
          </label>
          {value.levels.map((level, index) => (
            <div key={index} className="chain-level">
              <label className="field">
                <span>Select Type</span>
                <select className="input" value={level.type === 'employee' ? 'Specific Employee' : 'Other'} onChange={(event) => onChange({ ...value, levels: value.levels.map((item, at) => (at !== index ? item : event.target.value === 'Other' ? { type: 'other', role: APPROVER_ROLES[0] } : { type: 'employee', employee: '' })) })}>
                  <option>Specific Employee</option>
                  <option>Other</option>
                </select>
              </label>
              {level.type === 'employee' ? (
                <label className="field">
                  <span>Employee</span>
                  <select className="input" value={level.employee ?? ''} onChange={(event) => setLevel(index, { employee: event.target.value })}>
                    <option value="">Select One</option>
                    {level.employee && !people.includes(level.employee) ? <option>{level.employee}</option> : null}
                    {people.map((person) => <option key={person}>{person}</option>)}
                  </select>
                </label>
              ) : (
                <label className="field">
                  <span>Approval Type {index + 1}</span>
                  <select className="input" value={level.role ?? ''} onChange={(event) => setLevel(index, { role: event.target.value })}>
                    {APPROVER_ROLES.map((role) => <option key={role}>{role}</option>)}
                  </select>
                </label>
              )}
            </div>
          ))}
        </>
      ) : null}
    </div>
  )
}
