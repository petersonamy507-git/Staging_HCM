import { useEffect, useRef } from 'react'

const BLOCKED = 'script,style,iframe,object,embed,link,meta,form,input,button,textarea,select'
const ESCAPES: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;' }

/** Keeps the formatting a person can make in the editor (paragraphs, headings, bold, lists, quotes, links, tables) and drops anything that could run. */
export function cleanHtml(html: string): string {
  if (!html) return ''
  if (!/<[a-z][\s\S]*>/i.test(html)) return html.split(/\r?\n/).filter(Boolean).map((line) => `<p>${line.replace(/[&<>]/g, (char) => ESCAPES[char])}</p>`).join('')
  const doc = new DOMParser().parseFromString(html, 'text/html')
  doc.body.querySelectorAll(BLOCKED).forEach((node) => node.remove())
  doc.body.querySelectorAll('*').forEach((node) => {
    for (const attribute of [...node.attributes]) {
      const name = attribute.name.toLowerCase()
      const unsafe = name.startsWith('on') || name === 'style' || (['href', 'src'].includes(name) && !/^(https?:|mailto:|#)/i.test(attribute.value.trim()))
      if (unsafe) node.removeAttribute(attribute.name)
    }
    if (node.tagName === 'A') { node.setAttribute('target', '_blank'); node.setAttribute('rel', 'noopener noreferrer') }
  })
  return doc.body.innerHTML
}

/** HTML turned into plain text (for lists and search). */
export const plainText = (html: string) => new DOMParser().parseFromString(html || '', 'text/html').body.textContent?.trim() ?? ''

const TABLE = '<table><tbody><tr><td>&nbsp;</td><td>&nbsp;</td></tr><tr><td>&nbsp;</td><td>&nbsp;</td></tr></tbody></table><p></p>'

/** A small rich-text box: paragraph style, bold, italic, link, lists, quote, table, undo and redo. The value is HTML. */
export function RichText({ value, onChange, label }: { value: string; onChange: (html: string) => void; label: string }) {
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { if (box.current) box.current.innerHTML = cleanHtml(value) }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  const emit = () => onChange(cleanHtml(box.current?.innerHTML ?? ''))
  const run = (command: string, argument?: string) => { box.current?.focus(); document.execCommand(command, false, argument); emit() }
  const link = () => {
    const address = window.prompt('Link address (https://...)', 'https://')
    if (address && /^(https?:|mailto:)/i.test(address.trim())) run('createLink', address.trim())
  }
  return (
    <div className="rich">
      <div className="rich-bar" role="toolbar" aria-label={`${label} formatting`}>
        <select aria-label="Paragraph style" defaultValue="p" onChange={(event) => { run('formatBlock', event.target.value); event.target.value = 'p' }}>
          <option value="p">Paragraph</option><option value="h2">Heading 1</option><option value="h3">Heading 2</option><option value="h4">Heading 3</option>
        </select>
        <button type="button" aria-label="Bold" onClick={() => run('bold')}><b>B</b></button>
        <button type="button" aria-label="Italic" onClick={() => run('italic')}><i>I</i></button>
        <button type="button" aria-label="Link" onClick={link}>&#128279;</button>
        <button type="button" aria-label="Bulleted list" onClick={() => run('insertUnorderedList')}>&#8226;&#8801;</button>
        <button type="button" aria-label="Numbered list" onClick={() => run('insertOrderedList')}>1&#8801;</button>
        <button type="button" aria-label="Quote" onClick={() => run('formatBlock', 'blockquote')}>&#10077;</button>
        <button type="button" aria-label="Table" onClick={() => run('insertHTML', TABLE)}>&#9638;</button>
        <button type="button" aria-label="Undo" onClick={() => run('undo')}>&#8630;</button>
        <button type="button" aria-label="Redo" onClick={() => run('redo')}>&#8631;</button>
      </div>
      <div ref={box} className="rich-body" contentEditable suppressContentEditableWarning role="textbox" aria-multiline="true" aria-label={label} onInput={emit} onBlur={emit} />
    </div>
  )
}
