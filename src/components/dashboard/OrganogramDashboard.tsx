import { useCallback, useEffect, useRef, useState, type ReactElement } from 'react'
import { api } from '../../lib/api'
import { Button } from '../ui/Button'
import { Icon } from '../ui/Icon'
import { Modal } from '../ui/Modal'
import { FilterCard, queryOf, type Selection } from './Common'
import { Loading } from '../ui/Loading'

type OrgNode = { id: number; name: string; code: string; designation: string; department: string; reports: number }

function initials(name: string) {
  return name.split(/\s+/).slice(0, 2).map((part) => part[0]?.toUpperCase() ?? '').join('')
}

/** Organogram: the reporting line (Employee Reports To) as cards; "+" loads a person's direct reports. */
export function OrganogramDashboard() {
  const [filters, setFilters] = useState<Selection>({})
  const [orientation, setOrientation] = useState<'Landscape' | 'Portrait'>('Landscape')
  const [zoom, setZoom] = useState(100)
  const [showFilters, setShowFilters] = useState(false)
  const [roots, setRoots] = useState<OrgNode[] | null>(null)
  const [kids, setKids] = useState<Record<number, OrgNode[]>>({})
  const [open, setOpen] = useState<Record<number, boolean>>({})
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const canvas = useRef<HTMLDivElement>(null)
  const query = queryOf(filters)

  const load = useCallback(async (parent?: number) => {
    const list = await api<OrgNode[]>(`/dashboard/organogram?${[parent === undefined ? '' : `parent=${parent}`, query].filter(Boolean).join('&')}`)
    return list
  }, [query])

  useEffect(() => {
    setRoots(null)
    setKids({})
    setOpen({})
    setError('')
    load().then(setRoots).catch((failure) => { setRoots([]); setError(failure instanceof Error ? failure.message : 'Could not load the organogram.') })
  }, [load])

  const toggle = async (node: OrgNode) => {
    if (open[node.id]) { setOpen({ ...open, [node.id]: false }); return }
    if (!kids[node.id]) {
      try { setKids((current) => ({ ...current, [node.id]: [] })); const list = await load(node.id); setKids((current) => ({ ...current, [node.id]: list })) } catch { return }
    }
    setOpen((current) => ({ ...current, [node.id]: true }))
  }

  const expandAll = async () => {
    setBusy(true)
    const nextKids = { ...kids }
    const nextOpen = { ...open }
    let queue = [...(roots ?? [])]
    let loaded = 0
    for (let depth = 0; depth < 6 && queue.length && loaded < 300; depth += 1) {
      const next: OrgNode[] = []
      for (const node of queue) {
        if (!node.reports || loaded >= 300) continue
        if (!nextKids[node.id]?.length) { nextKids[node.id] = await load(node.id); loaded += 1 }
        nextOpen[node.id] = true
        next.push(...nextKids[node.id])
      }
      queue = next
    }
    setKids(nextKids)
    setOpen(nextOpen)
    setBusy(false)
  }

  const print = () => {
    const win = window.open('', '_blank', 'width=1200,height=800')
    if (!win || !canvas.current) return
    win.document.write(`<!doctype html><title>Organization Chart</title>${document.head.innerHTML}<h2 style="text-align:center">Organization Chart</h2><p style="text-align:center">${new Date().toDateString()}</p>${canvas.current.outerHTML}`)
    win.document.close()
    win.focus()
    win.print()
  }

  const render = (node: OrgNode): ReactElement => (
    <li key={node.id}>
      <div className="org-card">
        <span className="org-avatar" aria-hidden="true">{initials(node.name)}</span>
        <strong>{node.designation || '--'}</strong>
        <em>{node.name} ({node.code})</em>
        {node.reports ? <button type="button" className="org-plus" aria-label={open[node.id] ? `Collapse ${node.name}` : `Expand ${node.name} (${node.reports})`} onClick={() => void toggle(node)}>{open[node.id] ? '−' : '+'}</button> : null}
      </div>
      {open[node.id] && kids[node.id]?.length ? <ul>{kids[node.id].map(render)}</ul> : null}
    </li>
  )

  return (
    <div className="dash">
      <section className="card org-card-panel">
        <header className="card-head">
          <div className="card-title"><Icon name="sitemap" /><span>Organogram</span></div>
          <div className="chart-controls">
            <Button variant="ghost" onClick={print}>PDF</Button>
            <Button variant="ghost" onClick={() => setShowFilters(true)}><Icon name="filter" /> Filter</Button>
            <div className="seg">
              {(['Landscape', 'Portrait'] as const).map((mode) => <button key={mode} type="button" className={orientation === mode ? 'active' : ''} onClick={() => setOrientation(mode)}>{mode}</button>)}
            </div>
            <Button variant="ghost" disabled={busy || !roots?.length} onClick={() => void expandAll()}>{busy ? 'Expanding…' : 'Expand'}</Button>
            <label className="zoom"><span>Zoom</span><input type="range" min="50" max="150" value={zoom} aria-label="Zoom" onChange={(event) => setZoom(Number(event.target.value))} /></label>
          </div>
        </header>
        <div className="card-body org-scroll">
          {error ? <p className="form-error" role="alert">{error}</p> : null}
          {roots === null ? <p className="muted"><Loading /></p> : roots.length ? (
            <div className={`org-tree ${orientation === 'Portrait' ? 'portrait' : 'landscape'}`} ref={canvas} style={{ transform: `scale(${zoom / 100})`, transformOrigin: 'top left' }}>
              <ul>{roots.map(render)}</ul>
            </div>
          ) : <p className="empty">No Record Found</p>}
        </div>
      </section>
      {showFilters ? (
        <Modal title="FILTERS" wide onClose={() => setShowFilters(false)}>
          <FilterCard applied={filters} extra={[['designation', 'ALL Designations']]} onApply={(next) => { setFilters(next); setShowFilters(false) }} />
        </Modal>
      ) : null}
    </div>
  )
}
