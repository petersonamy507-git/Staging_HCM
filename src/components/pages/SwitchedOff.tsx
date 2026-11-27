import { useState } from 'react'
import tenant from '../../data/tenant.json'
import { Panel } from '../ui/Panel'

const off = tenant.off.filter((item) => item.id !== 'recruitment')

export function SwitchedOff({ module }: { module: 'recruitment' | 'others' }) {
  const [picked, setPicked] = useState(module === 'recruitment' ? 'recruitment' : off[0].id)
  const current = tenant.off.find((item) => item.id === picked) ?? tenant.off[0]
  return (
    <Panel title={module === 'recruitment' ? 'Recruitment' : 'Others'}>
      {module === 'others' ? (
        <div className="log-tabs inner-nav">
          {off.map((item) => (
            <button key={item.id} type="button" className={picked === item.id ? 'active' : ''} onClick={() => setPicked(item.id)}>{item.label}</button>
          ))}
        </div>
      ) : null}
      <p>{current.label} is switched off for {tenant.company}.</p>
      <p className="muted">The company flag is off and this role has no forms for it, so its screens stay hidden. {current.connects}.</p>
    </Panel>
  )
}
