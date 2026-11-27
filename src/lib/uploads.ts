import { ApiError, downloadFile, uploadFile } from './api'

/** The rows of an uploaded .xlsx or .csv (header row first), read by the server so every screen sees dates as yyyy-mm-dd and times as HH:MM. */
export async function readTable(file: File): Promise<string[][]> {
  if (!/\.(xlsx|xlsm|csv)$/i.test(file.name)) throw new ApiError(422, 'Choose an Excel (.xlsx) or .csv file.')
  const result = await uploadFile<{ rows: string[][] }>('/uploads/parse', file)
  return result.rows
}

/** Saves the sample workbook of an upload screen. Register-style grids take the date range they are for. */
export function downloadTemplate(key: string, file: string, range?: { from: string; to: string }): Promise<void> {
  const query = range ? `?from_date=${encodeURIComponent(range.from)}&to_date=${encodeURIComponent(range.to)}` : ''
  return downloadFile(`/uploads/templates/${key}${query}`, `${file}.xlsx`)
}

export const UPLOAD_ACCEPT = '.xlsx,.csv'

/** Header text as the upload code compares it: trimmed, lower case, no spaces or punctuation ("Employee Code" = "employeecode"). */
export const headerKey = (value: string) => value.replace(/[^a-z0-9]/gi, '').toLowerCase()

/** The rows after the header as objects keyed by the header names of the first row. */
export function tableRecords(table: string[][]): Record<string, string>[] {
  const [head = [], ...rows] = table
  return rows.filter((row) => row.some((cell) => cell.trim())).map((row) => Object.fromEntries(head.map((name, index) => [name.trim(), (row[index] ?? '').trim()])))
}
