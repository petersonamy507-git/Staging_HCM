import type { ReactNode } from 'react'
import { NavLink } from 'react-router-dom'
import { Icon } from '../ui/Icon'

export function SideNav({ title, children }: { title: string; children: ReactNode }) {
  return (
    <aside className="sidenav">
      <div className="sidenav-title">{title}</div>
      <nav>{children}</nav>
    </aside>
  )
}

export function SideLink({ to, icon, children, active = false }: { to: string; icon: string; children: ReactNode; active?: boolean }) {
  return (
    <NavLink to={to} className={({ isActive }) => (isActive || active ? 'active' : undefined)}>
      <Icon name={icon} />
      <span>{children}</span>
    </NavLink>
  )
}
