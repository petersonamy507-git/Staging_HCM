import type { ReactNode } from 'react'

type DataTableProps = {
  columns: ReactNode[]
  rows: ReactNode[][]
  empty?: ReactNode
  wide?: boolean
}

export function DataTable({ columns, rows, empty = 'No Record Found', wide = false }: DataTableProps) {
  const head = columns.map((column, index) => <th key={index}>{column}</th>)
  if (!rows.length) {
    return (
      <div className="table-wrap">
        <table><thead><tr>{head}</tr></thead></table>
        <div className="empty">{empty}</div>
      </div>
    )
  }
  return (
    <div className="table-wrap">
      <table className={wide ? 'wide' : undefined}>
        <thead><tr>{head}</tr></thead>
        <tbody>
          {rows.map((row, rowIndex) => (
            <tr key={rowIndex}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
