import { chromium } from 'playwright';
import { mkdirSync, writeFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const outDir = join(__dirname, '..', 'docs', 'FlowHCM-Manual', 'screenshots');
const cacheDir = 'd:\\AI_CACHE\\temp\\cursor\\screenshots';
mkdirSync(outDir, { recursive: true });
mkdirSync(cacheDir, { recursive: true });

const COOKIE = process.env.FLOWHCM_COOKIE;
if (!COOKIE) throw new Error('Set FLOWHCM_COOKIE to a FlowHCM session cookie before running this script.');

const payroll = [
  'PayrollSetup', 'SalarySetup', 'generatePayroll', 'PayrollApprovals', 'PayslipApprovals', 'AdvanceSalary',
  'leaveEncashment', 'OvertimeRequest', 'Allowance', 'taxAdjustment', 'Deduction', 'Bonus', 'Reimbursement',
  'processSalaryDistribution', 'Commission', 'loanRequest', 'loanAdjustment', 'ProfitFund', 'FundManagement',
  'salaryChanges', 'pfWithdrawal', 'HoldSalary', 'gratuitywithdrawal', 'OpeningPF', 'EmployeeRecurringAllowances',
  'EmployeeRecurringDeductions', 'FiscalYear', 'GeneralLoanType', 'ForexExchangeRate', 'CPR', 'taxAdjustmentType',
  'withholdingTaxType', 'SalaryDistribution', 'AllowanceRate', 'PayrollSettings', 'budgetedloan',
];
const reports = [
  'attendanceReport', 'hrReport', 'leaveReport', 'payrollReport', 'empSeparationReport', 'assetReport',
  'expenseReport', 'recruitmentReport', 'performanceReport', 'integrationReport', 'budgetReport',
  'travellingReport', 'DeskManagementReport', 'trainingReport', 'helpdeskReport', 'pieceworkReport',
];
const separation = [
  'EmployeeExit', 'FinalSettlement', 'ClearanceApproval', 'ExitInterview', 'EmpSeparationApprovals',
  'ClearanceTemplate', 'ExitInterviewQuestionnaireCategory', 'ExitInterviewTemplate', 'EmployeeSeprationSettings',
];
const others = [
  'jobRequest', 'JobPost', 'jobCandidate', 'Screening', 'shortlist', 'interviewSchedules', 'Evaluation',
  'HiringApprovals', 'RecruitmentApprovals', 'InterviewTemplate', 'expenseRequest', 'advanceExpenseRequest',
  'ExpenseApprovals', 'ExpenseCategory', 'AssetRequest', 'AssetReturnRequest', 'AssetApprovals', 'ticketrequest',
  'helpdesktickets', 'PerformanceSetup', 'performanceReview', 'employeeLetters', 'letterApprovals',
  'travellingrequest', 'travellingApproval', 'automatedReport', 'automatedAlerts', 'planning', 'budgeting',
  'employeeOnBoard', 'onBoardingApproval', 'pieceWorkRequest', 'pieceWorkApproval', 'deskRequest',
  'TrainingRequest', 'TrainingApproval', 'emailSetup', 'emailSettings', 'JVReportIntegration',
  'integrationSettings', 'muqeemIntegration', 'abhiIntegration',
];

const captured = [];
const failed = [];

function isDashboardHash(hash) {
  const norm = hash.replace(/^#\/?/, '').toLowerCase();
  return norm === 'dashboard' || norm.startsWith('dashboard/');
}

async function saveShot(page, filename) {
  const base = filename.replace(/\.png$/i, '');
  await page.screenshot({ path: join(cacheDir, `${base}.png`) });
  await page.screenshot({ path: join(outDir, `${base}.png`) });
}

async function captureHash(page, id) {
  await page.goto(`https://ourbasecamp.flowhcm.com/#/${id}`, { waitUntil: 'domcontentloaded', timeout: 60000 });
  await page.waitForTimeout(2200);
  const hash = await page.evaluate(() => location.hash);
  if (isDashboardHash(hash)) {
    failed.push({ id, reason: 'redirected to dashboard', hash });
    return false;
  }
  await saveShot(page, `${id}.png`);
  captured.push(id);
  return true;
}

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
await context.addCookies([
  {
    name: 'globals',
    value: decodeURIComponent(COOKIE.replace(/^globals=/, '')),
    domain: 'ourbasecamp.flowhcm.com',
    path: '/',
  },
]);
const page = await context.newPage();
await page.goto('https://ourbasecamp.flowhcm.com/#/dashboard', { waitUntil: 'domcontentloaded', timeout: 60000 });
await page.waitForTimeout(2000);
const startHash = await page.evaluate(() => location.hash);
if (startHash.toLowerCase().includes('signin') || startHash.toLowerCase().includes('qrcode')) {
  await browser.close();
  console.log(JSON.stringify({ error: 'Session invalid', startHash, captured, failed }));
  process.exit(1);
}

const onlyActions = process.env.ONLY_ACTIONS === '1';
if (!onlyActions) {
  for (const id of payroll) await captureHash(page, id);
  for (const id of reports) await captureHash(page, id);
  for (const id of separation) await captureHash(page, id);
  for (const id of others) await captureHash(page, id);
}

const actionShots = [];
const actions = [
  { id: 'employee-add', path: 'employee' },
  { id: 'leaveRequest-add', path: 'leaveRequest' },
  { id: 'attendanceRequest-add', path: 'attendanceRequest' },
  { id: 'department-add', path: 'department' },
  { id: 'announcement-add', path: 'announcement' },
  { id: 'OvertimeRequest-add', path: 'OvertimeRequest' },
  { id: 'loanRequest-add', path: 'loanRequest' },
  { id: 'AdvanceSalary-add', path: 'AdvanceSalary' },
  { id: 'EmployeeExit-add', path: 'EmployeeExit' },
  { id: 'generatePayroll-run', path: 'generatePayroll', extra: 'run' },
];

async function clickActionButton(page, mode) {
  const clicked = await page.evaluate((mode) => {
    const texts = mode === 'run' ? [/^\s*run\b/i, /^\s*ok\b/i, /process/i] : [/^\s*add\b/i, /^\s*apply\b/i, /^\s*new\b/i];
    const els = [...document.querySelectorAll('button,a,span,input[type=button]')];
    for (const re of texts) {
      const el = els.find((e) => re.test((e.textContent || e.value || '').trim()));
      if (el) {
        el.click();
        return (el.textContent || el.value || '').trim();
      }
    }
    return null;
  }, mode);
  return clicked;
}

for (const { id, path, extra } of actions) {
  await page.goto(`https://ourbasecamp.flowhcm.com/#/${path}`, { waitUntil: 'domcontentloaded' });
  await page.waitForTimeout(2200);
  const hash = await page.evaluate(() => location.hash);
  if (isDashboardHash(hash)) {
    failed.push({ id, reason: 'redirected to dashboard', hash });
    continue;
  }
  const label = await clickActionButton(page, extra === 'run' ? 'run' : 'add');
  await page.waitForTimeout(1200);
  await saveShot(page, `${id}.png`);
  actionShots.push(id);
  await page.keyboard.press('Escape');
  await page.waitForTimeout(500);
}

// Report tree variants (attendance + hr)
await page.goto('https://ourbasecamp.flowhcm.com/#/attendanceReport', { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2200);
const tree = page.locator('.dx-treeview-node, [role=treeitem], .treeview li, .dx-treeview-item');
const tcount = await tree.count();
const attNames = ['detail', 'summary'];
for (let i = 0; i < Math.min(3, tcount) && i < attNames.length; i++) {
  await tree.nth(i).click();
  await page.waitForTimeout(1500);
  const vid = `attendanceReport-${attNames[i]}`;
  await saveShot(page, `${vid}.png`);
  captured.push(vid);
}
await page.goto('https://ourbasecamp.flowhcm.com/#/hrReport', { waitUntil: 'domcontentloaded' });
await page.waitForTimeout(2200);
const hrLink = page.getByText(/employee list/i).first();
if (await hrLink.count()) {
  await hrLink.click();
  await page.waitForTimeout(1500);
  await saveShot(page, 'hrReport-employeeList.png');
  captured.push('hrReport-employeeList');
}

const lastUrl = page.url();
await browser.close();
const result = { captured, failed, actionShots, lastUrl, totalCopiedToDocs: captured.length + actionShots.length };
writeFileSync(join(outDir, '_capture-batch-result.json'), JSON.stringify(result, null, 2));
console.log(JSON.stringify(result));
