import type { DocSection, ReportDocument } from '../../data/reports'

/** One page of a report made of sections (a payslip, a tax certificate, a tax computation ...), drawn like the original's PDF pages. */
/** A logo is only drawn when it is a picture data URL (what Payroll Setup keeps), never other text. */
export const isLogo = (value: string | undefined): value is string => Boolean(value && /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(value))

export function DocumentPage({ doc, company, logo }: { doc: ReportDocument; company?: string; logo?: string }) {
  return (
    <article className="doc-page">
      {isLogo(logo) ? <img className="doc-logo" src={logo} alt="" /> : null}
      {company ? <div className="doc-company">{company}</div> : null}
      <h3 className="doc-title">{doc.title}</h3>
      {doc.subtitle ? <p className="doc-sub">{doc.subtitle}</p> : null}
      {doc.sections.map((section, at) => <Section key={at} section={section} />)}
    </article>
  )
}

function Section({ section }: { section: DocSection }) {
  if (section.type === 'title') return <h4 className="doc-heading">{section.text}</h4>
  if (section.type === 'text') return <p className="doc-text">{section.text}</p>
  if (section.type === 'kv') {
    const columns = section.columns ?? 3
    if (section.style === 'certificate') {
      return (
        <div className="doc-cert">
          {section.title ? <div className="doc-cert-title">{section.title}</div> : null}
          <dl>{section.pairs.map(([label, value]) => <div key={label}><dt>{label} :</dt><dd>{value || ' '}</dd></div>)}</dl>
        </div>
      )
    }
    return (
      <div className="doc-box">
        {section.title ? <div className="doc-box-title">{section.title}</div> : null}
        <div className="doc-kv" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
          {section.pairs.map(([label, value], at) => (label ? <div key={`${label}-${at}`}><span>{label} :</span> <b>{value || '--'}</b></div> : <div key={`gap-${at}`} />))}
        </div>
      </div>
    )
  }
  if (section.type === 'table') {
    return (
      <div className="doc-table">
        {section.title ? <div className="doc-band">{section.title}</div> : null}
        <table>
          <thead><tr>{section.columns.map((column, at) => <th key={`${column}-${at}`}>{column}</th>)}</tr></thead>
          <tbody>
            {section.rows.length ? section.rows.map((row, at) => (
              <tr key={at} className={section.boldLast && at === section.rows.length - 1 ? 'marked' : undefined}>{row.map((cell, index) => <td key={index}>{cell}</td>)}</tr>
            )) : <tr><td colSpan={section.columns.length} className="empty">-- No Record Found --</td></tr>}
          </tbody>
        </table>
      </div>
    )
  }
  if (section.type === 'split') {
    return (
      <div className="doc-split">
        {section.columns.map((column) => (
          <div key={column.title} className="doc-split-col">
            <div className="doc-band">{column.title}</div>
            {column.heading ? <div className="doc-subhead">{column.heading}</div> : null}
            <ul>{column.rows.map(([label, amount], at) => <li key={`${label}-${at}`}><span>{label}</span><span>{amount}</span></li>)}</ul>
            {column.total ? <div className="doc-split-total"><span>{column.total[0]}</span><span>{column.total[1]}</span></div> : null}
          </div>
        ))}
      </div>
    )
  }
  return <div className="doc-lines">{section.rows.map(([label, value]) => <p key={label}><span>{label} :</span> <b>{value}</b></p>)}</div>
}

/** The same sections as HTML text, for the print window. */
export function documentHtml(doc: ReportDocument, esc: (text: string) => string, company = '', logo = ''): string {
  const parts = doc.sections.map((section) => {
    if (section.type === 'title') return `<h4>${esc(section.text)}</h4>`
    if (section.type === 'text') return `<p>${esc(section.text)}</p>`
    if (section.type === 'kv') {
      const cert = section.style === 'certificate'
      return `<div class="${cert ? 'cert' : 'box'}">${section.title ? `<div class="${cert ? 'cert-title' : 'box-title'}">${esc(section.title)}</div>` : ''}<div class="${cert ? 'certkv' : 'kv'}" style="${cert ? '' : `grid-template-columns:repeat(${section.columns ?? 3},1fr)`}">${section.pairs.map(([label, value]) => (label || cert ? `<div><span>${esc(label)} :</span> <b>${esc(value || (cert ? '' : '--'))}</b></div>` : '<div></div>')).join('')}</div></div>`
    }
    if (section.type === 'table') {
      return `<div class="band">${esc(section.title ?? '')}</div><table><thead><tr>${section.columns.map((column) => `<th>${esc(column)}</th>`).join('')}</tr></thead><tbody>${section.rows.length ? section.rows.map((row, at) => `<tr${section.boldLast && at === section.rows.length - 1 ? ' class="b"' : ''}>${row.map((cell) => `<td>${esc(cell)}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${section.columns.length}" style="text-align:center">-- No Record Found --</td></tr>`}</tbody></table>`
    }
    if (section.type === 'split') {
      return `<div class="split">${section.columns.map((column) => `<div class="col"><div class="band">${esc(column.title)}</div>${column.heading ? `<div class="subhead">${esc(column.heading)}</div>` : ''}${column.rows.map(([label, amount]) => `<div class="li"><span>${esc(label)}</span><span>${esc(amount)}</span></div>`).join('')}${column.total ? `<div class="li tot"><span>${esc(column.total[0])}</span><span>${esc(column.total[1])}</span></div>` : ''}</div>`).join('')}</div>`
    }
    return `<div class="lines">${section.rows.map(([label, value]) => `<p><span>${esc(label)} :</span> <b>${esc(value)}</b></p>`).join('')}</div>`
  }).join('')
  return `<section class="page">${isLogo(logo) ? `<img class="logo" src="${logo}" alt="">` : ''}${company ? `<div class="company">${esc(company)}</div>` : ''}<h3>${esc(doc.title)}</h3>${doc.subtitle ? `<p class="sub">${esc(doc.subtitle)}</p>` : ''}${parts}</section>`
}

/** The CSS of a printed document page (the Payslips report, the payslip dialog's Print, tax certificates ...). */
export const DOCUMENT_PRINT_CSS = `
      .page{page-break-after:always;max-width:900px;margin:0 auto 24px;font-size:12px} .page h3{text-align:center;margin:4px 0} .sub{text-align:center;margin:0 0 10px;color:#444}
      .box,.cert,.split,.lines{border:1px solid #999;margin:10px 0;padding:6px} .box-title,.band{background:#2f6fb5;color:#fff;font-weight:700;text-align:center;padding:4px;margin:8px 0 0} .subhead{border:1px solid #bbb;text-align:center;font-weight:700;padding:3px;margin:4px 0}
      .kv{display:grid;gap:4px 12px} .kv span{color:#555} .cert-title{background:#000;color:#fff;text-align:center;font-weight:700;padding:6px}
      .certkv div{display:grid;grid-template-columns:42% 58%;padding:3px 0} .certkv b{border-bottom:1px solid #444;min-height:16px}
      .split{display:grid;grid-template-columns:repeat(3,1fr);padding:0} .col{border-right:1px solid #999} .li{display:flex;justify-content:space-between;padding:2px 8px} .tot{border-top:1px solid #999;font-weight:700}
      .company{font-weight:700;color:#2f6fb5} tr.b td{font-weight:700} .foot{margin:18px 0 0} .logo{display:block;max-height:54px;max-width:200px;margin:0 0 8px}
      @media print{@page{margin:0} body{padding:10mm}}
`
