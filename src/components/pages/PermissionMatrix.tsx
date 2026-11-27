import { useMemo } from 'react'

export type Catalog = {
  verbs: { verb: string; label: string }[]
  groups: { name: string; resources: { key: string; label: string; about: string }[] }[]
  permissions: string[]
}

type Props = {
  catalog: Catalog
  /** The permissions that are on now. "*" stands for all of them. */
  value: string[]
  onChange?: (next: string[]) => void
  /** What the Role Template gives: with this, the matrix marks what was added or taken away for one person. */
  baseline?: string[]
  readOnly?: boolean
}

const has = (list: Set<string>, permission: string) => list.has('*') || list.has(permission)

/** The permissions as a table the way the menus are grouped: each row a part of the system, each column what a person may do there. */
export function PermissionMatrix({ catalog, value, onChange, baseline, readOnly }: Props) {
  const on = useMemo(() => new Set(value), [value])
  const base = useMemo(() => (baseline ? new Set(baseline) : null), [baseline])
  const editable = Boolean(onChange) && !readOnly && !on.has('*')

  const write = (next: Set<string>) => onChange?.(catalog.permissions.filter((permission) => next.has(permission)))
  const expanded = () => (on.has('*') ? new Set(catalog.permissions) : new Set(on))
  const toggle = (permission: string, checked: boolean) => {
    const next = expanded()
    if (checked) next.add(permission)
    else next.delete(permission)
    write(next)
  }
  const setMany = (permissions: string[], checked: boolean) => {
    const next = expanded()
    for (const permission of permissions) {
      if (checked) next.add(permission)
      else next.delete(permission)
    }
    write(next)
  }

  return (
    <div className="perm-matrix">
      {on.has('*') ? <p className="perm-note">Full access: every permission is on and cannot be changed.</p> : null}
      {catalog.groups.map((group) => {
        const keys = group.resources.flatMap((resource) => catalog.verbs.map((verb) => `${verb.verb}:${resource.key}`))
        const all = keys.every((key) => has(on, key))
        return (
          <table key={group.name} className="perm-table">
            <thead>
              <tr>
                <th className="perm-group">
                  {group.name}
                  {editable ? <button type="button" className="link-btn" onClick={() => setMany(keys, !all)}>{all ? 'Clear all' : 'Select all'}</button> : null}
                </th>
                {catalog.verbs.map((verb) => <th key={verb.verb} className="perm-verb">{verb.label}</th>)}
              </tr>
            </thead>
            <tbody>
              {group.resources.map((resource) => (
                <tr key={resource.key}>
                  <td><b>{resource.label}</b><span className="perm-about">{resource.about}</span></td>
                  {catalog.verbs.map((verb) => {
                    const permission = `${verb.verb}:${resource.key}`
                    const checked = has(on, permission)
                    const fromTemplate = base ? has(base, permission) : checked
                    const state = checked === fromTemplate ? '' : checked ? 'added' : 'removed'
                    return (
                      <td key={verb.verb} className={`perm-cell ${state}`} title={state === 'added' ? 'Given to this person only' : state === 'removed' ? 'Taken from this person' : ''}>
                        <input type="checkbox" aria-label={`${verb.label}: ${resource.label}`} checked={checked} disabled={!editable} onChange={(event) => toggle(permission, event.target.checked)} />
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        )
      })}
      {base ? <p className="perm-legend"><span className="perm-cell added">&nbsp;&nbsp;&nbsp;</span> given to this person only &nbsp; <span className="perm-cell removed">&nbsp;&nbsp;&nbsp;</span> taken from this person</p> : null}
    </div>
  )
}
