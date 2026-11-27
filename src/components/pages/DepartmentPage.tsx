import { useCallback, useEffect, useMemo, useState } from 'react'
import department from '../../data/department.json'
import { ApiError, api } from '../../lib/api'
import { downloadTemplate, headerKey, readTable, UPLOAD_ACCEPT } from '../../lib/uploads'
import { uploadInfo } from '../../data/uploads'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Field } from '../ui/Field'
import { Icon } from '../ui/Icon'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { MenuButton, RecordMenu } from '../lists/RecordMenu'
import { Loading } from '../ui/Loading'

type Row = {
  id: string
  name: string
  head: string
  code: string
  createdOn: string
  createdBy: string
  modifiedOn: string
  modifiedBy: string
  active: boolean
  description: string
}

type Filters = { name: string; head: string; status: string; flag: string }

const copy = department

function blankFilters(): Filters {
  return { name: '', head: copy.headDefault, status: copy.defaultStatus, flag: copy.messages.all }
}

function stamp(iso: string) {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  const hour = date.getHours()
  const h = hour % 12 || 12
  const min = String(date.getMinutes()).padStart(2, '0')
  return `${String(date.getDate()).padStart(2, '0')}-${months[date.getMonth()]}-${date.getFullYear()} ${h}:${min} ${hour < 12 ? 'AM' : 'PM'}`
}

type ApiDepartment = {
  id: number
  name: string
  head: string
  code: string
  description: string | null
  is_active: boolean
  created_by: string
  modified_by: string
  created_at: string
  updated_at: string
}

