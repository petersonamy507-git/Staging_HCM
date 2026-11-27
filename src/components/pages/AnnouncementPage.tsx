import { useEffect, useMemo, useRef, useState } from 'react'
import announcement from '../../data/announcement.json'
import logs from '../../data/systemLogs.json'
import { Button } from '../ui/Button'
import { Field } from '../ui/Field'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { ApiError, api } from '../../lib/api'
import { can } from '../../lib/access'
import { formatStamp, todayIso, toIso } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'

type Row = (typeof announcement.rows)[number]
type Filters = { title: string; year: string; month: string; type: string; flag: string }
type FormState = {
  title: string
  type: string
  start: string
  end: string
  employeeStatus: string
  gender: string
  country: string[]
  province: string[]
  city: string[]
  area: string[]
  station: string[]
  department: string[]
  group: string[]
  designation: string[]
  exempted: string[]
  attachment: string
  fileName: string
  url: string
  detail: string
}

const copy = announcement
const all = copy.messages.all
const dash = copy.messages.allDash

function blankFilters(): Filters {
  return { title: '', year: all, month: all, type: all, flag: dash }
}

type ApiAnnouncement = {
  id: number; title: string; kind: string; description: string; start_date: string; end_date: string; audience: Record<string, string> | null
  exempted: string[] | null; file_name: string; added_by: string; created_at: string; updated_at?: string
}

const LONG_MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
/** "2026-09-02" as "02-September-2026", the form the Year and Month filters search in. */
const longDate = (iso: string) => { const [year, month, day] = iso.split('-'); return LONG_MONTHS[Number(month) - 1] ? `${day}-${LONG_MONTHS[Number(month) - 1]}-${year}` : iso }

function toRow(item: ApiAnnouncement): Row {
  const audience = item.audience ?? {}
  const part = (key: string, fallback = '') => audience[key] ?? fallback
  return {
    id: String(item.id), title: item.title, type: item.kind, start: longDate(item.start_date), end: longDate(item.end_date), detail: item.description,
    employeeStatus: part('employeeStatus', all), gender: part('gender', all), country: part('country', dash), province: part('province', dash), city: part('city', dash), area: part('area', dash),
    station: part('station'), department: part('department'), group: part('group'), designation: part('designation'), exempted: (item.exempted ?? []).join(', '),
    attachment: part('attachment', 'File'), fileName: item.file_name, url: part('url'),
    createdOn: formatStamp(item.created_at), createdBy: item.added_by, modifiedOn: item.updated_at && item.updated_at !== item.created_at ? formatStamp(item.updated_at) : '', modifiedBy: '',
  }
}

function blankForm(): FormState {
  const day = todayIso()
  return {
    title: '',
    type: copy.types[0],
    start: day,
    end: day,
    employeeStatus: all,
    gender: all,
    country: [],
    province: [],
    city: [],
    area: [],
    station: [],
    department: [],
    group: [],
    designation: [],
    exempted: [],
    attachment: 'File',
    fileName: '',
    url: '',
    detail: '',
  }
}

const people = [...logs.people.map((person) => person.name), 'Syed Atir Raza', 'Mah Talat Alvi', 'Muhammad Abbas Ansari', 'Muhammad Saad Naveed']
const designations = [...new Set(logs.people.map((person) => person.designation))]

function listed(value: string) {
  if (!value || value === dash || value === all) return []
  return value.split(',').map((item) => item.trim()).filter(Boolean)
}

function joined(value: string[]) {
  return value.join(', ')
}

