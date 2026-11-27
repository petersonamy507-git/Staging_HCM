import { useCallback, useEffect, useMemo, useState } from 'react'
import { api, ApiError } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Pager } from '../attendance/Shared'
import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'

type Column = { name: string; type: string; pk: boolean; nullable: boolean; secret: boolean; json: boolean; auto: boolean }
type TableInfo = { name: string; columns: number; rows: number | null; keyed: boolean }
type Cell = string | number | boolean | null | Record<string, unknown> | unknown[]
type TableRows = { name: string; columns: Column[]; total: number; page: number; size: number; rows: Record<string, Cell>[] }

const fail = (failure: unknown, fallback: string) => (failure instanceof ApiError ? failure.message : fallback)
const text = (value: Cell) => (value === null ? '' : typeof value === 'object' ? JSON.stringify(value) : String(value))
const shown = (value: Cell) => { const full = text(value); return full.length > 80 ? `${full.slice(0, 80)}…` : full }

/** Add or change one row: a box per column, the key of an existing row fixed, hidden columns locked. */
function RowForm({ table, columns, row, onClose, onSaved }: { table: string; columns: Column[]; row: Record<string, Cell> | null; onClose: () => void; onSaved: () => void }) {
  const app = useApp()
  const [values, setValues] = useState<Record<string, string>>(() => Object.fromEntries(columns.map((column) => [column.name, row ? text(row[column.name]) : ''])))
  const [nulls, setNulls] = useState<Record<string, boolean>>(() => Object.fromEntries(columns.map((column) => [column.name, row ? row[column.name] === null : column.nullable])))
  const [busy, setBusy] = useState(false)
  const save = async () => {
    const changed: Record<string, string | null> = {}
    for (const column of columns) {
      if (column.secret || (row && column.pk)) continue
      const was = row ? text(row[column.name]) : ''
      const wasNull = row ? row[column.name] === null : true
      const nowNull = nulls[column.name]
      if (row ? (nowNull !== wasNull || (!nowNull && values[column.name] !== was)) : (!nowNull && !(column.auto && values[column.name] === '') && (values[column.name] !== '' || !column.nullable))) changed[column.name] = nowNull ? null : values[column.name]
    }
    setBusy(true)
    try {
      if (row) {
        if (!Object.keys(changed).length) { app.notify('Nothing was changed.', 'warn'); setBusy(false); return }
        await api(`/developer/tables/${table}/rows`, { method: 'PUT', body: { key: Object.fromEntries(columns.filter((column) => column.pk).map((column) => [column.name, text(row[column.name])])), values: changed } })
      } else await api(`/developer/tables/${table}/rows`, { method: 'POST', body: { values: changed } })
      app.notify(row ? 'Row saved.' : 'Row added.')
      onSaved()
      onClose()
    } catch (failure) { app.notify(fail(failure, 'Could not save the row.'), 'bad') } finally { setBusy(false) }
  }
  return (
    <Modal title={`${row ? 'Edit' : 'Add'} row · ${table}`} wide onClose={onClose} locked={busy}>
      <div className="db-form">
        {columns.map((column) => {
          const locked = column.secret || Boolean(row && column.pk)
          return (
            <label className="field" key={column.name}>
              <span>{column.name} <small className="muted">{column.type}{column.pk ? ' · key' : ''}{column.nullable ? '' : ' · required'}</small></span>
              {column.json || values[column.name].length > 120 ? (
                <textarea className="input" rows={3} disabled={locked} value={values[column.name]} onChange={(event) => { setValues({ ...values, [column.name]: event.target.value }); setNulls({ ...nulls, [column.name]: false }) }} />
              ) : (
                <input className="input" disabled={locked} value={values[column.name]} placeholder={column.auto && !row ? 'automatic' : ''} onChange={(event) => { setValues({ ...values, [column.name]: event.target.value }); setNulls({ ...nulls, [column.name]: false }) }} />
              )}
              {column.nullable && !locked ? <label className="check"><input type="checkbox" checked={nulls[column.name]} onChange={(event) => setNulls({ ...nulls, [column.name]: event.target.checked })} /> empty (NULL)</label> : null}
            </label>
          )
        })}
      </div>
      <div className="filter-actions"><Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save'}</Button><Button variant="ghost" disabled={busy} onClick={onClose}>Cancel</Button></div>
    </Modal>
  )
}

