import { api } from './api'

/**
 * An approval chain as saved on the settings screens ("... Request Forwarding") and in Leave Type.
 * Stored as JSON in the `approval-chains` settings screen, one field per request screen (or `screen:variant`),
 * which the API reads when a request is filed to work out who approves each level.
 */
export type ChainLevel = { type: 'other' | 'employee'; role?: string; employee?: string }
export type Chain = { mode: 'auto' | 'multi'; levels: ChainLevel[] }

export const CHAIN_SCREEN = 'approval-chains'

export const LEVEL_COUNTS = ['One Level', 'Two Levels', 'Third Levels', 'Four Levels', 'Five Levels', 'Six Levels', 'Seven Levels', 'Eight Levels', 'Nine Levels', 'Ten Levels']

export const APPROVER_ROLES = [
  // the HR step: nobody in the company is named, HR decides
  'HR',
  'Employee Reporting Line Manager', 'Employee Department Head', 'Employee Station Head', 'Employee Station HR Manager',
  'Employee Station Accounts Manager', "Employee Line Manager's Line Manager [Layer 2]", "Employee's Line Manager's Chain [Layer 3 ]",
  "Employee's Line Manager's Chain [Layer 4 ]", 'Employee Division Head', 'Employee SubDepartment Head',
]

export const AUTO_CHAIN: Chain = { mode: 'auto', levels: [] }
/** What the server does for a request type nobody has configured: the reporting line manager decides, HR can step in. */
export const DEFAULT_CHAIN: Chain = { mode: 'multi', levels: [{ type: 'other', role: 'Employee Reporting Line Manager' }] }
/** Leave goes to the line manager and then to HR. */
const LEAVE_CHAIN: Chain = { mode: 'multi', levels: [{ type: 'other', role: 'Employee Reporting Line Manager' }, { type: 'other', role: 'HR' }] }
export const defaultChainFor = (key: string): Chain => (key === 'leave-request' ? LEAVE_CHAIN : DEFAULT_CHAIN)

export function parseChain(raw: string | undefined, key = ''): Chain {
  try {
    const value = JSON.parse(raw ?? '') as Chain
    if (value && (value.mode === 'auto' || value.mode === 'multi') && Array.isArray(value.levels)) return value
  } catch { /* not saved yet */ }
  return defaultChainFor(key)
}

export const loadChains = () => api<Record<string, string>>(`/settings/${CHAIN_SCREEN}`)

export const saveChains = (chains: Record<string, Chain>) =>
  api(`/settings/${CHAIN_SCREEN}`, { method: 'PUT', body: { values: Object.fromEntries(Object.entries(chains).map(([key, chain]) => [key, JSON.stringify(chain)])) } })

/** A level is complete when its approver is chosen. */
export function chainProblem(chain: Chain): string {
  if (chain.mode === 'auto') return ''
  if (!chain.levels.length) return 'Choose the number of approval levels.'
  const at = chain.levels.findIndex((level) => (level.type === 'employee' ? !level.employee : !level.role))
  return at >= 0 ? `Choose the approver for level ${at + 1}.` : ''
}
