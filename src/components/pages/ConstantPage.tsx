import { useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { constantById, constants, type ConstantDef } from '../../data/constants'
import { CatalogTable } from '../lists/CatalogTable'
import { Panel } from '../ui/Panel'

export function ConstantPage() {
  const [params, setParams] = useSearchParams()
  const selectedId = constantById(params.get('c') ?? '')?.id ?? constants[0].id
  const def = constantById(selectedId) as ConstantDef
  const [search, setSearch] = useState('')

  const navItems = useMemo(
    () => constants.filter((item) => item.label.toLowerCase().includes(search.trim().toLowerCase())),
    [search],
  )

  return (
    <Panel title="Constant">
      <div className="const-layout">
        <nav className="const-nav" aria-label="Constants">
          <div className="const-search">
            <input className="input" value={search} placeholder="Search" aria-label="Search constants" onChange={(event) => setSearch(event.target.value)} />
            {search ? <button type="button" aria-label="Clear search" onClick={() => setSearch('')}>x</button> : null}
          </div>
          {navItems.map((item) => (
            <button key={item.id} type="button" className={item.id === selectedId ? 'active' : ''} onClick={() => setParams({ c: item.id })}>{item.label}</button>
          ))}
          {navItems.length ? null : <p className="muted">No match</p>}
        </nav>
        <CatalogTable key={def.id} def={def} />
      </div>
    </Panel>
  )
}
