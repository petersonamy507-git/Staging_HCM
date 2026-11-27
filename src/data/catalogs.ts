// Module catalogs shown as tabs under Attendance Settings and Leave Settings, transcribed from
// "FlowHCM All Module Screenshot.docx" (Attendance Settings 0519-0530, Leave Settings 0551-0569).
// They use the same table and form as Organization > Constant and are stored under /records/catalog-<id>,
// which every signed-in user may read because the request forms draw their options from them.
import { orgCatalogById } from './orgCatalogs'
import { constantById, constantScreen, type ConstantDef, type ConstField } from './constants'
import { payrollCatalogById } from './payrollCatalogs'

const YES_NO = ['No', 'Yes']
const yesNo = (key: string, label: string, defaultValue = 'No'): ConstField => ({ key, label, type: 'select', options: defaultValue === 'Yes' ? ['Yes', 'No'] : YES_NO, defaultValue })
const num = (key: string, label: string, extra: Partial<ConstField> = {}): ConstField => ({ key, label, type: 'number', ...extra })
const time = (key: string, label: string, required = false): ConstField => ({ key, label, type: 'time', required })

export const ATTENDANCE_FLAGS = ['Late', 'Half Day', 'Short Day', 'Early', 'Absent For Short Time', 'Missing Entry', 'Absent']

