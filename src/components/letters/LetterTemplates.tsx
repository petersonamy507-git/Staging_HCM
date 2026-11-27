import { useEffect, useState } from 'react'
import { anyDef } from '../../data/catalogs'
import type { ConstantDef } from '../../data/constants'
import { api } from '../../lib/api'
import { CatalogTable } from '../lists/CatalogTable'
import { Panel } from '../ui/Panel'
import { Loading } from '../ui/Loading'

/** Letters > Letter Templates: HR edits the wording of every letter. Placeholders in {{double braces}} are filled in for each employee. */
export function LetterTemplates() {
  const [ready, setReady] = useState(false)
  // the first look makes the server add the company's standard letters to an empty list
  useEffect(() => { api('/letters/kinds').catch(() => undefined).finally(() => setReady(true)) }, [])
  return (
    <Panel title="Letter Templates">
      <p className="muted letter-help">
        Placeholders: <code>{'{{name}}'}</code> <code>{'{{code}}'}</code> <code>{'{{cnic}}'}</code> <code>{'{{designation}}'}</code> <code>{'{{department}}'}</code> <code>{'{{station}}'}</code> <code>{'{{company}}'}</code>
        {' '}<code>{'{{joining_date}}'}</code> <code>{'{{gross_salary}}'}</code> <code>{'{{manager}}'}</code> <code>{'{{today}}'}</code> <code>{'{{ref_no}}'}</code> <code>{'{{signatory}}'}</code>.
        An extra input such as &quot;Effective Date&quot; is written <code>{'{{effective_date}}'}</code>.
      </p>
      {ready ? <CatalogTable def={anyDef('letter-template') as ConstantDef} /> : <p className="muted"><Loading /></p>}
    </Panel>
  )
}
