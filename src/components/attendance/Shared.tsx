import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { distinct } from '../../data/catalog'
import { ApiError, api } from '../../lib/api'
import { DURATIONS, ORG_KEYS, listReposts, presetRange, query, type Details, type Repost } from '../../lib/attendance'
import { displayDate, formatStamp } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import type { Employee } from '../../types'
import { Button } from '../ui/Button'
import { KeyValue } from '../ui/Feedback'
import { Modal } from '../ui/Modal'
import { MultiFilter } from '../ui/MultiSelect'
import { downloadTemplate, readTable, UPLOAD_ACCEPT } from '../../lib/uploads'
import { Loading } from '../ui/Loading'

export type Extra = { key: string; label: string; type: 'text' | 'date' | 'select' | 'duration' | 'check'; options?: string[]; all?: string; initial?: string; placeholder?: string }
export type Values = Record<string, string>

export const initialOf = (extras: Extra[]): Values => {
  const values: Values = Object.fromEntries(ORG_KEYS.map(([key]) => [key, '--ALL--']))
  for (const extra of extras) {
    if (extra.type === 'duration') Object.assign(values, { [extra.key]: extra.initial ?? 'Today' }, presetRange(extra.initial ?? 'Today'))
    else if (!(extra.key in values) || extra.initial !== undefined) values[extra.key] = extra.initial ?? values[extra.key] ?? extra.all ?? ''
  }
  return values
}

/** Organisation filters (Country ... Employee) plus screen-specific ones, with Apply and Clear Filters. */
export function OrgFilters({ extras, onApply, children, submitLabel = 'Apply', hideClear = false, patch }: { extras: Extra[]; onApply: (values: Values) => void; children?: ReactNode | ((values: Values) => ReactNode); submitLabel?: string; hideClear?: boolean; patch?: { nonce: number; values: Values } }) {
  const app = useApp()
  const initial = useMemo(() => initialOf(extras), [extras])
  const [values, setValues] = useState<Values>(initial)
  // a screen can set some of the boxes from outside (a quick-view button): every new `nonce` writes its values into the form
  useEffect(() => { if (patch) setValues((current) => ({ ...current, ...patch.values })) }, [patch?.nonce]) // eslint-disable-line react-hooks/exhaustive-deps
  const options = (field: string) => (field === 'name'
    ? [...new Set(app.employees.filter((item) => item.accountStatus === 'Active').map((item) => item.name))].sort((a, b) => a.localeCompare(b))
    : distinct(app.employees, field as keyof Employee).sort((a, b) => a.localeCompare(b)))
  const set = (key: string, value: string) => setValues((current) => ({ ...current, [key]: value }))
  // After Apply the boxes go back to their standard values (the list keeps what was applied). An action form (Repost, `hideClear`) keeps what was typed.
  const [last, setLast] = useState<Values | null>(null)
  const current = last && JSON.stringify(values) === JSON.stringify(initial) ? last : values
  const apply = () => {
    onApply(current)
    if (hideClear) return
    setLast(current)
    setValues(initial)
  }
  return (
    <form onSubmit={(event) => { event.preventDefault(); apply() }}>
      <div className="filters">
        {ORG_KEYS.map(([key, label, field]) => (
          <div key={key} className="field"><span>{label}</span>
            <MultiFilter label={label} value={values[key]} options={options(field)} onChange={(next) => set(key, next)} />
          </div>
        ))}
        {extras.map((extra) => {
          if (extra.type === 'duration') {
            return (
              <label key={extra.key} className="field"><span>{extra.label}</span>
                <select className="input" value={values[extra.key]} onChange={(event) => setValues((current) => ({ ...current, [extra.key]: event.target.value, ...presetRange(event.target.value) }))}>
                  {DURATIONS.map((option) => <option key={option}>{option}</option>)}
                </select>
              </label>
            )
          }
          if (extra.type === 'select') {
            return (
              <label key={extra.key} className="field"><span>{extra.label}</span>
                <select className="input" value={values[extra.key]} onChange={(event) => set(extra.key, event.target.value)}>
                  {extra.all !== undefined ? <option value={extra.all}>{extra.all}</option> : null}
                  {(extra.options ?? []).map((option) => <option key={option}>{option}</option>)}
                </select>
              </label>
            )
          }
          if (extra.type === 'check') {
            const on = values[extra.key] === 'true'
            return (
              <div key={extra.key} className="field switch-field">
                <button type="button" role="switch" aria-checked={on} aria-label={extra.label} className={`cfg-switch${on ? ' on' : ''}`} onClick={() => set(extra.key, on ? '' : 'true')}><i aria-hidden="true" /><span>{on ? 'ON' : 'OFF'}</span></button>
                <span className="switch-text">{extra.label}</span>
              </div>
            )
          }
          return (
            <label key={extra.key} className="field"><span>{extra.label}</span>
              <input className="input" type={extra.type === 'date' ? 'date' : 'text'} value={values[extra.key] ?? ''} placeholder={extra.placeholder}
                onChange={(event) => setValues((current) => ({ ...current, [extra.key]: event.target.value, ...(extra.type === 'date' && 'duration' in current ? { duration: 'Custom' } : {}) }))} />
            </label>
          )
        })}
      </div>
      <div className="filter-actions">
        <Button type="submit">{submitLabel}</Button>
        {hideClear ? null : <Button variant="ghost" onClick={() => { setLast(null); setValues(initial); onApply(initial) }}>Clear Filters</Button>}
        {typeof children === 'function' ? children(current) : children}
      </div>
    </form>
  )
}

