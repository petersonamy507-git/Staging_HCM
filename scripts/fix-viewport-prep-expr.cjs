const id = process.argv[2];
if (!id) process.exit(1);
const REPORT_HASHES = {
  attendanceReport: '#/attendanceReport?reportType=attendancedetail',
  hrReport: '#/hrReport?reportType=employeelistreport',
  leaveReport: '#/leaveReport?reportType=leaveRequest',
  payrollReport: '#/payrollReport?reportType=payslip',
};
const expr = `(async () => {
  const id = ${JSON.stringify(id)};
  const reportHashes = ${JSON.stringify(REPORT_HASHES)};
  const hash = reportHashes[id] || ('#/' + id);
  location.hash = hash;
  await new Promise(r => setTimeout(r, 2600));
  window.scrollTo(0, 0);
  const applyBtns = [...document.querySelectorAll('button, input[type="button"], a')].filter(b =>
    /^Apply$/i.test((b.innerText || b.value || '').trim()) && b.offsetParent !== null
  );
  const filterEls = [...document.querySelectorAll('button, a, span, div, label')].filter(el => {
    const t = (el.innerText || el.textContent || '').trim();
    return t === 'Filters' && el.offsetParent !== null && el.children.length < 8;
  });
  if (filterEls.length && applyBtns.length) {
    filterEls[0].click();
    await new Promise(r => setTimeout(r, 700));
  }
  for (const kw of ['Add', 'Export', 'Show Records']) {
    const btns = [...document.querySelectorAll('button, a')].filter(b =>
      (b.innerText || '').includes(kw) && b.offsetParent
    );
    if (btns.length) {
      btns[0].scrollIntoView({ block: 'start' });
      window.scrollBy(0, -70);
      break;
    }
  }
  return { hash: location.hash, scrollY: window.scrollY };
})()`;
process.stdout.write(expr);
