import { useState } from 'react'
import { toIso } from '../../lib/dates'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { ConfirmDialog } from '../ui/ConfirmDialog'
import { Field } from '../ui/Field'
import { KeyValue } from '../ui/Feedback'
import { Modal } from '../ui/Modal'

/** The open dialog (if any) and, above it, the question the app is asking. */
export function ModalHost() {
  const { ask, answerAsk } = useApp()
  return (
    <>
      <ModalContent />
      {ask ? (
        <ConfirmDialog
          title={ask.title} confirmLabel={ask.confirmLabel ?? (ask.kind === 'prompt' ? 'Save' : 'Confirm')} reasonLabel={ask.kind === 'prompt' ? ask.label : undefined} reasonRequired
          onConfirm={(text) => answerAsk(ask.kind === 'prompt' ? text : true)} onCancel={() => answerAsk(ask.kind === 'prompt' ? null : false)}
        >
          {ask.message ? <p>{ask.message}</p> : null}
        </ConfirmDialog>
      ) : null}
    </>
  )
}

function ModalContent() {
  const { modal } = useApp()
  if (!modal) return null
  if (modal.type === 'master') return <MasterModal key={modal.listKey} />
  if (modal.type === 'view') return <ViewModal key={modal.title} />
  return null
}

/** Columns that hold a day (Date, Start, End, Due) get a date picker and are stored as yyyy-mm-dd, which every report and the holiday calendar read. */
const isDayField = (field: string) => /^(date|start|end|due|from|to)( date)?$/i.test(field.trim())

function MasterModal() {
  const app = useApp()
  const modal = app.modal
  if (modal?.type !== 'master') return null
  const editing = modal.edit
  const [values, setValues] = useState<Record<string, string>>(() => (
    editing ? Object.fromEntries(modal.fields.map((field, index) => {
      const raw = editing.cells[index] === '--' ? '' : editing.cells[index] ?? ''
      return [field, isDayField(field) ? toIso(raw) || raw : raw]
    })) : {}
  ))
  const [error, setError] = useState('')
  const addTitle = /^add/i.test(modal.title) ? modal.title : `Add ${modal.title}`
  const submit = () => {
    const badDay = modal.fields.find((field) => isDayField(field) && values[field] && !/^\d{4}-\d{2}-\d{2}$/.test(values[field]))
    if (badDay) { setError(`${badDay} must be a valid date. Pick it from the calendar.`); return }
    const cells = modal.fields.map((field) => values[field] || '')
    if (editing) app.replaceListRow(modal.listKey, editing.index, cells)
    else app.addListRow(modal.listKey, cells)
  }
  return (
    <Modal title={editing ? `Edit ${modal.title.replace(/^add\s+(new\s+)?/i, '')}` : addTitle} onClose={app.closeModal}>
      <form onSubmit={(event) => { event.preventDefault(); submit() }}>
        <div className="form-grid">
          {modal.fields.map((field) => (
            <Field key={field} label={field} name={field} type={isDayField(field) ? 'date' : 'text'} value={values[field] || ''} placeholder={field} onValue={(name, value) => { setError(''); setValues((current) => ({ ...current, [name]: value })) }} />
          ))}
        </div>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <Actions label={editing ? 'Update' : 'Save'} />
      </form>
    </Modal>
  )
}

function ViewModal() {
  const app = useApp()
  const modal = app.modal
  if (modal?.type !== 'view') return null
  return (
    <Modal title={modal.title} wide onClose={app.closeModal}>
      <KeyValue rows={modal.rows} />
      <div className="filter-actions"><Button variant="ghost" onClick={app.closeModal}>Close</Button></div>
    </Modal>
  )
}

function Actions({ label }: { label: string }) {
  const { closeModal } = useApp()
  return (
    <div className="filter-actions">
      <Button type="submit">{label}</Button>
      <Button variant="ghost" onClick={closeModal}>Cancel</Button>
    </div>
  )
}
