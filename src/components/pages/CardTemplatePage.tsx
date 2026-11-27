import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, apiAll } from '../../lib/api'
import { useApp } from '../../state/AppProvider'
import { Button } from '../ui/Button'
import { Loading } from '../ui/Loading'
import { Modal } from '../ui/Modal'
import { MultiSelect } from '../ui/MultiSelect'
import { Panel } from '../ui/Panel'

const SCREEN = 'org-card-template'
const MAX_IMAGE_CHARS = 400_000

type Style = { color: string; size: string; bold: boolean; italic: boolean; underline: boolean }
type Template = { name: string; fields: string[]; styles: Record<string, Style>; front: string; back: string; orientation: string; border: string }
type Rec = { id: number; cells: unknown[] }

/** What can be printed on a card, which side it goes on, and what the preview shows for it. */
const FIELDS: { label: string; side: 'front' | 'back'; sample: string }[] = [
  { label: 'Employee Image', side: 'front', sample: 'Image' }, { label: 'Square Image', side: 'front', sample: 'Square Image' }, { label: 'Round Image', side: 'front', sample: 'Round Image' },
  { label: 'Name', side: 'front', sample: 'Name' }, { label: 'F/H Name', side: 'front', sample: 'Father Name' }, { label: 'Emp Id', side: 'front', sample: 'Emp Id' },
  { label: 'Designation', side: 'front', sample: 'Designation' }, { label: 'Department', side: 'front', sample: 'Department' }, { label: 'Date Of Joining', side: 'front', sample: 'Date Of Joining' }, { label: 'CNIC No', side: 'front', sample: 'Cnic No' },
  { label: 'Company Name', side: 'back', sample: 'Company Name' }, { label: 'Sub Department', side: 'back', sample: 'Sub-Department' }, { label: 'Station', side: 'back', sample: 'Station' },
  { label: 'Vendor Code', side: 'back', sample: 'Vendor Code' }, { label: 'Vendor Name', side: 'back', sample: 'Vendor Name' },
  { label: 'Employee Address', side: 'back', sample: 'Employee Address' }, { label: 'Company Address', side: 'back', sample: 'Company Address' },
  ...Array.from({ length: 16 }, (_, index) => ({ label: `Custom Field ${index + 1}`, side: 'back' as const, sample: `Field ${index + 1}` })),
  { label: 'Bar Code', side: 'back', sample: 'Bar Code' },
]
const DEFAULT_FIELDS = ['Name', 'F/H Name', 'Emp Id', 'Designation', 'Department', 'Date Of Joining', 'CNIC No', 'Company Name', 'Sub Department', 'Station', 'Employee Address', 'Company Address', 'Bar Code']
const blankStyle = (): Style => ({ color: '#000000', size: '10', bold: false, italic: false, underline: false })
const blank = (name: string, orientation = 'Portrait', border = 'No'): Template => ({ name, fields: DEFAULT_FIELDS, styles: {}, front: '', back: '', orientation, border })

function parse(rec: Rec): Template {
  try { return { ...blank(String(rec.cells[0])), ...(JSON.parse(String(rec.cells[1])) as Partial<Template>), name: String(rec.cells[0]) } } catch { return blank(String(rec.cells[0])) }
}