/** Query string of the organisation filters only. */
export const orgQuery = (values: Values) => query(Object.fromEntries(ORG_KEYS.map(([key]) => [key, values[key]])))

export function EmployeeCell({ code, name }: { code: string; name: string }) {
  return <KeyValue rows={[['Code', code], ['Name', <span key="n" className="log-name">{name}</span>]]} />
}

export function DetailsCell({ details: d }: { details: Details }) {
  return <KeyValue rows={[['Country', d.country], ['Province', d.province], ['City', d.city], ['Area', d.area], ['Vendor', d.vendor], ['Stn', d.station], ['Dept', d.department], ['Sub-Dept', d.sub], ['Grp', d.group]]} />
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (page: number) => void }) {
  if (!total) return null
  const pages = Math.max(1, Math.ceil(total / size))
  return (
    <div className="log-pager">
      <span>Records {(page - 1) * size + 1} - {Math.min(page * size, total)} of {total}</span>
      <div>
        <button type="button" disabled={page === 1} onClick={() => onPage(1)}>First</button>
        <button type="button" disabled={page === 1} onClick={() => onPage(page - 1)}>Previous</button>
        <button type="button" className="on">{page}</button>
        <button type="button" disabled={page === pages} onClick={() => onPage(page + 1)}>Next</button>
        <button type="button" disabled={page === pages} onClick={() => onPage(pages)}>Last</button>
      </div>
    </div>
  )
}