// The server stores timestamps in UTC without a zone marker.
const utc = (value: string) => (/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`)

function toRow(item: ApiDepartment): Row {
  return {
    id: String(item.id),
    name: item.name,
    head: item.head || '--',
    code: item.code,
    createdOn: stamp(utc(item.created_at)),
    createdBy: item.created_by,
    modifiedOn: item.modified_by ? stamp(utc(item.updated_at)) : '',
    modifiedBy: item.modified_by,
    active: item.is_active,
    description: item.description ?? '',
  }
}

const payload = (row: Pick<Row, 'name' | 'head' | 'code' | 'description' | 'active'>) => ({
  name: row.name,
  head: row.head === '--' ? '' : row.head,
  code: row.code,
  description: row.description || null,
  is_active: row.active,
})

function ByLine({ when, who }: { when: string; who: string }) {
  if (!when && !who) return <>--</>
  return (
    <>
      {when}
      {who ? <><br /><span>{copy.messages.by} </span><button type="button" className="log-name">{who}</button></> : null}
    </>
  )
}

export function DepartmentPage() {
  const app = useApp()
  const [rows, setRows] = useState<Row[]>([])
  const [loading, setLoading] = useState(true)
  const reload = useCallback(async () => {
    try {
      const items = await api<ApiDepartment[]>('/departments')
      setRows(items.map(toRow).sort((a, b) => b.id.localeCompare(a.id, undefined, { numeric: true })))
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not load departments.', 'bad')
    } finally {
      setLoading(false)
    }
  }, [])

  const importFile = async () => {
    if (!file) { app.notify('No file chosen', 'bad'); return }
    setImporting(true)
    setImportReport([])
    try {
      const info = uploadInfo('department')
      const names = new Map(info.columns.map((column) => [headerKey(column), column]))
      const table = await readTable(file)
      const header = (table[0] ?? []).map((cell) => names.get(headerKey(cell)) ?? (headerKey(cell) === 'departmenttitle' ? 'DepartmentName' : ''))
      if (!header.includes('DepartmentName')) throw new Error('The header row must include DepartmentName. Download the sample template.')
      const at = (column: string) => header.indexOf(column)
      let added = 0
      const problems: string[] = []
      for (const [line, cells] of table.slice(1).entries()) {
        if (!cells.some((cell) => cell.trim())) continue
        const value = (column: string) => (at(column) >= 0 ? (cells[at(column)] ?? '').trim() : '')
        if (value('DepartmentName').length < 2) { problems.push(`Row ${line + 2}: the department name is required`); continue }
        try {
          await api('/departments', { method: 'POST', body: { name: value('DepartmentName'), code: value('DepartmentCode'), station: value('Station'), head: value('DepartmentHead'), is_active: true } })
          added += 1
        } catch (failure) {
          problems.push(`Row ${line + 2}: ${failure instanceof ApiError ? failure.message : 'not saved'}`)
        }
      }
      await reload()
      app.notify(`${added} department(s) added${problems.length ? `, ${problems.length} skipped` : ''}.`, added || !problems.length ? 'ok' : 'bad')
      if (problems.length) setImportReport(problems)
      else { setUpload(false); setFile(null) }
    } catch (failure) {
      app.notify(failure instanceof Error ? failure.message : 'Could not read the file.', 'bad')
    } finally {
      setImporting(false)
    }
  }

  useEffect(() => { void reload() }, [reload])
  const [marks, setMarks] = useState<Record<string, boolean>>({})
  const [filtersOpen, setFiltersOpen] = useState(true)
  const [filters, setFilters] = useState(blankFilters)
  const [draft, setDraft] = useState(blankFilters)
  const [pageIndex, setPageIndex] = useState(1)
  const [size, setSize] = useState(10)
  const [mode, setMode] = useState<'list' | 'form'>('list')
  const [editing, setEditing] = useState<string | null>(null)
  const [form, setForm] = useState({ name: '', head: copy.headDefault, code: '', description: '' })
  const [errors, setErrors] = useState<{ name?: string; code?: string }>({})
  const [upload, setUpload] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [importing, setImporting] = useState(false)
  const [importReport, setImportReport] = useState<string[]>([])
  // The head is chosen from the real employees, stored as "Name (code)" (what the approval routes look up).
  const heads = useMemo(() => [copy.headDefault, ...app.employees.filter((item) => item.accountStatus === 'Active').map((item) => `${item.name} (${item.code})`).sort((a, b) => a.localeCompare(b))], [app.employees])
  const [confirmId, setConfirmId] = useState<string | null>(null)

  const matched = useMemo(() => rows.filter((row) => {
    if (filters.name.trim() && !row.name.toLowerCase().includes(filters.name.trim().toLowerCase())) return false
    if (filters.head !== copy.headDefault && row.head !== filters.head) return false
    if (filters.status === copy.messages.active && !row.active) return false
    if (filters.status === copy.messages.inactive && row.active) return false
    if (filters.flag === copy.messages.mark && !marks[row.id]) return false
    if (filters.flag === copy.messages.unmark && marks[row.id]) return false
    return true
  }), [filters, marks, rows])

  const pages = Math.max(1, Math.ceil(matched.length / size))
  const current = Math.min(pageIndex, pages)
  const visible = matched.slice((current - 1) * size, current * size)

  const openForm = (row?: Row) => {
    setErrors({})
    setEditing(row?.id ?? null)
    setForm({
      name: row?.name ?? '',
      head: row && row.head !== '--' ? row.head : copy.headDefault,
      code: row?.code ?? '',
      description: row?.description ?? '',
    })
    setMode('form')
  }

  const setActive = async (row: Row, active: boolean) => {
    try {
      await api(`/departments/${row.id}`, { method: 'PUT', body: payload({ ...row, active }) })
      await reload()
      app.notify(active ? 'Department activated.' : 'Department marked inactive.')
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not update the department.', 'bad')
    }
  }

  const remove = async (row: Row) => {
    if (!await app.confirm({ title: 'Delete department', message: `Delete "${row.name}"? This cannot be undone.`, confirmLabel: 'Delete' })) return
    try {
      await api(`/departments/${row.id}`, { method: 'DELETE' })
      await reload()
      app.notify('Department deleted.')
    } catch (error) {
      app.notify(error instanceof ApiError ? error.message : 'Could not delete the department.', 'bad')
    }
  }

  const saveForm = async () => {
    const nextErrors: { name?: string; code?: string } = {}
    if (!form.name.trim()) nextErrors.name = copy.messages.titleRequired
    if (!form.code.trim()) nextErrors.code = copy.messages.codeRequired
    setErrors(nextErrors)
    if (nextErrors.name || nextErrors.code) return
    const head = form.head === copy.headDefault ? '--' : form.head
    const body = payload({ name: form.name.trim(), head, code: form.code.trim(), description: form.description.trim(), active: rows.find((row) => row.id === editing)?.active ?? true })
    try {
      await api(editing ? `/departments/${editing}` : '/departments', { method: editing ? 'PUT' : 'POST', body })
      await reload()
      app.notify(editing ? 'Department updated.' : 'Department added.')
      setMode('list')
      setPageIndex(1)
    } catch (error) {
      const message = error instanceof ApiError ? error.message : 'Could not save the department.'
      setErrors(/code/i.test(message) ? { code: message } : { name: message })
    }
  }

  if (mode === 'form') {
    return (
      <Panel title={copy.title}>
        <div className="log-section">
          <span>{editing ? copy.messages.edit : copy.messages.addTitle}</span>
          <button type="button" className="log-filter" onClick={() => setMode('list')}><Icon name="chevron-right" />{copy.messages.back}</button>
        </div>
        <form className="filters" onSubmit={(event) => { event.preventDefault(); saveForm() }}>
          <Field label={copy.messages.title} name="name" type="text" value={form.name} placeholder={copy.messages.titlePlaceholder} onValue={(_name, value) => setForm((currentForm) => ({ ...currentForm, name: value }))} />
          <Field label={copy.messages.departmentHead} name="head" value={form.head} options={heads} onValue={(_name, value) => setForm((currentForm) => ({ ...currentForm, head: value }))} />
          <Field label={copy.messages.code} name="code" type="text" value={form.code} onValue={(_name, value) => setForm((currentForm) => ({ ...currentForm, code: value }))} />
          <label className="field" style={{ gridColumn: '1 / -1' }}>
            <span>{copy.messages.description}</span>
            <textarea className="input" rows={4} value={form.description} onChange={(event) => setForm((currentForm) => ({ ...currentForm, description: event.target.value }))} />
          </label>
          {errors.name ? <p className="bad">{errors.name}</p> : null}
          {errors.code ? <p className="bad">{errors.code}</p> : null}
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
          <Field label={copy.messages.departmentName} name="name" type="text" value={draft.name} placeholder={copy.messages.typeSomething} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, name: value }))} />
          <Field label={copy.messages.departmentHead} name="head" value={draft.head} options={heads} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, head: value }))} />
          <Field label={copy.messages.status} name="status" value={draft.status} options={[copy.messages.all, copy.messages.active, copy.messages.inactive]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, status: value }))} />
          <Field label={copy.messages.flag} name="flag" value={draft.flag} options={[copy.messages.all, copy.messages.mark, copy.messages.unmark]} onValue={(_name, value) => setDraft((currentDraft) => ({ ...currentDraft, flag: value }))} />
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
        <div className="toolbar-btns">
          <Button variant="ghost" onClick={() => { setFile(null); setImportReport([]); setUpload(true) }}><Icon name="upload" /> {copy.messages.uploadExcel}</Button>
          <Button onClick={() => openForm()}>+ {copy.messages.addNew}</Button>
        </div>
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
                <td>{row.name}</td>
                <td>{row.head || '--'}</td>
                <td>{row.code}</td>
                <td><ByLine when={row.createdOn} who={row.createdBy} /></td>
                <td><ByLine when={row.modifiedOn} who={row.modifiedBy} /></td>
                <td>{row.active ? <span className="ok"><Icon name="check" /></span> : '--'}</td>
                <td>
                  <RecordMenu token={`department:${row.id}`}>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); openForm(row) }}>{copy.messages.edit}</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); setConfirmId(row.id) }}>{copy.messages.inactive}</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void setActive(row, true) }}>{copy.messages.active}</MenuButton>
                    <MenuButton onClick={() => { app.patch({ rowMenu: null }); void remove(row) }}>Delete</MenuButton>
                  </RecordMenu>
                </td>
              </tr>
            )) : <tr><td colSpan={9} className="empty">{loading ? <Loading /> : copy.messages.noRecords}</td></tr>}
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
      {upload ? (
        <Modal title={copy.messages.uploadTitle} onClose={() => setUpload(false)} locked={importing}>
          <label className="field">
            <span>{copy.messages.chooseFile}</span>
            <input className="input" type="file" accept={UPLOAD_ACCEPT} onChange={(event) => { setFile(event.target.files?.[0] ?? null); setImportReport([]) }} />
            <em>{file?.name || copy.messages.noFile}</em>
          </label>
          {importReport.length ? <ul className="upload-report" role="status">{importReport.slice(0, 30).map((line) => <li key={line}>{line}</li>)}</ul> : null}
          <div className="filter-actions">
            <Button variant="ghost" onClick={() => void downloadTemplate('department', uploadInfo('department').file).catch((failure) => app.notify(failure instanceof Error ? failure.message : 'Could not download the template.', 'bad'))}>{copy.messages.downloadTemplate}</Button>
            <Button disabled={importing} onClick={() => void importFile()}>{importing ? 'Saving…' : copy.messages.save}</Button>
          </div>
        </Modal>
      ) : null}
      {confirmId ? (
        <Modal title={copy.messages.inactiveTitle} onClose={() => setConfirmId(null)}>
          <p>{copy.messages.inactiveBody}</p>
          <p>{copy.messages.confirmHint}</p>
          <div className="filter-actions">
            <Button onClick={() => { const target = rows.find((row) => row.id === confirmId); setConfirmId(null); if (target) void setActive(target, false) }}>{copy.messages.yes}</Button>
            <Button variant="ghost" onClick={() => setConfirmId(null)}>{copy.messages.no}</Button>
          </div>
        </Modal>
      ) : null}
    </Panel>
  )
}
