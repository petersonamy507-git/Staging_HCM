import { Navigate, useParams } from 'react-router-dom'
import { findMenuItem, moduleMenus, type ModuleId } from '../../data/catalog'
import { ModuleFrame } from '../layout/ModuleFrame'
import { canOpen, firstOpen } from '../../lib/access'
import { useApp } from '../../state/AppProvider'
import { NoAccess } from './NoAccess'
import { MasterList } from '../lists/MasterList'
import { SettingsForm } from '../lists/SettingsForm'
import { AmendDepartment } from './AmendDepartment'
import { EmployeeApprovals } from './EmployeeApprovals'
import { EmployeeList } from './EmployeeList'
import { EmployeeSettingsPage, SECTION_OF_ROUTE } from './EmployeeSettingsPage'
import { EmployeeRolePage } from './EmployeeRolePage'
import { ApprovalsPage, RequestPage } from './RequestPage'
import { clearanceColumns, PAYROLL_REQUESTS, scopeFilters, specFor, type Filter, type Spec } from '../../data/requests'
import { ExitInterviewPage, FinalSettlementPage } from '../separation/SeparationPages'
import { ATTENDANCE_SETTINGS, LEAVE_SETTINGS, ModuleSettings, PAYROLL_SETTINGS, SEPARATION_SETTINGS } from './ModuleSettings'
import { AmendAttendance } from '../attendance/AmendAttendance'
import { AmendEmployeeShift } from '../attendance/AmendEmployeeShift'
import { AttendanceClosePage } from '../attendance/AttendanceClose'
import { SchedulePage } from '../attendance/SchedulePage'
import { KeyValue } from '../ui/Feedback'
import { displayDate } from '../../lib/dates'
import { PayrollSetupPage } from '../payroll/PayrollSetupPage'
import { SalarySetupPage } from '../payroll/SalarySetupPage'
import { PayslipApprovals, ProcessPayroll, ProcessSalaryDistribution } from '../payroll/PayrollRuns'
import { CatalogTable } from '../lists/CatalogTable'
import { fundManagement } from '../../data/payrollCatalogs'
import { Panel } from '../ui/Panel'
import { ButtonLink } from '../ui/Button'
import { StaffingReport } from './StaffingReport'
import { AnnouncementPage } from './AnnouncementPage'
import { ConstantPage } from './ConstantPage'
import { DepartmentPage } from './DepartmentPage'
import { SwitchedOff } from './SwitchedOff'
import { DataQuality } from './DataQuality'
import { BiometricPage } from './BiometricPage'
import { PositionsPage } from './PositionsPage'
import { GazettedHolidaysPage } from './GazettedHolidaysPage'
import { PollPage } from './PollPage'
import { GeoLocationPage } from './GeoLocationPage'
import { ProcessOvertime } from './ProcessOvertime'
import { CompanySettingsPage } from './CompanySettingsPage'
import { EmailSettingsPage } from './EmailSettingsPage'
import { DocumentManagementPage } from './DocumentManagementPage'
import { CardTemplatePage } from './CardTemplatePage'
import { OrganizationSettingsFrame, ORG_SETTINGS_IDS, SystemConfiguration } from './OrganizationSettingsFrame'
import { emailDomainCatalog, customFieldCatalog, dayCloseCatalog, monthCloseCatalog, projectCatalog, taskCatalog } from '../../data/orgCatalogs'
import { UploadPayrollPage } from '../payroll/UploadPayrollPage'
import { LetterTemplates } from '../letters/LetterTemplates'
import { IssueLetter } from '../letters/IssueLetter'
import { LettersRegister } from '../letters/LettersRegister'
import { RaiseIssue, TicketList } from '../helpdesk/HelpDesk'
import { SystemLogs } from './SystemLogs'
import { DatabasePage } from './DatabasePage'

const titles: Record<ModuleId, string> = {
  organization: 'Organization',
  recruitment: 'Recruitment',
  employee: 'Employee',
  attendance: 'Attendance',
  leave: 'Leave',
  payroll: 'Payroll',
  others: 'Others',
  separation: 'Employee Separation',
  letters: 'Letters',
  helpdesk: 'Help Desk',
}

