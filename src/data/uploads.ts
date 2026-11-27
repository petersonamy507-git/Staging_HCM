import registry from '../../backend/app/data/upload_templates.json'

/** One sample workbook, as the server builds it: the same list drives the template download and the check of an uploaded file. */
export type UploadInfo = { file: string; title: string; columns: string[]; options: Record<string, string[]>; sample: string[] }

const entries = registry as unknown as Record<string, UploadInfo>

export const uploadInfo = (key: string): UploadInfo => {
  const found = entries[key]
  if (!found) throw new Error(`No upload template named ${key}`)
  return found
}

/** A cell as a Yes/No answer: "Yes", "y", "TRUE" -> Yes; anything else (including the sample's "Yes/No") -> No. */
export const yesNo = (value: string | undefined, otherwise: 'Yes' | 'No' = 'No') => {
  const text = (value ?? '').trim().toLowerCase()
  if (!text) return otherwise
  return /^(yes|y|true|1)$/.test(text) ? 'Yes' : 'No'
}

/** A number cell; blank or text becomes the fallback. */
export const num = (value: string | undefined, fallback = '0') => {
  const text = (value ?? '').replace(/,/g, '').trim()
  return text !== '' && Number.isFinite(Number(text)) ? text : fallback
}
