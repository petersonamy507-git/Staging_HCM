import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import type { SettingField } from '../../types'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Panel } from '../ui/Panel'

type FieldsProps = {
  id: string
  fields: SettingField[]
  className?: string
  intro?: ReactNode
}

export function SettingsFields({ id, fields, className = 'report-form', intro }: FieldsProps) {
  const { settings, saveSettings, loadSettings } = useApp()
  useEffect(() => { loadSettings(id) }, [id])
  const saved = settings[id] ?? {}
  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    saveSettings(id, Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>)
  }
  return (
    // Remount once the saved values arrive so the inputs show them.
    <form className={className} onSubmit={onSubmit} key={settings[id] ? 'ready' : 'loading'}>
      {intro}
      {fields.map(([label, type, seed]) => {
        const value = saved[label] ?? (Array.isArray(seed) ? seed[0] : seed)
        return (
          <label className="field" key={label}>
            <span>{label}</span>
            {type === 'select' && Array.isArray(seed) ? (
              <select className="input" name={label} defaultValue={value}>
                {seed.map((option) => <option key={option} value={option}>{option}</option>)}
              </select>
            ) : (
              <input className="input" name={label} defaultValue={value} />
            )}
          </label>
        )
      })}
      <div><Button type="submit">Save</Button></div>
    </form>
  )
}

export function SettingsForm({ id, title, blurb, fields, tabs = [], actions = [] }: { id: string; title: string; blurb: string; fields: SettingField[]; tabs?: string[]; actions?: string[] }) {
  const [tab, setTab] = useState(tabs[0] ?? '')
  return (
    <Panel title={title}>
      {tabs.length ? (
        <div className="log-tabs inner-nav">
          {tabs.map((name) => (
            <button key={name} type="button" className={tab === name ? 'active' : ''} onClick={() => setTab(name)}>{name}</button>
          ))}
        </div>
      ) : null}
      <SettingsFields id={id} fields={fields} intro={blurb ? <p className="muted">{blurb}</p> : null} />
      {actions.length ? (
        <div className="toolbar-btns">
          {actions.filter((action) => action !== 'Save').map((action) => <Button key={action} variant="ghost" type="button">{action}</Button>)}
        </div>
      ) : null}
    </Panel>
  )
}