const approverFilters: Filter[] = scopeFilters(
  { key: 'employee', label: 'Employee', type: 'select', options: { employees: 'name' }, all: '--ALL--' },
  { key: 'code', label: 'Employee Code', type: 'text', placeholder: 'Employee Code' },
  { key: 'name', label: 'Employee Name', type: 'text', placeholder: 'Employee Name' },
)

const ATTENDANCE_REQUESTS = ['request', 'ExemptionRequest', 'worksheet', 'ShiftRequest', 'ShiftTransferRequest']
const request = (id: string) => <RequestPage key={id} spec={specFor(id) as Spec} />

function isModule(value: string): value is ModuleId {
  return value in moduleMenus
}

export function ModuleIndex() {
  const { module = '' } = useParams()
  const { account } = useApp()
  if (!isModule(module)) return <Navigate to="/" replace />
  const first = firstOpen(account, module, moduleMenus[module].map((item) => item.id))
  return first ? <Navigate to={`/${module}/${first}`} replace /> : <NoAccess />
}

export function CatalogPage() {
  const { module = '', section = '' } = useParams()
  const { account } = useApp()
  if (!isModule(module)) return <Navigate to="/" replace />
  const menu = moduleMenus[module]
  const item = findMenuItem(menu, section)
  if (!item) return <Navigate to={`/${module}/${menu[0].id}`} replace />
  if (!canOpen(account, module, item.id)) return <ModuleFrame title={titles[module]} menu={menu} base={`/${module}`}><NoAccess /></ModuleFrame>

  let body = null
  if (item.kind === 'custom') {
    if (module === 'organization' && item.id === 'system-logs') body = <SystemLogs />
    else if (module === 'organization' && item.id === 'database') body = <DatabasePage />
    else if (module === 'organization' && item.id === 'department') body = <DepartmentPage />
    else if (module === 'organization' && item.id === 'announcement') body = <AnnouncementPage />
    else if (module === 'organization' && item.id === 'constant') body = <ConstantPage />
    else if (module === 'organization' && item.id === 'biometricDeviceSettings') body = <BiometricPage />
    else if (module === 'organization' && item.id === 'positions') body = <PositionsPage />
    else if (module === 'organization' && item.id === 'Poll') body = <PollPage />
    else if (module === 'organization' && item.id === 'gazettedHolidays') body = <GazettedHolidaysPage />
    else if (module === 'organization' && item.id === 'OrganizationSetting') body = <SystemConfiguration />
    else if (module === 'organization' && item.id === 'customFields') body = <Panel title="Custom Field"><CatalogTable key="custom-field" def={customFieldCatalog} /></Panel>
    else if (module === 'organization' && item.id === 'companySettings') body = <Panel title="Company Settings"><CompanySettingsPage /></Panel>
    else if (module === 'organization' && item.id === 'documentManagement') body = <DocumentManagementPage />
    else if (module === 'organization' && item.id === 'IdCardTemplate') body = <CardTemplatePage />
    else if (module === 'organization' && item.id === 'emailSettings') body = <Panel title="Email Settings"><EmailSettingsPage /></Panel>
    else if (module === 'organization' && item.id === 'emailDomainSetting') body = <Panel title="Email Domain Setting"><CatalogTable key="email-domain" def={emailDomainCatalog} /></Panel>
    else if (module === 'organization' && item.id === 'project') body = <Panel title="Project"><CatalogTable key="projectCatalog" def={projectCatalog} /></Panel>
    else if (module === 'organization' && item.id === 'Task') body = <Panel title="Task"><CatalogTable key="taskCatalog" def={taskCatalog} /></Panel>
    else if (module === 'organization' && item.id === 'MonthClose') body = <Panel title="Month Close"><CatalogTable key="monthCloseCatalog" def={monthCloseCatalog} /></Panel>
    else if (module === 'organization' && item.id === 'dayClose') body = <Panel title="Day Close"><CatalogTable key="day" def={dayCloseCatalog} extra={<ProcessOvertime />} /></Panel>
    else if (module === 'organization' && item.id === 'ipRestriction') body = <GeoLocationPage />
    else if (module === 'employee' && item.id === 'list') body = <EmployeeList />
    else if (module === 'employee' && SECTION_OF_ROUTE[item.id]) body = <EmployeeSettingsPage route={item.id} />
    else if (module === 'employee' && item.id === 'EmployeeRole') body = <EmployeeRolePage />
    else if (module === 'employee' && item.id === 'EmployeeApproval') body = <EmployeeApprovals />
    else if (module === 'employee' && item.id === 'DataQuality') body = <DataQuality />
    else if (module === 'employee' && item.id === 'AmmendEmployeeDepartment') body = <AmendDepartment />
    else if (module === 'employee' && specFor(item.id)) body = <RequestPage key={item.id} spec={specFor(item.id)!} />
    else if (module === 'attendance' && ATTENDANCE_REQUESTS.includes(item.id)) body = request(item.id)
    else if (module === 'attendance' && item.id === 'timeSheetApproval') {
      body = <ApprovalsPage key="att" title="Attendance Approvals" filters={approverFilters} dashboard
        screens={[['request', 'Attendance Request'], ['ExemptionRequest', 'Exemption Request'], ['worksheet', 'Work Sheet'], ['ShiftRequest', 'Shift Request'], ['attendanceClose', 'Attendance Close']]}
        columns={[{ label: 'Request Date', cell: (row) => displayDate(row.data.values?.AttendanceDate ?? row.data.values?.Date ?? row.data.values?.ShiftDate) || row.data.addedOn.split(' ')[0] }]} />
    }
    else if (module === 'attendance' && item.id === 'shiftTransferApproval') {
      body = <ApprovalsPage key="shift" title="Shift Transfer Approval" flagFirst filters={approverFilters} dateKeys={['FromDate', 'ToDate']} screens={[['ShiftTransferRequest', 'Shift Transfer Request']]}
        columns={[{ label: 'From Date', cell: (row) => displayDate(row.data.values?.FromDate) || '--' }, { label: 'To Date', cell: (row) => displayDate(row.data.values?.ToDate) || '--' }]} />
    }
    else if (module === 'attendance' && item.id === 'schedule') body = <SchedulePage />
    else if (module === 'attendance' && item.id === 'attendanceClose') body = <AttendanceClosePage />
    else if (module === 'attendance' && item.id === 'ammendAttendance') body = <AmendAttendance />
    else if (module === 'attendance' && item.id === 'ammendEmployeeShift') body = <AmendEmployeeShift />
    else if (module === 'attendance' && item.id === 'AttendanceSettings') body = <ModuleSettings title="Attendance Settings" tabs={ATTENDANCE_SETTINGS} />
    else if (module === 'leave' && item.id === 'request') body = request('leave-request')
    else if (module === 'leave' && item.id === 'CompensationLeave') body = request('CompensationLeave')
    else if (module === 'leave' && item.id === 'leaveApproval') {
      body = <ApprovalsPage key="leave" title="Leave Approvals" filters={approverFilters} screens={[['leave-request', 'Leave Request'], ['CompensationLeave', 'Compensation Leave']]}
        columns={[
          { label: 'Leave Period', cell: (row) => <KeyValue rows={[['From', displayDate(row.data.values?.FromDate ?? row.data.values?.Date) || '--'], ['To', displayDate(row.data.values?.ToDate ?? row.data.values?.Date) || '--']]} /> },
          { label: 'Leave Details', cell: (row) => <KeyValue rows={[['Leave Type', row.data.values?.LeaveType ?? '--'], ['Days', row.data.values?.Days ?? row.data.values?.LeaveCount ?? '--']]} /> },
        ]} />
    }
    else if (module === 'leave' && item.id === 'LeaveSettings') {
      body = <ModuleSettings title="Leave Settings" tabs={LEAVE_SETTINGS} render={{ leaveQuota: () => <StaffingReport kind="quota" />, OpeningleaveBalance: () => <StaffingReport kind="balance" /> }} />
    }
    else if (module === 'separation' && item.id === 'EmployeeExit') body = request('EmployeeExit')
    else if (module === 'separation' && item.id === 'FinalSettlement') body = <FinalSettlementPage />
    else if (module === 'separation' && item.id === 'ExitInterview') body = <ExitInterviewPage />
    else if (module === 'separation' && item.id === 'ClearanceApproval') {
      body = <ApprovalsPage key="clearance" title="Employee Clearance" filters={approverFilters} screens={[['ClearanceApproval', 'Clearance']]} columns={clearanceColumns} />
    }
    else if (module === 'separation' && item.id === 'EmpSeparationApprovals') body = <PayslipApprovals key="fnf" type="FnF" title="Employee Separation Approvals" />
    else if (module === 'separation' && item.id === 'EmployeeSeprationSettings') body = <ModuleSettings title="E. Separation Settings" tabs={SEPARATION_SETTINGS} />
    else if (module === 'payroll' && item.id === 'setup') body = <PayrollSetupPage />
    else if (module === 'payroll' && item.id === 'SalarySetup') body = <SalarySetupPage />
    else if (module === 'payroll' && item.id === 'generatePayroll') body = <ProcessPayroll />
    else if (module === 'payroll' && item.id === 'UploadPayroll') body = <UploadPayrollPage />
    else if (module === 'payroll' && item.id === 'PayslipApprovals') body = <PayslipApprovals />
    else if (module === 'payroll' && item.id === 'processSalaryDistribution') body = <ProcessSalaryDistribution />
    else if (module === 'payroll' && item.id === 'FundManagement') body = <Panel title="Fund Management"><CatalogTable def={fundManagement} extra={<ButtonLink to="/reports/providentfundsreport">View Report</ButtonLink>} /></Panel>
    else if (module === 'payroll' && item.id === 'PayrollSettings') body = <ModuleSettings title="Payroll Settings" tabs={PAYROLL_SETTINGS} />
    else if (module === 'payroll' && item.id === 'PayrollApprovals') {
      body = <ApprovalsPage key="payroll" title="Payroll Approvals" filters={approverFilters} screens={PAYROLL_REQUESTS} requester
        columns={[{ label: 'Amount', cell: (row) => row.data.values?.Amount ?? row.data.values?.LoanAmount ?? '--' }]} />
    }
    else if (module === 'payroll' && specFor(item.id)) body = request(item.id)
    else if (module === 'letters' && item.id === 'my') body = <LettersRegister key="my" mine />
    else if (module === 'letters' && item.id === 'LetterRequest') body = request('LetterRequest')
    else if (module === 'letters' && item.id === 'issue') body = <IssueLetter />
    else if (module === 'letters' && item.id === 'register') body = <LettersRegister key="register" />
    else if (module === 'letters' && item.id === 'approval') {
      body = <ApprovalsPage key="letters" title="Letter Approvals" filters={approverFilters} screens={[['LetterRequest', 'Letter Request']]}
        columns={[{ label: 'Letter', cell: (row) => <KeyValue rows={[['Letter', row.data.values?.LetterType ?? '--'], ['To', row.data.values?.AddressedTo ?? '--'], ['Purpose', row.data.values?.Purpose ?? '--']]} /> }]} />
    }
    else if (module === 'letters' && item.id === 'templates') body = <LetterTemplates />
    else if (module === 'helpdesk' && item.id === 'raise') body = <RaiseIssue />
    else if (module === 'helpdesk' && item.id === 'mine') body = <TicketList key="mine" />
    else if (module === 'helpdesk' && item.id === 'all') body = <TicketList key="all" all />
    else if (module === 'recruitment' || module === 'others') body = <SwitchedOff module={module} />
  } else if (item.kind === 'settings') {
    body = <SettingsForm id={item.id} title={item.label} blurb={item.blurb} fields={item.fields} tabs={item.tabs} actions={item.actions} />
  } else {
    body = <MasterList item={item} listKey={`${module}:${item.id}`} />
  }

  return (
    <ModuleFrame title={titles[module]} menu={menu} base={`/${module}`}>
      {module === 'organization' && ORG_SETTINGS_IDS.has(item.id) ? <OrganizationSettingsFrame>{body}</OrganizationSettingsFrame> : body}
    </ModuleFrame>
  )
}