export const catalogs: ConstantDef[] = [
  {
    id: 'letter-template', screen: 'catalog-letter-template', label: 'Letter Template', title: 'Letter Template', add: 'Add Letter Template', deletable: true, active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Letter Name', required: true },
      { key: 'subject', label: 'Subject', required: true },
      { key: 'body', label: 'Letter Text', type: 'textarea', required: true },
      { key: 'fields', label: 'Extra Inputs (one per line)', type: 'lines', placeholder: 'Effective Date' },
      { key: 'category', label: 'Category', type: 'select', options: ['Hiring', 'Employment', 'Compensation', 'Discipline', 'Separation'], defaultValue: 'Employment' },
      yesNo('requestable', 'Employees Can Request It'),
    ],
    columns: [{ label: 'Letter', field: 'name' }, { label: 'Category', field: 'category' }, { label: 'Employees Can Request', field: 'requestable', tick: true }],
  },
  {
    id: 'shift', screen: 'catalog-shift', label: 'Shift Plan', title: 'Shift Plan', add: 'Add New Shift', modalTitle: 'Add Shift Plan', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Shift Name', required: true },
      { key: 'code', label: 'Shift Code', required: true },
      time('start', 'Start Time', true), time('end', 'End Time', true),
      time('minStart', 'Min Start Time'), time('maxStart', 'Max Start Time'),
      yesNo('prevDay', 'This Shift start from previous day'), yesNo('nextDay', 'This Shift end on next day'),
      yesNo('hasBreak', 'This Shift have break'),
      { ...time('breakFrom', 'Break From Time'), showWhen: { field: 'hasBreak', values: ['Yes'] } },
      { ...time('breakTo', 'Break To Time'), showWhen: { field: 'hasBreak', values: ['Yes'] } },
      time('signIn', 'Sign In Time Limit:'), time('signOut', 'Sign Out Time Limit:'),
      // What the Shift Plan Detail Report prints besides the above (FlowHCM keeps them with the shift); appended so the positions of the fields above do not move.
      time('signOutStart', 'Sign Out Start Time Limit'), time('signOutEnd', 'Sign Out End Time Limit'), yesNo('ruleBased', 'Shift Rule Based'),
      time('lateFrom', 'Flag Late From Time'), time('lateTo', 'Flag Late To Time'), yesNo('lateStartNext', 'Late Start On Next Day'), yesNo('lateEndNext', 'Late End On Next Day'),
      time('earlyFrom', 'Flag Early From Time'), time('earlyTo', 'Flag Early To Time'), yesNo('earlyStartNext', 'Early Start On Next Day'), yesNo('earlyEndNext', 'Early End On Next Day'),
      time('halfFrom', 'Flag Half Day From Time'), time('halfTo', 'Flag Half Day To Time'), yesNo('halfStartNext', 'Half Day Start On Next Day'), yesNo('halfEndNext', 'Half Day End On Next Day'),
      num('shortHours', 'Hour For Short Days'), yesNo('shortBetween', 'Is Between Shift (Short Timed)'), num('absentHours', 'Hour For Absent Short'), yesNo('absentBetween', 'Is Between Shift (Absent For Short Timed)'),
    ],
    columns: [
      { label: 'Code', field: 'code' }, { label: 'Name', field: 'name' }, { label: 'Start Time', field: 'start' }, { label: 'End Time', field: 'end' },
      { label: 'Company Time', detail: ['minStart', 'maxStart'], detailLabels: { minStart: 'Start Time', maxStart: 'End Time' } }, { label: 'Active', active: true }, { label: 'Multiple Day Shift', field: 'nextDay', tick: true },
    ],
  },
  {
    id: 'exemption-reason-type', screen: 'catalog-exemption-reason-type', label: 'Exemption Request Type', title: 'Exemption Request Type', add: 'Add New Type', modalTitle: 'Add Exemption Reason Type', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Reason Name', required: true },
      yesNo('validate', 'Validate Request With Respect To Min Working Hrs'),
      { ...num('minHours', 'Min Working Hrs'), showWhen: { field: 'validate', values: ['Yes'] } },
      yesNo('description', 'Allow Description'),
    ],
    columns: [
      { label: 'Reason Name', field: 'name' }, { label: 'Allow Description', field: 'description', tick: true, cross: true },
      { label: 'Validate Request', field: 'validate', tick: true, cross: true }, { label: 'Min Working Hrs', field: 'minHours' }, { label: 'Active', active: true },
    ],
  },
  {
    id: 'attendance-reason-type', screen: 'catalog-attendance-reason-type', label: 'Attendance Reason Type', title: 'Attendance Reason Type', add: 'Add New Type', modalTitle: 'Add Attendance Reason Type', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Reason Name', required: true },
      yesNo('attachment', 'Attachment Allowed'),
      { ...yesNo('mandatory', 'Attachment Mandatory'), showWhen: { field: 'attachment', values: ['Yes'] } },
    ],
    columns: [{ label: 'Reason Name', field: 'name' }, { label: 'Attachment Allowed', field: 'attachment', tick: true, cross: true }, { label: 'Attachment Mandatory', field: 'mandatory', tick: true, cross: true }, { label: 'Active', active: true }],
  },
  {
    id: 'attendance-penalty-rule', screen: 'catalog-attendance-penalty-rule', label: 'Attendance Penalty Rule', title: 'Attendance Penalty Rule', add: 'Add New Rule', deletable: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Rule Name', required: true },
      { key: 'group', label: 'Employee Group', type: 'select', from: 'employee-group', defaultValue: '--ALL--', required: true },
      { key: 'flag', label: 'Attendance Flag', type: 'select', options: ATTENDANCE_FLAGS, defaultValue: 'Late' },
      { key: 'action', label: 'Action', type: 'select', options: ['Deduct Leave based on Count', 'Deduct Salary based on Count'], defaultValue: 'Deduct Leave based on Count' },
      num('flagCount', 'Flag Count', { required: true }),
      { key: 'conditional', label: 'Conditional Exemption', type: 'select', options: ['None', 'Exempt If Monthly Hours Completed'], defaultValue: 'None' },
      { key: 'quantity', label: 'Effect Quantity', type: 'select', options: ['0.5', '1', '1.5', '2'], defaultValue: '0.5' },
      { key: 'frequency', label: 'Effect Frequency', type: 'select', options: ['Once', 'Every Time'], defaultValue: 'Once' },
      { key: 'gender', label: 'Gender', type: 'select', options: ['ALL', 'Male', 'Female'], defaultValue: 'ALL' },
      { key: 'status', label: 'Employee Status', type: 'select', from: 'employee-status', defaultValue: 'ALL' },
      num('exempted', 'Exempted Count', { defaultValue: '0' }),
      { key: 'duration', label: 'Exempted Penalty Duration', type: 'multi', options: ['Full Day', 'Half Day'], required: true },
      yesNo('missing', 'Apply Penalty On Missing Attendance'), yesNo('beginning', 'Calculate From Beginning'),
      { key: 'sequence', label: 'Leave deduction sequence', type: 'lines', placeholder: 'Leave type' },
    ],
    columns: [
      { label: 'Name', field: 'name' }, { label: 'Flag', field: 'flag' }, { label: 'Flag Count', field: 'flagCount' }, { label: 'Exempted Count', field: 'exempted' },
      { label: 'Effect Frequency', field: 'frequency' }, { label: 'Exemption', field: 'conditional' }, { label: 'Effect Quantity', field: 'quantity' },
    ],
  },
  {
    id: 'leave-type', screen: 'catalog-leave-type', label: 'Leave Type Setting', title: 'Leave Type', add: 'Add Leave Type', modalTitle: 'Add Leave Type', deletable: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Title', required: true },
      num('entitled', 'Leave Entitled', { required: true }),
      { key: 'statuses', label: 'Employee Status', type: 'multi', from: 'employee-status', required: true },
      { key: 'groups', label: 'Employee Group', type: 'multi', from: 'employee-group', required: true },
      { key: 'grades', label: 'Employee Grade', type: 'multi', from: 'grade' },
      { key: 'gender', label: 'Gender', type: 'select', options: ['--ALL--', 'Male', 'Female'], defaultValue: '--ALL--' },
      yesNo('paid', 'Paid Leave', 'Yes'),
      yesNo('onHoliday', 'Eligibility To Request Leave On Holiday'), yesNo('onGazetted', 'Eligibility to Request Leave on Gazetted Holiday'),
      yesNo('sandwich', 'Deduct Sandwich Days'), yesNo('club', 'Deduct Club Days'),
      yesNo('byEmployee', 'Is Start Quota According To Employee'), yesNo('encashment', 'Leave Encashment'),
      { key: 'accrual', label: 'Leave Accrual', type: 'select', options: ['Full leaves quota will be assigned from the month of joining', 'Leaves will be accrued monthly', 'After Specific Days'], defaultValue: 'Full leaves quota will be assigned from the month of joining' },
      num('afterDays', 'After Specific Days', { defaultValue: '0' }),
      { key: 'availFrom', label: 'Allow Employee To Avail Leave', type: 'select', options: ['From Joining Date', 'From Confirmation Date'], defaultValue: 'From Joining Date' },
      num('availAfter', 'Avail Leave After Specific Days', { defaultValue: '0' }),
      num('beforeConfirmation', 'Take Leave(s) Before Confirmation Date', { defaultValue: '0' }),
      yesNo('compensation', 'Allow Compensation', 'Yes'), yesNo('proRata', 'Pro-Rata Based Leaves Quota Assignment:', 'Yes'), yesNo('carryOver', 'Leave Carry Over'),
      num('attachmentDays', 'Required Attachment For Fullday on Minimum Day(s)', { defaultValue: '0' }),
      num('monthly', 'Monthly Leave Allowed', { defaultValue: '0' }),
      { key: 'requestBefore', label: 'Request Before Leave Day(s)', type: 'select', options: ['None', '1', '2', '3', '5', '7', '15', '30'], defaultValue: 'None' },
      { key: 'beforeDays', label: 'Eligibility To Request Leave Before Specific Day(s)', type: 'select', options: ['None', '1', '2', '3', '5', '7', '15', '30'], defaultValue: 'None' },
      { key: 'afterDaysReq', label: 'Eligibility To Request Leave After Specific Day(s)', type: 'select', options: ['None', '1', '2', '3', '5', '7', '15', '30'], defaultValue: 'None' },
      yesNo('consecutive', 'Necessary To Have Consecutive Days?'),
      { key: 'chain', label: 'Approval', type: 'chain', chainKey: (values) => `leave-request:${String(values.name ?? '').trim()}` },
      { key: 'durations', label: 'Leave Duration', type: 'multi', options: ['Full Day', 'Half Day'], required: true },
    ],
    columns: [
      { label: 'Title', field: 'name' }, { label: 'Leave Entitled', field: 'entitled' }, { label: 'Leave Encashment', field: 'encashment' },
      { label: 'ProRata Based', field: 'proRata' }, { label: 'Carry Forward', field: 'carryOver' },
    ],
  },
  {
    id: 'leave-reason-type', screen: 'catalog-leave-reason-type', label: 'Leave Reason Type', title: 'Leave Reason Type', add: 'Add New Type', modalTitle: 'Add Leave Reason Type', active: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Reason Name', required: true },
      { key: 'leaveTypes', label: 'Leave Type', type: 'multi', from: 'leave-type' },
      yesNo('description', 'Description'),
      num('days', 'Days', { defaultValue: '1' }),
      yesNo('restrict', 'Do you want to restrict multiple leaves on this reason type?'),
    ],
    columns: [{ label: 'Reason Name', field: 'name' }],
  },
  {
    id: 'clearance-template', screen: 'catalog-clearance-template', label: 'Clearance Template', title: 'Clearance Template', add: 'Add Clearance Template', modalTitle: 'Clearance Template', deletable: true, actionLabel: 'Action',
    fields: [{ key: 'name', label: 'Clearance Template', required: true }, { key: 'chain', label: 'Approval', type: 'chain', maxLevels: 10 }],
    columns: [{ label: 'Clearance Template', field: 'name' }],
  },
  {
    id: 'questionnaire-category', screen: 'catalog-questionnaire-category', label: 'Questionnaire Category', title: 'Questionnaire Category', add: 'Add New Category', modalTitle: 'Questionnaire Category', active: true, actionLabel: 'Action',
    fields: [{ key: 'name', label: 'Questionnaire Category Title', required: true }],
    columns: [{ label: 'Questionnaire Category Title', field: 'name' }],
  },
  {
    id: 'exit-interview-template', screen: 'catalog-exit-interview-template', label: 'Exit Interview Template', title: 'Exit Interview Template', add: 'Add Exit Interview Template', modalTitle: 'Exit Interview Template', deletable: true, actionLabel: 'Action',
    fields: [
      { key: 'name', label: 'Exit Interview Template', required: true },
      { key: 'mapCategory', label: 'Map Category', type: 'select', options: ['No', 'Yes'], defaultValue: 'No' },
      { key: 'questions', label: 'Questions', type: 'lines', required: true, placeholder: 'Question (start with "Category: " when Map Category is Yes)' },
    ],
    columns: [{ label: 'Exit Interview Template', field: 'name' }],
  },
]

export const catalogById = (id: string) => catalogs.find((item) => item.id === id)

/** A constant or module catalog by id (used for the `from` option lookups). */
export const anyDef = (id: string) => catalogById(id) ?? payrollCatalogById(id) ?? orgCatalogById(id) ?? constantById(id)

export const screenOf = (def: ConstantDef) => def.screen ?? constantScreen(def.id)
