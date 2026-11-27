import { Button } from '../ui/Button'
import { Modal } from '../ui/Modal'

export type Letter = {
  id: number; ref_no: string; employee_id: number; employee_name: string; employee_code: string; kind: string; subject: string; body: string; fields: Record<string, string> | null
  status: 'Draft' | 'Issued' | 'Cancelled'; source: string; created_by: string; issued_by: string; issued_at: string | null; note: string; created_at: string
}

const escapeHtml = (value: string) => value.replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char] ?? char)

/** Opens the letter alone on a clean A4 page and prints it (choose "Save as PDF" there for a file). */
export function printLetter(letter: { ref_no: string; subject: string; body: string; status?: string }) {
  const win = window.open('', '_blank', 'width=900,height=1000')
  if (!win) return false
  const paragraphs = letter.body.split(/\n{2,}/).map((block) => `<p>${escapeHtml(block).replace(/\n/g, '<br>')}</p>`).join('')
  const watermark = letter.status === 'Draft' ? '<div class="mark">DRAFT</div>' : letter.status === 'Cancelled' ? '<div class="mark">CANCELLED</div>' : ''
  win.document.write(`<!doctype html><title>${escapeHtml(letter.ref_no)} ${escapeHtml(letter.subject)}</title><style>
    @page{size:A4;margin:22mm 20mm} body{font:12pt/1.55 Georgia,'Times New Roman',serif;color:#111;margin:0}
    p{margin:0 0 12pt;text-align:justify} .mark{position:fixed;top:40%;left:12%;font:bold 80pt sans-serif;color:rgba(200,0,0,.12);transform:rotate(-25deg)}
  </style>${watermark}${paragraphs}`)
  win.document.close()
  win.focus()
  win.print()
  return true
}

/** One letter on a sheet of paper, with Print. */
export function LetterSheet({ subject, body }: { subject: string; body: string }) {
  return (
    <article className="letter-sheet" aria-label={subject}>
      {body.split(/\n{2,}/).map((block, index) => <p key={index}>{block}</p>)}
    </article>
  )
}

export function LetterView({ letter, onClose }: { letter: Letter; onClose: () => void }) {
  return (
    <Modal title={`${letter.kind} · ${letter.ref_no}`} wide onClose={onClose}>
      <p className="muted letter-meta">
        {letter.employee_name} ({letter.employee_code}) · {letter.status}
        {letter.issued_at ? ` · issued ${new Date(letter.issued_at).toLocaleDateString('en-GB', { day: '2-digit', month: 'short', year: 'numeric' })} by ${letter.issued_by}` : ''}
      </p>
      <LetterSheet subject={letter.subject} body={letter.body} />
      <div className="filter-actions">
        <Button onClick={() => printLetter(letter)}>Print / Save as PDF</Button>
        <Button variant="ghost" onClick={onClose}>Close</Button>
      </div>
    </Modal>
  )
}
