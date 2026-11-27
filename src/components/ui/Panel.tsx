import type { ReactNode } from 'react'

type PanelProps = {
  title: string
  extra?: ReactNode
  children: ReactNode
  /** Wrap the content in a padded body (for pages whose content is not a table, filter card or form that pads itself). */
  padded?: boolean
}

export function Panel({ title, extra, children, padded }: PanelProps) {
  return (
    <section className="panel">
      <header className="panel-head">
        <h1>{title}</h1>
        {extra}
      </header>
      {padded ? <div className="panel-body">{children}</div> : children}
    </section>
  )
}