/** Attendance Repost: recalculate a date range for the filtered employees, with the history of earlier reposts. */
export function RepostModal({ onClose }: { onClose: () => void }) {
  const app = useApp()
  const [tab, setTab] = useState<'Repost' | 'Repost History'>('Repost')
  const [history, setHistory] = useState<Repost[] | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (tab === 'Repost History') listReposts().then(setHistory).catch(() => setHistory([])) }, [tab])
  const run = async (values: Values) => {
    if (!values.from_date || !values.to_date) { app.notify('Choose From Date and To Date.', 'bad'); return }
    setBusy(true)
    try {
      const done = await api<Repost>(`/attendance/repost?${orgQuery(values)}`, { method: 'POST', body: { from_date: values.from_date, to_date: values.to_date } })
      app.notify(`Attendance reposted for ${done.employees} employee(s).`)
      setTab('Repost History')
    } catch (failure) {
      app.notify(failure instanceof ApiError ? failure.message : 'Could not repost.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  const today = presetRange('Today')
  return (
    <Modal title="Attendance Repost" wide onClose={onClose}>
      <div className="log-tabs inner-nav">
        {(['Repost', 'Repost History'] as const).map((name) => <button key={name} type="button" className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{name}</button>)}
      </div>
      {tab === 'Repost' ? (
        <RepostForm busy={busy} defaults={today} onRun={(values) => void run(values)} />
      ) : (
        <table className="wide">
          <thead><tr><th>S#</th><th>From Date</th><th>To Date</th><th>No Of Employee</th><th>Repost On</th><th>Repost By</th></tr></thead>
          <tbody>
            {(history ?? []).map((row, index) => <tr key={row.id}><td>{index + 1}</td><td>{displayDate(row.from_day)}</td><td>{displayDate(row.to_day)}</td><td>{row.employees}</td><td>{formatStamp(row.created_at)}</td><td>{row.reposted_by}</td></tr>)}
            {history?.length ? null : <tr><td colSpan={6} className="empty">{history ? 'No Record Found' : <Loading />}</td></tr>}
          </tbody>
        </table>
      )}
    </Modal>
  )
}

function RepostForm({ busy, defaults, onRun }: { busy: boolean; defaults: { from: string; to: string }; onRun: (values: Values) => void }) {
  const extras = useMemo<Extra[]>(() => [
    { key: 'from_date', label: 'From Date', type: 'date', initial: defaults.from },
    { key: 'to_date', label: 'To Date', type: 'date', initial: defaults.to },
  ], [defaults.from, defaults.to])
  return (
    <OrgFilters extras={extras} onApply={onRun} submitLabel="Repost" hideClear>
      {busy ? <span className="muted">Reposting…</span> : null}
    </OrgFilters>
  )
}

/** Upload modal with a sample template; the CSV becomes rows of {code, days} for the given columns. */
export function GridUpload({ title, templateKey, templateFile, from, to, onSave, onClose, extra }: {
  title: string; templateKey: string; templateFile: string; from?: boolean; to?: boolean
  onSave: (table: string[][], range: { from: string; to: string }) => Promise<string>; onClose: () => void; extra?: ReactNode
}) {
  const app = useApp()
  const [range, setRange] = useState({ from: presetRange('This Month').from, to: presetRange('Today').to })
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const save = async () => {
    if (!file) { app.notify('No file chosen', 'bad'); return }
    setBusy(true)
    try {
      const message = await onSave(await readTable(file), range)
      app.notify(message)
      onClose()
    } catch (failure) {
      app.notify(failure instanceof ApiError || failure instanceof Error ? failure.message : 'Could not read the file.', 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title={title} onClose={onClose}>
      <label className="field"><span>Choose File</span>
        <input className="input" type="file" accept={UPLOAD_ACCEPT} onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
        <em>{file?.name ?? 'No file chosen'}</em>
      </label>
      {from || to ? (
        <div className="filters">
          <label className="field"><span>From Date</span><input className="input" type="date" value={range.from} onChange={(event) => setRange({ ...range, from: event.target.value })} /></label>
          <label className="field"><span>To Date</span><input className="input" type="date" value={range.to} onChange={(event) => setRange({ ...range, to: event.target.value })} /></label>
        </div>
      ) : null}
      <div className="filter-actions">
        {extra}
        <Button variant="ghost" onClick={() => void downloadTemplate(templateKey, templateFile, range).catch((failure) => app.notify(failure instanceof Error ? failure.message : 'Could not download the template.', 'bad'))}>Download Sample Template</Button>
        <Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button>
      </div>
    </Modal>
  )
}

export const failureText = (failure: unknown, fallback: string) => (failure instanceof ApiError ? failure.message : fallback)
