import { useState } from 'react'
import { ruleFor } from '../../lib/inputRules'
import { Button } from './Button'
import { MultiFilter } from './MultiSelect'

export type FieldConfig = {
  label: string
  name: string
  type?: 'text' | 'date' | 'select' | 'multi'
  value?: string
  options?: string[]
  placeholder?: string
  disabled?: boolean
}

type FieldProps = FieldConfig & {
  onValue?: (name: string, value: string) => void
}

/** A filter that takes several values: the form reads them from a hidden field as one text, "Karachi|Lahore". The first option is the "everything" one. */
function MultiField({ label, name, value = '', options = [] }: FieldConfig) {
  const [all = '--ALL--', ...choices] = options
  const [chosen, setChosen] = useState(value || all)
  return (
    <div className="field"><span>{label}</span>
      <MultiFilter label={label} all={all} value={chosen} options={choices} onChange={setChosen} />
      <input type="hidden" name={name} value={chosen} />
    </div>
  )
}

export function Field({ label, name, type = 'select', value = '', options = [], placeholder = '', disabled, onValue }: FieldProps) {
  const rule = type === 'text' ? ruleFor(name, label) : undefined
  const controlProps = onValue
    ? { value, onChange: (event: { target: { value: string } }) => onValue(name, rule ? rule(event.target.value) : event.target.value) }
    : { defaultValue: value, ...(rule ? { onInput: (event: { currentTarget: { value: string } }) => { const clean = rule(event.currentTarget.value); if (clean !== event.currentTarget.value) event.currentTarget.value = clean } } : {}) }
  const control = type === 'select' ? (
    <select className="input" name={name} disabled={disabled} {...controlProps}>
      {options.map((option) => <option key={option} value={option}>{option}</option>)}
    </select>
  ) : (
    <input className="input" name={name} type={type} placeholder={placeholder} disabled={disabled} {...controlProps} />
  )
  return <label className="field"><span>{label}</span>{control}</label>
}

type FilterFormProps = {
  fields: FieldConfig[]
  onApply: (values: Record<string, string>) => void
  onClear?: () => void
  clearLabel?: string
  submitLabel?: string
  /** After Apply (and Clear) the boxes show the `value` of each field again: pass the standard values there. */
  resetAfterApply?: boolean
}

export function FilterForm({ fields, onApply, onClear, clearLabel = 'Clear Filters', submitLabel = 'Apply', resetAfterApply = false }: FilterFormProps) {
  const [round, setRound] = useState(0)  // a new round draws the boxes afresh, with their standard values
  return (
    <form
      key={round}
      onSubmit={(event) => {
        event.preventDefault()
        onApply(Object.fromEntries(new FormData(event.currentTarget).entries()) as Record<string, string>)
        if (resetAfterApply) setRound((current) => current + 1)
      }}
    >
      <div className="filters">
        {fields.map((field) => (field.type === 'multi' ? <MultiField key={field.name} {...field} /> : <Field key={field.name} {...field} />))}
      </div>
      <div className="filter-actions">
        <Button type="submit">{submitLabel}</Button>
        {onClear ? <Button variant="ghost" onClick={() => { onClear(); if (resetAfterApply) setRound((current) => current + 1) }}>{clearLabel}</Button> : null}
      </div>
    </form>
  )
}