/** Organization Settings > Card Template: the layout of the employee ID card (front and back), with the fields it carries and how each is written. */
export function CardTemplatePage() {
  const app = useApp()
  const [recs, setRecs] = useState<Rec[] | null>(null)
  const [chosen, setChosen] = useState<number | null>(null)
  const [draft, setDraft] = useState<Template | null>(null)
  const [picked, setPicked] = useState('')
  const [naming, setNaming] = useState<{ id: number | null; name: string; orientation: string; border: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const front = useRef<HTMLInputElement>(null)
  const back = useRef<HTMLInputElement>(null)

  const load = useCallback(() => apiAll<Rec>(`/records/${SCREEN}`).then(setRecs).catch(() => setRecs([])), [])
  useEffect(() => { void load() }, [load])
  useEffect(() => {
    const rec = recs?.find((item) => item.id === chosen)
    setDraft(rec ? parse(rec) : null)
    setPicked('')
  }, [chosen, recs])

  const fail = (failure: unknown, fallback: string) => app.notify(failure instanceof ApiError ? failure.message : fallback, 'bad')
  const body = (template: Template) => ({ cells: [template.name, JSON.stringify({ fields: template.fields, styles: template.styles, front: template.front, back: template.back, orientation: template.orientation, border: template.border })], status: 'Active' })

  const saveName = async () => {
    if (!naming || !naming.name.trim()) return
    setBusy(true)
    try {
      if (naming.id) {
        const rec = recs?.find((item) => item.id === naming.id)
        await api(`/records/${SCREEN}/${naming.id}`, { method: 'PUT', body: body({ ...parse(rec as Rec), name: naming.name.trim(), orientation: naming.orientation, border: naming.border }) })
      } else {
        const made = await api<Rec>(`/records/${SCREEN}`, { method: 'POST', body: body(blank(naming.name.trim(), naming.orientation, naming.border)) })
        setChosen(made.id)
      }
      setNaming(null)
      await load()
    } catch (failure) { fail(failure, 'Could not save the template.') } finally { setBusy(false) }
  }
  const remove = async () => {
    if (!chosen || !draft || !await app.confirm({ title: 'Delete template', message: `Delete "${draft.name}"?`, confirmLabel: 'Delete' })) return
    try { await api(`/records/${SCREEN}/${chosen}`, { method: 'DELETE' }); setChosen(null); await load(); app.notify('Template deleted.') } catch (failure) { fail(failure, 'Could not delete the template.') }
  }
  const save = async () => {
    if (!chosen || !draft) return
    setBusy(true)
    try { await api(`/records/${SCREEN}/${chosen}`, { method: 'PUT', body: body(draft) }); await load(); app.notify('Template saved.') } catch (failure) { fail(failure, 'Could not save the template.') } finally { setBusy(false) }
  }
  const upload = (side: 'front' | 'back', picture: File | undefined) => {
    if (!picture || !draft) return
    if (!picture.type.startsWith('image/')) { app.notify('Choose a picture (PNG or JPEG).', 'bad'); return }
    const reader = new FileReader()
    reader.onload = () => {
      const url = String(reader.result)
      if (url.length > MAX_IMAGE_CHARS) { app.notify('The picture must be under about 300 KB.', 'bad'); return }
      setDraft({ ...draft, [side]: url })
    }
    reader.readAsDataURL(picture)
  }

  const styleOf = (label: string): Style => draft?.styles[label] ?? blankStyle()
  const setStyle = (label: string, patch: Partial<Style>) => draft && setDraft({ ...draft, styles: { ...draft.styles, [label]: { ...styleOf(label), ...patch } } })
  const applyToAll = () => draft && picked && setDraft({ ...draft, styles: Object.fromEntries(draft.fields.map((label) => [label, { ...styleOf(picked) }])) })

  const card = (side: 'front' | 'back') => (
    <div className={`id-card${draft?.orientation === 'Landscape' ? ' landscape' : ''}`} style={{ ...(draft?.[side] ? { backgroundImage: `url(${draft[side]})` } : {}), ...(draft?.border === 'Yes' ? { border: '3px solid #1f2937' } : {}) }} aria-label={`Card ${side}`}>
      {FIELDS.filter((field) => field.side === side && draft?.fields.includes(field.label)).map((field) => {
        const style = styleOf(field.label)
        return field.label === 'Employee Image'
          ? <button key={field.label} type="button" className={`id-field id-image${picked === field.label ? ' on' : ''}`} onClick={() => setPicked(field.label)}>Image</button>
          : field.label === 'Bar Code'
            ? <button key={field.label} type="button" className={`id-field id-barcode${picked === field.label ? ' on' : ''}`} onClick={() => setPicked(field.label)}>Bar Code</button>
            : <button key={field.label} type="button" className={`id-field${picked === field.label ? ' on' : ''}`} onClick={() => setPicked(field.label)}
              style={{ color: style.color, fontSize: `${style.size}px`, fontWeight: style.bold ? 700 : 400, fontStyle: style.italic ? 'italic' : 'normal', textDecoration: style.underline ? 'underline' : 'none' }}>{field.sample}</button>
      })}
    </div>
  )

  return (
    <Panel title="Card Template">
      {recs === null ? <Loading /> : (
        <div className="card-template">
          <label className="field"><span>Template Type</span>
            <span className="tpl-row">
              <select className="input" value={chosen ?? ''} onChange={(event) => setChosen(event.target.value ? Number(event.target.value) : null)}>
                <option value="">Select One</option>{recs.map((rec) => <option key={rec.id} value={rec.id}>{String(rec.cells[0])}</option>)}
              </select>
              <button type="button" className="tpl-btn" aria-label="Add template" onClick={() => setNaming({ id: null, name: '', orientation: 'Portrait', border: 'No' })}>+</button>
              {draft ? <button type="button" className="tpl-btn" aria-label="Rename template" onClick={() => setNaming({ id: chosen, name: draft.name, orientation: draft.orientation, border: draft.border })}>&#9998;</button> : null}
              {draft ? <button type="button" className="tpl-btn" aria-label="Delete template" onClick={() => void remove()}>&minus;</button> : null}
            </span>
          </label>
          {!draft ? <p className="tpl-empty">Please Select an Template</p> : (
            <>
              <div className="tpl-tools">
                <label className="field"><span>Template Fields</span>
                  <MultiSelect label="Template Fields" value={draft.fields} options={FIELDS.map((field) => field.label)} onChange={(next) => setDraft({ ...draft, fields: next })} />
                </label>
                <Button variant="ghost" onClick={() => front.current?.click()}>Upload Front</Button>
                <Button variant="ghost" onClick={() => back.current?.click()}>Upload Back</Button>
                <span className="tpl-spacer" />
                <Button variant="ghost" onClick={() => setDraft({ ...draft, front: '' })}>Clear Front</Button>
                <Button variant="ghost" onClick={() => setDraft({ ...draft, back: '' })}>Clear Back</Button>
                <input ref={front} type="file" hidden accept="image/*" onChange={(event) => { upload('front', event.target.files?.[0]); event.target.value = '' }} />
                <input ref={back} type="file" hidden accept="image/*" onChange={(event) => { upload('back', event.target.files?.[0]); event.target.value = '' }} />
              </div>
              <div className="tpl-stage">
                {card('front')}
                {card('back')}
                <aside className="tpl-panel" aria-label="Field style">
                  <h4>{picked || 'Select a field'}</h4>
                  {picked ? (
                    <>
                      <label className="field"><span>Text Color</span><input type="color" value={styleOf(picked).color} onChange={(event) => setStyle(picked, { color: event.target.value })} /></label>
                      <label className="field"><span>Font Size</span><input className="input" type="number" min={6} max={40} value={styleOf(picked).size} onChange={(event) => setStyle(picked, { size: event.target.value })} /></label>
                      {(['bold', 'italic', 'underline'] as const).map((key) => (
                        <span className="switch-label" key={key}><label className="switch-label"><input type="checkbox" role="switch" aria-label={key} checked={styleOf(picked)[key]} onChange={(event) => setStyle(picked, { [key]: event.target.checked })} /><span className="geo-pill">{styleOf(picked)[key] ? 'ON' : 'OFF'}</span></label> {key[0].toUpperCase() + key.slice(1)}</span>
                      ))}
                      <Button variant="ghost" onClick={applyToAll}>Apply to All</Button>
                    </>
                  ) : <p className="muted">Click a field on the card to change how it is written.</p>}
                </aside>
              </div>
              <div className="filter-actions">
                <Button onClick={() => chosen && setDraft(parse(recs.find((rec) => rec.id === chosen) as Rec))}>Reset Template</Button>
                <Button disabled={busy} onClick={() => void save()}>{busy ? 'Saving…' : 'Save / Update Template'}</Button>
              </div>
            </>
          )}
        </div>
      )}
      {naming ? (
        <Modal wide title={naming.id ? 'Edit Template Name' : 'Add Template Name'} onClose={() => setNaming(null)} locked={busy}>
          <div className="const-form">
            <label className="field"><span>Template Card Name<b className="req"> *</b></span><input className="input" value={naming.name} onChange={(event) => setNaming({ ...naming, name: event.target.value })} /></label>
            <label className="field"><span>Orientation<b className="req"> *</b></span>
              <select className="input" value={naming.orientation} onChange={(event) => setNaming({ ...naming, orientation: event.target.value })}><option>Portrait</option><option>Landscape</option></select>
            </label>
            <label className="field"><span>Card Border<b className="req"> *</b></span>
              <select className="input" value={naming.border} onChange={(event) => setNaming({ ...naming, border: event.target.value })}><option>Yes</option><option>No</option></select>
            </label>
          </div>
          <div className="filter-actions"><Button disabled={busy || !naming.name.trim()} onClick={() => void saveName()}>Save</Button></div>
        </Modal>
      ) : null}
    </Panel>
  )
}