function Audience({ label, options, value, onChange, emptyCaption }: { label: string; options: string[]; value: string[]; onChange: (value: string[]) => void; emptyCaption: string }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (event: MouseEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const shown = options.filter((option) => option.toLowerCase().includes(query.trim().toLowerCase()))
  const caption = value.length === 0 || value.length === options.length ? emptyCaption : value.join(', ')
  return (
    <div className="field mu" ref={root}>
      <span>{label}</span>
      <button type="button" className="mu-btn" aria-label={`${label} ${caption || emptyCaption}`} aria-expanded={open} onClick={() => setOpen((current) => !current)}>
        <span className="mu-caption">{caption}</span>
        <span className="mu-caret" />
      </button>
      {open ? (
        <div className="mu-menu">
          <div className="mu-actions">
            <button type="button" className="mu-clear" onClick={() => onChange([])}>Clear All Items</button>
          </div>
          <input className="input" placeholder="Search" value={query} onChange={(event) => setQuery(event.target.value)} />
          {shown.map((option) => (
            <label key={option} className="mu-item">
              <input type="checkbox" checked={value.includes(option)} onChange={() => onChange(value.includes(option) ? value.filter((item) => item !== option) : [...value, option])} />
              {option}
            </label>
          ))}
        </div>
      ) : null}
    </div>
  )
}

function ByLine({ when, who }: { when: string; who: string }) {
  if (!when && !who) return <>--</>
  return (
    <>
      {when}
      {who ? <><br /><span>{copy.messages.by} </span><button type="button" className="log-name">{who}</button></> : null}
    </>
  )
}

export function AnnouncementPage() {
  const app = useApp()
  // The server refuses writes without write/delete:announcement; buttons only follow it.
  const mayWrite = can(app.account, 'write:announcement')
  const mayDelete = can(app.account, 'delete:announcement')
  const [rows, setRows] = useState<Row[]>([])
  const reload = () => api<ApiAnnouncement[]>('/announcements').then((items) => setRows(items.map(toRow))).catch((failure) => { setRows([]); app.notify(failure instanceof ApiError ? failure.message : 'Could not load announcements.', 'bad') })
  useEffect(() => { void reload() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [filtersOpen, setFiltersOpen] = useState(true)
  const [filters, setFilters] = useState(blankFilters)
  const [draft, setDraft] = useState(blankFilters)
  const [pageIndex, setPageIndex] = useState(1)
  const [size, setSize] = useState(10)
  const [mode, setMode] = useState<'list' | 'form'>('list')
  const [editing, setEditing] = useState<string | null>(null)
  const [form, setForm] = useState(blankForm)
  const [errors, setErrors] = useState<{ title?: string; detail?: string }>({})
  const [detail, setDetail] = useState<Row | null>(null)
  const [confirmId, setConfirmId] = useState<string | null>(null)

  const matched = useMemo(() => rows.filter((row) => {
    if (filters.title.trim() && !row.title.toLowerCase().includes(filters.title.trim().toLowerCase())) return false
    if (filters.year !== all && !row.start.includes(filters.year)) return false
    if (filters.month !== all && !row.start.includes(filters.month)) return false
    if (filters.type !== all && row.type !== filters.type) return false
    if (filters.flag === copy.messages.mark && !marks[row.id]) return false
    if (filters.flag === copy.messages.unmark && marks[row.id]) return false
    return true
  }), [filters, marks, rows])

  const pages = Math.max(1, Math.ceil(matched.length / size))
  const current = Math.min(pageIndex, pages)
  const visible = matched.slice((current - 1) * size, current * size)
  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setForm((currentForm) => ({ ...currentForm, [key]: value }))

  const openForm = (row?: Row) => {
    if (!mayWrite) return
    setErrors({})
    setEditing(row?.id ?? null)
    setForm(row ? {
      title: row.title,
      type: row.type,
      start: toIso(row.start) || row.start,
      end: toIso(row.end) || row.end,
      employeeStatus: row.employeeStatus,
      gender: row.gender,
      country: listed(row.country),
      province: listed(row.province),
      city: listed(row.city),
      area: listed(row.area),
      station: listed(row.station),
      department: listed(row.department),
      group: listed(row.group),
      designation: listed(row.designation),
      exempted: listed(row.exempted),
      attachment: row.attachment,
      fileName: row.fileName,
      url: row.url,
      detail: row.detail,
    } : blankForm())
    setMode('form')
  }

  const savedAudience = () => ({
    country: joined(form.country) || dash,
    province: joined(form.province) || dash,
    city: joined(form.city) || dash,
    area: joined(form.area) || dash,
    station: joined(form.station),
    department: joined(form.department),
    group: joined(form.group),
    designation: joined(form.designation),
    exempted: joined(form.exempted),
  })

  const saveForm = () => {
    const nextErrors: { title?: string; detail?: string } = {}
    if (!form.title.trim()) nextErrors.title = copy.messages.titleRequired
    if (!form.detail.trim()) nextErrors.detail = copy.messages.detailsRequired
    setErrors(nextErrors)
    if (nextErrors.title || nextErrors.detail) return
    const start = toIso(form.start), end = toIso(form.end)
    if (!start || !end) { app.notify('Choose a valid start and end date.', 'bad'); return }
    if (end < start) { app.notify('The end date cannot be before the start date.', 'bad'); return }
    const audience = savedAudience()
    const body = {
      title: form.title.trim(), kind: form.type, description: form.detail, start_date: start, end_date: end, exempted: form.exempted, file_name: form.fileName,
      audience: { ...audience, employeeStatus: form.employeeStatus, gender: form.gender, attachment: form.attachment, url: form.url },
    }
    const request = editing ? api(`/announcements/${editing}`, { method: 'PUT', body }) : api('/announcements', { method: 'POST', body })
    request.then(() => { setMode('list'); setPageIndex(1); return reload() })
      .catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not save the announcement.', 'bad'))
  }

  if (mode === 'form' && mayWrite) {
    const places: [string, 'country' | 'province' | 'city' | 'area' | 'station' | 'department' | 'group', string[], string][] = [
      [copy.messages.country, 'country', [...logs.lookups.countryName], dash],
      [copy.messages.province, 'province', [...logs.lookups.provinceName], dash],
      [copy.messages.city, 'city', [...logs.lookups.cityName], dash],
      [copy.messages.area, 'area', [...logs.lookups.areaName], dash],
      [copy.messages.station, 'station', [...logs.lookups.stationName], ''],
      [copy.messages.department, 'department', [...logs.lookups.departmentName], ''],
      [copy.messages.group, 'group', [...logs.lookups.employeeGroup], ''],
    ]
    return (
      <Panel title={copy.title}>
        <div className="log-section">
          <span>{editing ? copy.messages.edit : copy.messages.addTitle}</span>
          <button type="button" className="log-filter" onClick={() => setMode('list')}>{copy.messages.back}</button>
        </div>
        <form className="filters" onSubmit={(event) => { event.preventDefault(); saveForm() }}>
          <Field label={copy.messages.title} name="title" type="text" value={form.title} placeholder={copy.messages.titlePlaceholder} onValue={(_name, value) => set('title', value)} />
          <Field label={copy.messages.type} name="type" value={form.type} options={copy.types} disabled={Boolean(editing)} onValue={(_name, value) => set('type', value)} />
          <Field label={copy.messages.start} name="start" type="date" value={form.start} placeholder={copy.messages.selectDate} onValue={(_name, value) => set('start', value)} />
          <Field label={copy.messages.end} name="end" type="date" value={form.end} placeholder={copy.messages.selectDate} onValue={(_name, value) => set('end', value)} />
          <Field label={copy.messages.employeeStatus} name="employeeStatus" value={form.employeeStatus} options={copy.statuses} onValue={(_name, value) => set('employeeStatus', value)} />
          <Field label={copy.messages.gender} name="gender" value={form.gender} options={copy.genders} onValue={(_name, value) => set('gender', value)} />
          {places.map(([label, key, options, emptyCaption]) => (
            <Audience key={key} label={label} options={options} value={form[key]} emptyCaption={emptyCaption} onChange={(value) => set(key, value)} />
          ))}
          <Audience label={copy.messages.designation} options={designations} value={form.designation} emptyCaption="" onChange={(value) => set('designation', value)} />
          <Audience label={copy.messages.exempted} options={people} value={form.exempted} emptyCaption="" onChange={(value) => set('exempted', value)} />
          <Field label={copy.messages.attachmentOption} name="attachment" value={form.attachment} options={copy.attachments} onValue={(_name, value) => set('attachment', value)} />
          {form.attachment === 'URL' ? (
            <Field label={copy.messages.url} name="url" type="text" value={form.url} placeholder={copy.messages.enterUrl} onValue={(_name, value) => set('url', value)} />
          ) : (
            <label className="field">
              <span>{copy.messages.attachment}</span>
              <input className="input" type="file" onChange={(event) => set('fileName', event.target.files?.[0]?.name ?? '')} />
              <em>{form.fileName || copy.messages.noFile}</em>
            </label>
          )}
          <label className="field" style={{ gridColumn: '1 / -1' }}>
            <span>{copy.messages.details}</span>
            <textarea className="input" rows={5} value={form.detail} onChange={(event) => set('detail', event.target.value)} />
          </label>
          {errors.title ? <p className="bad">{errors.title}</p> : null}
          {errors.detail ? <p className="bad">{errors.detail}</p> : null}
          <div className="filter-actions">
            <Button type="submit">{editing ? copy.messages.update : copy.messages.submit}</Button>
          </div>
        </form>
      </Panel>
    )
  }

  return (
    <Panel title={copy.title} extra={<button type="button" className="log-filter" onClick={() => setFiltersOpen((open) => !open)}><span className="log-angles" aria-hidden="true"><i /><i /></span>{copy.messages.filters}</button>}>
      {filtersOpen ? (
        <form className="filters" onSubmit={(event) => { event.preventDefault(); setFilters(draft); setPageIndex(1) }}>
          <Field label={copy.messages.title} name="title" type="text" value={draft.title} placeholder={copy.messages.typeSomething} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, title: value }))} />
          <Field label={copy.messages.year} name="year" value={draft.year} options={[all, ...copy.years]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, year: value }))} />
          <Field label={copy.messages.month} name="month" value={draft.month} options={[all, ...copy.months]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, month: value }))} />
          <Field label={copy.messages.type} name="type" value={draft.type} options={[all, ...copy.types]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, type: value }))} />
          <Field label={copy.messages.flag} name="flag" value={draft.flag} options={[dash, copy.messages.mark, copy.messages.unmark]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, flag: value }))} />
          <div className="filter-actions">
            <Button type="submit">{copy.messages.apply}</Button>
            <Button variant="ghost" onClick={() => { const cleared = blankFilters(); setDraft(cleared); setFilters(cleared); setPageIndex(1) }}>{copy.messages.clearFilters}</Button>
          </div>
        </form>
      ) : null}
      <div className="table-tools">
        <label className="show-rec">
          {copy.messages.show}
          <select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPageIndex(1) }}>
            {copy.pageSizes.map((option) => <option key={option} value={option}>{option}</option>)}
          </select>
          {copy.messages.records}
        </label>
        {mayWrite ? (
          <div className="toolbar-btns">
            <Button onClick={() => openForm()}>+ {copy.messages.addNew}</Button>
          </div>
        ) : null}
      </div>
      <div className="table-wrap">
        <table className="wide slim">
          <thead><tr>{copy.columns.map((column) => <th key={column || 'mark'}>{column}</th>)}</tr></thead>
          <tbody>
            {visible.length ? visible.map((row, index) => (
              <tr key={row.id} className={marks[row.id] ? 'marked' : undefined}>
                <td>
                  <button type="button" className={marks[row.id] ? 'mark-btn on' : 'mark-btn'} aria-label={marks[row.id] ? copy.messages.unmark : copy.messages.mark} onClick={() => setMarks((currentMarks) => ({ ...currentMarks, [row.id]: !currentMarks[row.id] }))}>
                    <svg viewBox="0 0 24 24" fill={marks[row.id] ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2"><path d="M6 3h12v18l-6-4-6 4z" /></svg>
                  </button>
                </td>
                <td>{(current - 1) * size + index + 1}</td>
                <td>{row.title}</td>
                <td>{row.start}</td>
                <td>{row.end}</td>
                <td>{row.type}</td>
                <td><ByLine when={row.createdOn} who={row.createdBy} /></td>
                <td><ByLine when={row.modifiedOn} who={row.modifiedBy} /></td>
                <td>
                  <button type="button" className="icon-hit" aria-label={copy.messages.details} onClick={() => setDetail(row)}>
                    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8"><path d="M7 3h7l5 5v13a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z" /><path d="M14 3v6h6" /></svg>
                  </button>
                </td>
                <td>
                  {mayWrite || mayDelete ? (
                    <RecordMenu token={`announcement:${row.id}`}>
                      {mayWrite ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); openForm(row) }}>{copy.messages.edit}</MenuButton> : null}
                      {mayDelete ? <MenuButton onClick={() => { app.patch({ rowMenu: null }); setConfirmId(row.id) }}>{copy.messages.delete}</MenuButton> : null}
                    </RecordMenu>
                  ) : null}
                </td>
              </tr>
            )) : <tr><td colSpan={10} className="empty">{copy.messages.noRecords}</td></tr>}
          </tbody>
        </table>
      </div>
      {matched.length ? (
        <div className="log-pager">
          <span>{copy.messages.records} {(current - 1) * size + 1} - {Math.min(current * size, matched.length)} of {matched.length}</span>
          <div>
            {Array.from({ length: pages }, (_, index) => (
              <button key={index + 1} type="button" className={current === index + 1 ? 'on' : ''} onClick={() => setPageIndex(index + 1)}>{index + 1}</button>
            ))}
            <button type="button" disabled={current === pages} onClick={() => setPageIndex(current + 1)}>{copy.messages.next}</button>
            <button type="button" disabled={current === pages} onClick={() => setPageIndex(pages)}>{copy.messages.last}</button>
          </div>
        </div>
      ) : null}
      {detail ? (
        <Modal title={copy.messages.detailsTitle} wide onClose={() => setDetail(null)}>
          <div className="filters">
            {([
              [copy.messages.gender, detail.gender],
              [copy.messages.status, detail.employeeStatus],
              [copy.messages.stations, detail.station],
              [copy.messages.departments, detail.department],
              [copy.messages.designations, detail.designation],
              [copy.messages.groups, detail.group],
              [copy.messages.exempted, detail.exempted || '--'],
            ] as const).map(([label, value]) => (
              <label key={label} className="field">
                <span>{label}</span>
                <textarea className="input" rows={label === copy.messages.gender || label === copy.messages.status ? 1 : 3} readOnly value={value} />
              </label>
            ))}
            <label className="field" style={{ gridColumn: '1 / -1' }}>
              <span>{copy.messages.details}</span>
              <textarea className="input" rows={5} readOnly value={detail.detail} />
            </label>
          </div>
        </Modal>
      ) : null}
      {confirmId && mayDelete ? (
        <Modal title={copy.messages.deleteTitle} onClose={() => setConfirmId(null)}>
          <p>{copy.messages.deleteBody}</p>
          <div className="filter-actions">
            <Button onClick={() => { api(`/announcements/${confirmId}`, { method: 'DELETE' }).then(() => reload()).catch((failure) => app.notify(failure instanceof ApiError ? failure.message : 'Could not delete.', 'bad')); setConfirmId(null) }}>{copy.messages.yes}</Button>
            <Button variant="ghost" onClick={() => setConfirmId(null)}>{copy.messages.no}</Button>
          </div>
        </Modal>
      ) : null}
    </Panel>
  )
}
