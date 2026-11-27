import { useState, type ReactNode } from 'react'
import { Button } from './Button'
import { Modal } from './Modal'

type ConfirmDialogProps = {
  title: string
  children?: ReactNode
  confirmLabel?: string
  cancelLabel?: string
  /** Shows a reason box; `reasonRequired` keeps the confirm button disabled until it is filled in. */
  reasonLabel?: string
  reasonRequired?: boolean
  /** Runs when confirmed; throw (or return a message) to keep the dialog open with that message. */
  onConfirm: (reason: string) => Promise<string | void> | string | void
  onCancel: () => void
}

/** A yes/no question (optionally with a reason) that stays open and shows the problem when the action fails. */
export function ConfirmDialog({ title, children, confirmLabel = 'Confirm', cancelLabel = 'Cancel', reasonLabel, reasonRequired = false, onConfirm, onCancel }: ConfirmDialogProps) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const missing = Boolean(reasonLabel && reasonRequired && !reason.trim())

  const run = async () => {
    if (busy || missing) return
    setBusy(true)
    setError('')
    try {
      const problem = await onConfirm(reason.trim())
      if (typeof problem === 'string' && problem) { setError(problem); setBusy(false) }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not complete the action.')
      setBusy(false)
    }
  }

  return (
    <Modal title={title} onClose={onCancel} locked={busy}>
      <form onSubmit={(event) => { event.preventDefault(); void run() }}>
        {children ? <div className="confirm-body">{children}</div> : null}
        {reasonLabel ? (
          <label className="field wide">
            <span>{reasonLabel}{reasonRequired ? <b className="req"> *</b> : null}</span>
            <textarea className="input" rows={3} maxLength={500} value={reason} onChange={(event) => setReason(event.target.value)} aria-required={reasonRequired} />
          </label>
        ) : null}
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        <div className="filter-actions">
          <Button type="submit" disabled={busy || missing}>{busy ? 'Please wait…' : confirmLabel}</Button>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>{cancelLabel}</Button>
        </div>
      </form>
    </Modal>
  )
}
