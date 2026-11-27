import { useEffect, useState } from 'react'
import type { ListItem } from '../../types'
import { canOpen } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { Button, ButtonLink } from '../ui/Button'
import { DataTable } from '../ui/DataTable'
import { FilterToggle, PageSize } from '../ui/Feedback'
import { Modal } from '../ui/Modal'
import { Panel } from '../ui/Panel'
import { Pager } from '../attendance/Shared'
import { MenuButton, RecordMenu } from './RecordMenu'

type MasterListProps = {
  item: ListItem
  listKey: string
}

function isAdd(action: string) {
  return /^(add|apply|create)\b/i.test(action)
}

function isUpload(action: string) {
  return /upload/i.test(action)
}

function isExport(action: string) {
  return /export|preview|pdf|excel/i.test(action) && !isUpload(action)
}

export function MasterList({ item, listKey }: MasterListProps) {
  const app = useApp()
  const [tab, setTab] = useState(item.tabs?.[0] ?? '')
  const [upload, setUpload] = useState(false)
  const [fileName, setFileName] = useState('')
  const [notice, setNotice] = useState('')
  const statusAt = item.columns.findIndex((column) => column === 'Status')
  const { loadList } = app
  useEffect(() => { loadList(listKey, statusAt) }, [listKey])
  const query = (app.listQuery[listKey] || '').trim().toLowerCase()
  const rows = app.lists[listKey] ?? []
  const matched = rows
    .map((cells, index) => ({ cells, index }))
    .filter((row) => !query || row.cells.join(' ').toLowerCase().includes(query))
  const shown = tab.toLowerCase().includes('unsched') ? [] : matched
  const size = app.sizes[listKey] ?? 10
  const [page, setPage] = useState(1)
  const pages = Math.max(1, Math.ceil(shown.length / size))
  const current = Math.min(page, pages)
  const visible = shown.slice((current - 1) * size, current * size)

  const exportRows = (name = item.id) => {
    app.download(`${name}.csv`, [item.columns, ...visible.map((row) => row.cells)])
  }

  const setStatus = (index: number, value: string) => {
    if (statusAt < 0) return
    app.setListCell(listKey, index, statusAt, value)
  }

  const runAction = (action: string) => {
    if (isUpload(action)) {
      setFileName('')
      setUpload(true)
      return
    }
    if (/view report/i.test(action) && item.reportHref) return
    if (isExport(action)) {
      exportRows(action.toLowerCase().includes('template') ? `${item.id}-template` : item.id)
      return
    }
    if (isAdd(action)) {
      app.openModal({ type: 'master', listKey, title: action, fields: item.fields })
      return
    }
    if (action === 'Clear Front' || action === 'Clear Back') {
      const column = item.columns.indexOf(action === 'Clear Front' ? 'Front' : 'Back')
      if (column >= 0) rows.forEach((_row, index) => app.setListCell(listKey, index, column, '--'))
      setNotice(`${action} cleared the ${action === 'Clear Front' ? 'front' : 'back'} of the card template.`)
      return
    }
    if (action === 'Apply to All') {
      const column = item.columns.indexOf('Applied')
      if (column >= 0) rows.forEach((_row, index) => app.setListCell(listKey, index, column, 'All active employees'))
      setNotice('The card template is applied to all active employees on this screen.')
      return
    }
    if (statusAt >= 0 && /run payroll|process|ok|repost|apply penalty/i.test(action)) {
      const open = rows.findIndex((row) => row[statusAt] === 'Pending' || row[statusAt] === 'Open')
      if (open >= 0) {
        setStatus(open, action.toLowerCase().includes('ok') || /run payroll|process/i.test(action) ? 'Approved' : 'Processed')
        setNotice(`${action} updated the open row on this screen.`)
        return
      }
    }
    setNotice(`${action} is available on this screen. Nothing else changed.`)
  }

  return (
    <Panel title={item.label} extra={<FilterToggle onClick={() => app.toggleFilters(listKey)} />}>
      {item.tabs?.length ? (
        <div className="log-tabs inner-nav">
          {item.tabs.map((name) => (
            <button key={name} type="button" className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{name}</button>
          ))}
        </div>
      ) : null}
      {app.openFilters[listKey] !== false ? (
        <form
          className="filters"
          style={{ gridTemplateColumns: 'minmax(0, 1fr) auto auto', alignItems: 'end' }}
          onSubmit={(event) => {
            event.preventDefault()
            const data = new FormData(event.currentTarget)
            app.setListQuery(listKey, String(data.get('q') ?? ''))
          }}
        >
          <label className="field">
            <span>Search</span>
            <input key={app.listQuery[listKey] || ''} className="input" name="q" defaultValue={app.listQuery[listKey] || ''} placeholder="Type something" />
          </label>
          <Button type="submit">Apply</Button>
          <Button variant="ghost" onClick={() => app.setListQuery(listKey, '')}>Clear Filters</Button>
        </form>
      ) : null}
      <div className="table-tools">
        <PageSize value={app.sizes[listKey] ?? 10} onChange={(size) => app.setPageSize(listKey, size)} />
        <div className="toolbar-btns">
          {item.actions.filter((action) => !(/view report/i.test(action) && item.reportHref && !canOpen(app.account, 'reports', 'report'))).map((action) => (
            /view report/i.test(action) && item.reportHref ? (
              <ButtonLink key={action} to={item.reportHref} variant="ghost">{action}</ButtonLink>
            ) : (
              <Button key={action} variant={isAdd(action) ? undefined : 'ghost'} onClick={() => runAction(action)}>{action}</Button>
            )
          ))}
        </div>
      </div>
      {notice ? <p className="muted">{notice}</p> : null}
      <DataTable
        columns={[...item.columns, 'Action']}
        rows={visible.map((row) => [
          ...row.cells,
          <RecordMenu key={row.index} token={`list:${listKey}:${row.index}`}>
            <MenuButton onClick={() => app.openModal({ type: 'master', listKey, title: item.label, fields: item.fields, edit: { index: row.index, cells: row.cells } })}>Edit</MenuButton>
            <MenuButton onClick={() => app.openModal({
              type: 'view',
              title: item.label,
              rows: item.columns.map((column, columnIndex) => [column, row.cells[columnIndex] || '--']),
            })}>View</MenuButton>
            <MenuButton onClick={() => { app.patch({ rowMenu: null }); void app.confirm({ title: 'Delete record', message: 'Delete this record? This cannot be undone.', confirmLabel: 'Delete' }).then((yes) => { if (yes) app.removeListRow(listKey, row.index) }) }}>Delete</MenuButton>
            {statusAt >= 0 && row.cells[statusAt] === 'Pending' ? (
              <MenuButton onClick={() => setStatus(row.index, 'Approved')}>Approve</MenuButton>
            ) : null}
            {statusAt >= 0 && row.cells[statusAt] === 'Pending' ? (
              <MenuButton onClick={() => setStatus(row.index, 'Rejected')}>Reject</MenuButton>
            ) : null}
          </RecordMenu>,
        ])}
        empty="No Record Found"
      />
      <Pager page={current} size={size} total={shown.length} onPage={setPage} />
      {upload ? (
        <Modal title={item.label} onClose={() => setUpload(false)}>
          <label className="field">
            <span>Choose File</span>
            <input className="input" type="file" onChange={(event) => setFileName(event.target.files?.[0]?.name ?? '')} />
            <em>{fileName || 'No file chosen'}</em>
          </label>
          <div className="filter-actions">
            <Button variant="ghost" onClick={() => app.download(`${item.id}-template.csv`, [item.columns])}>Download Sample Template</Button>
            <Button onClick={() => {
              if (!fileName) {
                setNotice('No file chosen')
                return
              }
              setNotice(`${fileName} is kept with this screen. Rows are not created from the workbook.`)
              setUpload(false)
            }}>Save</Button>
          </div>
        </Modal>
      ) : null}
    </Panel>
  )
}
