import type { ReactNode } from 'react'
import { useParams } from 'react-router-dom'
import type { MenuItem } from '../../types'
import { canOpen } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { SideLink, SideNav } from './SideNav'
import { ORG_SETTINGS_IDS } from '../pages/OrganizationSettingsFrame'

type ModuleFrameProps = {
  title: string
  menu: MenuItem[]
  base: string
  children: ReactNode
}

/** Sub screens that the original reaches from inside another screen's own menu (Employee Settings). */
const NESTED = new Set(['EmployeeInfoApprovalSettings', 'EmployeeFieldMandatorySettings', 'SuggestionCategory', 'AdditionalInfoSettings'])

export function ModuleFrame({ title, menu, base, children }: ModuleFrameProps) {
  const { account } = useApp()
  const { section = '' } = useParams()
  const hidden = (id: string) => (base === '/employee' && NESTED.has(id)) || (base === '/organization' && id !== 'OrganizationSetting' && ORG_SETTINGS_IDS.has(id))
  return (
    <div className="module">
      <SideNav title={title}>
        {menu.filter((item) => !hidden(item.id) && canOpen(account, base.slice(1), item.id)).map((item) => (
          <SideLink key={item.id} to={`${base}/${item.id}`} icon={item.icon} active={base === '/organization' && item.id === 'OrganizationSetting' && ORG_SETTINGS_IDS.has(section)}>{item.id === 'EmployeeSetting' ? 'Employee Setting' : item.label}</SideLink>
        ))}
      </SideNav>
      <div className="module-main">{children}</div>
    </div>
  )
}