/** Organization > Database (developer only): every table of the database, with its rows, and add / change / delete. Hidden columns (passwords) are masked and locked. */
export function DatabasePage() {
  const app = useApp()
  const [tables, setTables] = useState<TableInfo[]>([])
  const [filter, setFilter] = useState('')
  const [name, setName] = useState('')
  const [data, setData] = useState<TableRows | null>(null)
  const [page, setPage] = useState(1)
  const [size, setSize] = useState(25)
  const [search, setSearch] = useState('')
  const [applied, setApplied] = useState('')
  const [loading, setLoading] = useState(false)
  const [form, setForm] = useState<{ row: Record<string, Cell> | null } | null>(null)
  const [peek, setPeek] = useState<{ column: string; value: string } | null>(null)

  useEffect(() => { api<TableInfo[]>('/developer/tables').then(setTables).catch((failure) => app.notify(fail(failure, 'Could not list the tables.'), 'bad')) }, [app.notify]) // eslint-disable-line react-hooks/exhaustive-deps
  const load = useCallback(async (table: string, at: number, per: number, q: string) => {
    if (!table) return
    setLoading(true)
    try { setData(await api<TableRows>(`/developer/tables/${table}?page=${at}&size=${per}&q=${encodeURIComponent(q)}`)) } catch (failure) { app.notify(fail(failure, 'Could not read the table.'), 'bad') } finally { setLoading(false) }
  }, [app.notify]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { void load(name, page, size, applied) }, [name, page, size, applied, load])

  const shownTables = useMemo(() => tables.filter((table) => table.name.includes(filter.trim().toLowerCase())), [tables, filter])
  const keyOf = (row: Record<string, Cell>) => Object.fromEntries((data?.columns ?? []).filter((column) => column.pk).map((column) => [column.name, text(row[column.name])]))
  const remove = async (row: Record<string, Cell>) => {
    if (!data) return
    if (!await app.confirm({ title: 'Delete row', message: `Delete this row of ${data.name} (${Object.entries(keyOf(row)).map(([key, value]) => `${key} ${value}`).join(', ')})? This changes the database directly and cannot be undone.`, confirmLabel: 'Delete' })) return
    try { await api(`/developer/tables/${data.name}/rows/delete`, { method: 'POST', body: { key: keyOf(row) } }); app.notify('Row deleted.'); void load(name, page, size, applied) } catch (failure) { app.notify(fail(failure, 'Could not delete the row.'), 'bad') }
  }
  const pick = (next: string) => { setName(next); setPage(1); setSearch(''); setApplied(''); setData(null) }

  return (
    <Panel title="Database">
      <div className="db">
        <aside className="db-tables">
          <input className="input" placeholder="Find a table" aria-label="Find a table" value={filter} onChange={(event) => setFilter(event.target.value)} />
          <ul>{shownTables.map((table) => <li key={table.name}><button type="button" className={table.name === name ? 'on' : ''} onClick={() => pick(table.name)}>{table.name}<small>{table.rows ?? '–'}</small></button></li>)}</ul>
        </aside>
        <div className="db-rows">
          {!name ? <p className="empty">Choose a table on the left. Everything here is the database itself: changes are saved at once and each one is written to the audit log.</p> : (
            <>
              <div className="table-tools">
                <form className="db-search" onSubmit={(event) => { event.preventDefault(); setPage(1); setApplied(search) }}>
                  <input className="input" placeholder={`Search ${name}`} aria-label="Search the table" value={search} onChange={(event) => setSearch(event.target.value)} />
                  <Button variant="ghost" type="submit">Search</Button>
                </form>
                <div className="toolbar-btns">
                  <label className="show-rec">Show<select className="input mini" value={size} onChange={(event) => { setSize(Number(event.target.value)); setPage(1) }}>{[25, 50, 100, 200].map((option) => <option key={option}>{option}</option>)}</select>Records</label>
                  <Button disabled={!data} onClick={() => setForm({ row: null })}>+ Add row</Button>
                </div>
              </div>
              <div className="table-wrap">
                <table className="wide db-table">
                  <thead><tr><th />{(data?.columns ?? []).map((column) => <th key={column.name} title={column.type}>{column.name}{column.pk ? ' 🔑' : ''}</th>)}</tr></thead>
                  <tbody>
                    {(data?.rows ?? []).map((row, index) => (
                      <tr key={index}>
                        <td className="db-actions">
                          {data?.columns.some((column) => column.pk) ? <><button type="button" className="link-btn" onClick={() => setForm({ row })}>Edit</button><button type="button" className="link-btn" onClick={() => void remove(row)}>Delete</button></> : null}
                        </td>
                        {data?.columns.map((column) => <td key={column.name} className={row[column.name] === null ? 'db-null' : ''} onClick={() => text(row[column.name]).length > 80 && setPeek({ column: column.name, value: text(row[column.name]) })}>{row[column.name] === null ? 'NULL' : shown(row[column.name])}</td>)}
                      </tr>
                    ))}
                    {data && !data.rows.length ? <tr><td colSpan={data.columns.length + 1} className="empty">No rows.</td></tr> : null}
                    {loading && !data ? <tr><td className="empty">Loading…</td></tr> : null}
                  </tbody>
                </table>
              </div>
              {data ? <Pager page={page} size={size} total={data.total} onPage={setPage} /> : null}
            </>
          )}
        </div>
      </div>
      {form && data ? <RowForm table={data.name} columns={data.columns} row={form.row} onClose={() => setForm(null)} onSaved={() => { void load(name, page, size, applied); api<TableInfo[]>('/developer/tables').then(setTables).catch(() => undefined) }} /> : null}
      {peek ? <Modal title={peek.column} wide onClose={() => setPeek(null)}><pre className="db-peek">{peek.value}</pre></Modal> : null}
    </Panel>
  )
}
