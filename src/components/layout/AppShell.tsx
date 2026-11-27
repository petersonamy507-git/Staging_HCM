import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { allLinks, crumbFor, moduleMenus, nav, othersNav, quickAccess } from '../../data/catalog'
import { canOpen, canOpenDashboard, firstOpen, isFinance, isHr } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { Icon } from '../ui/Icon'
import { Toast } from '../ui/Feedback'
import { ChatAssistant } from '../chat/ChatAssistant'
import { Logo } from './Logo'
import { Modal } from '../ui/Modal'
import { PasswordInput } from '../ui/PasswordInput'
import { TwoFactorPanel } from '../ui/TwoFactor'

export function AppShell({ children }: { children: ReactNode }) {
  const location = useLocation()
  const app = useApp()
  const appRef = useRef(app)
  appRef.current = app
  const skipNavReset = useRef(true)
  const [sideOpen, setSideOpen] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const [twoFactorOpen, setTwoFactorOpen] = useState(false)
  const [passwordError, setPasswordError] = useState('')
  const [othersOpen, setOthersOpen] = useState(false)
  const [quickOpen, setQuickOpen] = useState(false)
  const [languageOpen, setLanguageOpen] = useState(false)
  const [upgradeOpen, setUpgradeOpen] = useState(false)
  const [language, setLanguage] = useState('English')
  const [upgradeNote, setUpgradeNote] = useState('')

  useEffect(() => {
    if (skipNavReset.current) {
      skipNavReset.current = false
      return
    }
    appRef.current.patch({ modal: null, userMenu: false, notifOpen: false, searchOpen: false, rowMenu: null })
    setSideOpen(false)
    setOthersOpen(false)
    setQuickOpen(false)
  }, [location.pathname, location.search])

  useEffect(() => {
    const parts = location.pathname.split('/').filter(Boolean)
    const module = parts[0] || 'dashboard'
    const section = parts[1] || ''
    const label = location.pathname === '/' ? 'ESS Dashboard' : crumbFor(module, section)
    document.title = `${label} · InovioHCM`
  }, [location.pathname])

  useEffect(() => {
    if (!othersOpen && !quickOpen) return
    const close = () => { setOthersOpen(false); setQuickOpen(false) }
    document.addEventListener('click', close)
    return () => document.removeEventListener('click', close)
  }, [othersOpen, quickOpen])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      setSideOpen(false)
      setOthersOpen(false)
      setQuickOpen(false)
      appRef.current.patch({ modal: null, userMenu: false, notifOpen: false, searchOpen: false, rowMenu: null })
    }
    const onClick = (event: MouseEvent) => {
      const current = appRef.current
      if (!(current.userMenu || current.notifOpen || current.searchOpen || current.rowMenu)) return
      const target = event.target
      if (target instanceof Element && target.closest('.menu')) return
      current.closeMenus()
    }
    document.addEventListener('keydown', onKey)
    document.addEventListener('click', onClick)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('click', onClick)
    }
  }, [])

  const module = location.pathname === '/' || location.pathname.startsWith('/dashboard')
    ? 'dashboard'
    : location.pathname.split('/').filter(Boolean)[0]
  // Only offer what the signed-in role may open: a module appears when at least one of its screens does.
  const opens = (href: string) => {
    const [first, second = ''] = href.split('/').filter(Boolean)
    if (!first) return true
    if (first === 'dashboard') return canOpenDashboard(app.account, second || 'ess')
    return canOpen(app.account, first, second)
  }
  const visibleNav = nav.flatMap((item) => {
    if (item.id === 'dashboard' || item.disabled) return [item]
    if (item.id === 'reports') return isHr(app.account) ? [item] : isFinance(app.account) ? [{ ...item, href: '/reports/salarysheet' }] : []
    const menu = moduleMenus[item.id as keyof typeof moduleMenus]
    const first = menu ? firstOpen(app.account, item.id, menu.map((entry) => entry.id)) : null
    return first ? [{ ...item, href: `/${item.id}/${first}` }] : []
  })
  const OTHER_MODULES = { separation: 'separation', letters: 'letters', 'help-desk': 'helpdesk' } as const
  const visibleOthers = othersNav.flatMap((item) => {
    const module = OTHER_MODULES[item.id as keyof typeof OTHER_MODULES]
    if (!module) return [item]
    const first = firstOpen(app.account, module, moduleMenus[module].map((entry) => entry.id))
    return first ? [{ ...item, href: `/${module}/${first}` }] : []
  })
  const unread = app.unreadCount
  const query = app.search.trim().toLowerCase()
  const pageHits = query ? allLinks().filter((item) => opens(item.href) && item.label.toLowerCase().includes(query)).slice(0, 6) : []
  const peopleHits = query
    ? app.employees.filter((employee) => `${employee.name} ${employee.code} ${employee.designation}`.toLowerCase().includes(query)).slice(0, 5)
    : []

  const crumb = module === 'dashboard' ? 'Dashboard' : crumbFor(module, location.pathname.split('/')[2] || '')
  const drawerModule = module === 'helpdesk' ? 'helpdesk' : module
  const drawerMenu = drawerModule !== 'dashboard' && drawerModule in moduleMenus
    ? moduleMenus[drawerModule as keyof typeof moduleMenus].filter((item) => canOpen(app.account, drawerModule, item.id))
    : []
  const closeDrawer = () => setSideOpen(false)

  return (
    <div className={sideOpen ? 'app side-open' : 'app'}>
      <div className="top-sticky">
        <header className="topbar">
          <Link className="brand" to="/" aria-label="InovioHCM home"><Logo /></Link>
          <nav className="mainnav" aria-label="Primary">
            {visibleNav.map((item) => {
              const active = item.id === module
              if (item.disabled) {
                return (
                  <span key={item.id} className="nav-item disabled" title="This module is not enabled">
                    <Icon name={item.icon} />
                    <span>{item.label}</span>
                  </span>
                )
              }
              return (
                <Link key={item.id} className={`nav-item${active ? ' active' : ''}`} to={item.href}>
                  <Icon name={item.icon} />
                  <span>{item.label}</span>
                </Link>
              )
            })}
            <div className="nav-menu">
              <button type="button" className={`nav-item${['separation', 'letters', 'helpdesk'].includes(module) ? ' active' : ''}`} aria-expanded={othersOpen} onClick={(event) => { event.stopPropagation(); setOthersOpen((open) => !open); setQuickOpen(false); app.patch({ userMenu: false, notifOpen: false, searchOpen: false }) }}>
                <Icon name="grid" />
                <span>OTHERS</span>
              </button>
              {othersOpen ? (
                <div className="nav-drop">
                  {visibleOthers.map((item) => item.disabled ? (
                    <span key={item.id} className="disabled">{item.label}</span>
                  ) : (
                    <Link key={item.id} className={item.href.startsWith(`/${module}/`) ? 'active' : ''} to={item.href} onClick={() => setOthersOpen(false)}>{item.label}</Link>
                  ))}
                </div>
              ) : null}
            </div>
          </nav>
          <div className="top-tools">
            <div className="menu">
              <button type="button" className="icon-btn" aria-label="Search" onClick={() => app.patch({ searchOpen: !app.searchOpen, userMenu: false, notifOpen: false })}>
                <Icon name="search" />
              </button>
              {app.searchOpen ? (
                <div className="menu-pop search-pop">
                  <input
                    className="input"
                    placeholder="Search pages or employees"
                    value={app.search}
                    autoFocus
                    onChange={(event) => app.patch({ search: event.target.value })}
                  />
                  <div className="search-results">
                    {!query ? <p className="muted search-hint">Search pages and employees</p> : null}
                    {query && !pageHits.length && !peopleHits.length ? <p className="muted search-hint">No matches</p> : null}
                    {pageHits.map((page) => (
                      <Link key={page.href} to={page.href}><span>{page.label}</span><small>{page.group}</small></Link>
                    ))}
                    {peopleHits.map((person) => (
                      <Link key={person.id} to="/employee/list"><span>{person.name}</span><small>{person.code} · {person.designation}</small></Link>
                    ))}
                  </div>
                </div>
              ) : null}
            </div>
            <div className="menu">
              <button type="button" className="icon-btn" aria-label="Quick access" aria-expanded={quickOpen} onClick={(event) => { event.stopPropagation(); setQuickOpen((open) => !open); setOthersOpen(false); app.patch({ userMenu: false, notifOpen: false, searchOpen: false }) }}>
                <Icon name="tack" />
              </button>
              {quickOpen ? (
                <div className="menu-pop">
                  <strong>Manage Quick Access</strong>
                  {quickAccess.filter((item) => opens(item.href)).map((item) => <Link key={item.href} to={item.href} onClick={() => setQuickOpen(false)}>{item.label}</Link>)}
                </div>
              ) : null}
            </div>
            <div className="menu">
              <button type="button" className="icon-btn" aria-label="Notifications" onClick={() => { setQuickOpen(false); setOthersOpen(false); app.patch({ notifOpen: !app.notifOpen, userMenu: false, searchOpen: false }) }}>
                <Icon name="bell" />
                {unread ? <i className="badge-count">{unread > 99 ? '99+' : unread}</i> : null}
              </button>
              {app.notifOpen ? (
                <div className="menu-pop notif-pop" role="menu" aria-label="Notifications">
                  <strong>Notifications{unread ? ` (${unread} new)` : ''}</strong>
                  {unread ? <button type="button" onClick={() => app.markAllRead()}>Mark all As Read</button> : null}
                  {app.notifications.length ? app.notifications.map((item) => (
                    <Link key={item.id} to={item.href} role="menuitem" onClick={() => app.markRead(item.id)}>
                      <i className={item.unread ? 'dot' : 'dot off'} />
                      <span><b>{item.title}</b>{item.body ? <small>{item.body}</small> : null}{item.when ? <small>{item.when}</small> : null}</span>
                    </Link>
                  )) : <p className="muted notif-empty">You are all caught up.</p>}
                </div>
              ) : null}
            </div>
            <div className="menu">
              <button type="button" className="user-chip" aria-haspopup="true" aria-expanded={app.userMenu} onClick={() => app.patch({ userMenu: !app.userMenu, notifOpen: false, searchOpen: false })}>
                <span className="hr-badge">{initials(app.account?.name || 'Muhammad Umair')}</span>
                <span className="user-name">{app.account?.name || 'Muhammad Umair'}</span>
                <Icon name="chevron" />
              </button>
              {app.userMenu ? (
                <div className="menu-pop user-pop">
                <div className="user-card"><b>{app.account?.name || 'Muhammad Umair'}</b><span>{app.account?.email}</span></div>
                <Link to="/dashboard/matrix" onClick={() => app.patch({ userMenu: false })}>My Info</Link>
                <button type="button" onClick={() => { setPasswordOpen(true); setPasswordError(''); app.patch({ userMenu: false }) }}>Change Password</button>
                <button type="button" onClick={() => { setTwoFactorOpen(true); app.patch({ userMenu: false }) }}>Two-Factor Authentication</button>
                <button type="button" onClick={() => { setLanguageOpen(true); app.patch({ userMenu: false }) }}>Change Language</button>
                <button type="button" onClick={() => { setUpgradeOpen(true); setUpgradeNote(''); app.patch({ userMenu: false }) }}>Upgrade</button>
                <button type="button" onClick={() => app.logout()}>Logout</button>
                </div>
              ) : null}
            </div>
          </div>
          <button
            type="button"
            className="header-toggle"
            aria-label={sideOpen ? 'Close menu' : 'Open menu'}
            aria-expanded={sideOpen}
            onClick={() => setSideOpen((open) => !open)}
          >
            <Icon name="menu" />
          </button>
        </header>
        <div className="banner">
          <div className="crumbs">Main / <b>{crumb}</b></div>
        </div>
      </div>
      {sideOpen ? <button type="button" className="side-backdrop" aria-label="Close menu" onClick={closeDrawer} /> : null}
      {sideOpen ? (
        <aside className="app-drawer" aria-label="Main menu">
          <div className="sidenav-title">Menu</div>
          {visibleNav.filter((item) => !item.disabled).map((item) => (
            <Link key={item.id} className={item.id === module ? 'active' : ''} to={item.href} onClick={closeDrawer}>
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </Link>
          ))}
          {visibleOthers.length ? <div className="drawer-label">Others</div> : null}
          {visibleOthers.filter((item) => !item.disabled).map((item) => (
            <Link key={item.id} className={item.href.startsWith(`/${module}/`) ? 'active' : ''} to={item.href} onClick={closeDrawer}>
              <span>{item.label}</span>
            </Link>
          ))}
          {drawerMenu.length ? <div className="drawer-label">{crumb}</div> : null}
          {drawerMenu.map((item) => (
            <Link
              key={item.id}
              className={location.pathname === `/${drawerModule}/${item.id}` || location.pathname.endsWith(`/${item.id}`) ? 'active' : ''}
              to={`/${drawerModule}/${item.id}`}
              onClick={closeDrawer}
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </Link>
          ))}
        </aside>
      ) : null}
      {children}
      {passwordOpen ? (
        <Modal title="Change Password" onClose={() => setPasswordOpen(false)}>
          <form
            className="form-grid"
            onSubmit={async (event) => {
              event.preventDefault()
              const data = new FormData(event.currentTarget)
              const next = String(data.get('next') ?? '')
              if (next !== String(data.get('confirm') ?? '')) {
                setPasswordError('Passwords do not match.')
                return
              }
              const message = await app.changePassword(String(data.get('current') ?? ''), next)
              if (message) {
                setPasswordError(message)
                return
              }
              setPasswordOpen(false)
              app.notify('Password updated.')
            }}
          >
            {passwordError ? <p className="auth-error span-2">{passwordError}</p> : null}
            <label className="span-2">Current Password<PasswordInput name="current" required /></label>
            <label className="span-2">New Password<PasswordInput name="next" required /></label>
            <label className="span-2">Confirm New Password<PasswordInput name="confirm" required /></label>
            <button className="btn" type="submit">Save</button>
          </form>
        </Modal>
      ) : null}
      {twoFactorOpen ? (
        <Modal title="Two-Factor Authentication" onClose={() => setTwoFactorOpen(false)}>
          <TwoFactorPanel onClose={() => setTwoFactorOpen(false)} notify={app.notify} />
        </Modal>
      ) : null}
      {languageOpen ? (
        <Modal title="Change Language" onClose={() => setLanguageOpen(false)}>
          <div className="form-grid">
            {['English', 'Urdu', 'Arabic'].map((item) => (
              <button key={item} type="button" className={language === item ? 'btn' : 'btn ghost'} onClick={() => { setLanguage(item); setLanguageOpen(false) }}>{item}</button>
            ))}
          </div>
        </Modal>
      ) : null}
      {upgradeOpen ? (
        <Modal title="Upgrade Modules and Employees" onClose={() => setUpgradeOpen(false)}>
          <form className="form-grid" onSubmit={(event) => { event.preventDefault(); setUpgradeNote('This copy does not send upgrade requests.') }}>
            <label className="span-2">Upgrade
              <select className="input" name="kind" defaultValue="Number Of Employees">
                <option>Number Of Employees</option>
                <option>Number Of Modules</option>
              </select>
            </label>
            <label className="span-2">Count<input className="input" name="count" type="number" min="1" defaultValue="1" /></label>
            {upgradeNote ? <p className="muted span-2">{upgradeNote}</p> : null}
            <button className="btn" type="submit">Upgrade</button>
          </form>
        </Modal>
      ) : null}
      <ChatAssistant key={app.account?.email} />
      {app.toast ? <Toast message={app.toast.message} kind={app.toast.kind} /> : null}
    </div>
  )
}

function initials(name: string) {
  const parts = name.split(' ').filter(Boolean)
  return ((parts[0]?.[0] ?? '') + (parts[1]?.[0] ?? '')).toUpperCase() || 'MU'
}
