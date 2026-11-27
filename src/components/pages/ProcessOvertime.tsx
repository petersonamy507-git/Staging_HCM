import { useMemo, useState } from 'react'
import { ApiError, api } from '../../lib/api'
import { todayIso } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

const FIELDS: [string, string, (employee: ReturnType<typeof useApp>['employees'][number]) => string][] = [
  ['station', 'Station', (e) => e.station], ['department', 'Department', (e) => e.department], ['sub', 'Sub Department', (e) => e.sub], ['group', 'Employee Group', (e) => e.group],
]
const clean = (value: string) => (value && value !== '--' ? value : '')

/** Day Close > Process Overtime: choose the days and the people, and say whether the overtime hours are to be considered. */
export function ProcessOvertime() {
  const app = useApp()
  const [open, setOpen] = useState(false)
  const [from, setFrom] = useState(todayIso())
  const [to, setTo] = useState(todayIso())
  const [scope, setScope] = useState<Record<string, string>>({})
  const [hours, setHours] = useState('To Be Considered')
  const [busy, setBusy] = useState(false)
  const active = useMemo(() => app.employees.filter((employee) => employee.accountStatus === 'Active'), [app.employees])
  const choices = (index: number) => [...new Set(active.map((employee) => clean(FIELDS[index][2](employee))).filter(Boolean))].sort()
  const chosen = active.filter((employee) => FIELDS.every(([key, , get]) => !scope[key] || clean(get(employee)) === scope[key]) && (!scope.employee || `${employee.name} (${employee.code})` === scope.employee))

  const save = async () => {
    if (to < from) { app.notify('The end date cannot be before the start date.', 'bad'); return }
    setBusy(true)
    try {
      await api('/records/org-overtime-run', { method: 'POST', body: { cells: [from, to, scope.station ?? '', scope.department ?? '', scope.sub ?? '', scope.group ?? '', scope.employee ?? '', hours, String(chosen.length)], status: 'Active' } })
      app.notify(`Overtime saved for ${chosen.length} employee${chosen.length === 1 ? '' : 's'} (${hours}).`)
      setOpen(false)
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not save.', 'bad')
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Button onClick={() => setOpen(true)}>+ Process Overtime</Button>
      {open ? (
        <Modal title="Process Overtime" wide onClose={() => setOpen(false)}>
          <div className="const-form">
            <label className="field"><span>Process Overtime Date From</span><input className="input" type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></label>
            <label className="field"><span>Process Overtime Date To</span><input className="input" type="date" value={to} min={from} onChange={(event) => setTo(event.target.value)} /></label>
            {FIELDS.map(([key, label], index) => (
              <label className="field" key={key}><span>{label}</span>
                <select className="input" value={scope[key] ?? ''} onChange={(event) => setScope({ ...scope, [key]: event.target.value })}><option value="">--ALL--</option>{choices(index).map((choice) => <option key={choice}>{choice}</option>)}</select>
              </label>
            ))}
            <label className="field"><span>Employee</span>
              <select className="input" value={scope.employee ?? ''} onChange={(event) => setScope({ ...scope, employee: event.target.value })}><option value="">--ALL--</option>{active.map((employee) => `${employee.name} (${employee.code})`).sort().map((label) => <option key={label}>{label}</option>)}</select>
            </label>
            <label className="field"><span>Hours</span>
              <select className="input" value={hours} onChange={(event) => setHours(event.target.value)}><option>To Be Considered</option><option>Not To Be Considered</option></select>
            </label>
            <div className="filter-actions" style={{ gridColumn: '1 / -1' }}><span className="muted">{chosen.length} employees selected.</span><Button onClick={() => void save()} disabled={busy}>{busy ? 'Saving…' : 'Save'}</Button></div>
          </div>
        </Modal>
      ) : null}
    </>
  )
}
