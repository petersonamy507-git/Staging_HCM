const id = process.argv[2];
if (!id) process.exit(1);
const expr = `(async()=>{
  const id = ${JSON.stringify(id)};
  window.scrollTo(0,0);
  if(id.startsWith('dashboard-')) location.hash='#/dashboard';
  else location.hash='#/'+id;
  await new Promise(r=>setTimeout(r,2800));
  window.scrollTo(0,0);
  document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape',bubbles:true}));
  if(id==='dashboard-attendance'){ const el=[...document.querySelectorAll('a,button,span')].find(e=>/ATTENDANCE DASHBOARD/i.test(e.textContent||'')); if(el) el.click(); await new Promise(r=>setTimeout(r,1500));}
  if(id==='dashboard-payroll'){ const el=[...document.querySelectorAll('a,button,span')].find(e=>/PAYROLL DASHBOARD/i.test(e.textContent||'')); if(el) el.click(); await new Promise(r=>setTimeout(r,1500));}
  if(id==='dashboard-employee-matrix'){ const el=[...document.querySelectorAll('a,button,span')].find(e=>/EMPLOYEE MATRIX/i.test(e.textContent||'')); if(el) el.click(); await new Promise(r=>setTimeout(r,1500));}
  if(id==='dashboard-organogram'){ const el=[...document.querySelectorAll('a,button,span')].find(e=>/ORGANOGRAM/i.test(e.textContent||'')); if(el) el.click(); await new Promise(r=>setTimeout(r,1500));}
  if(id==='dashboard-ess'){ const el=[...document.querySelectorAll('a,button,span')].find(e=>/ESS DASHBOARD/i.test(e.textContent||'')); if(el) el.click(); await new Promise(r=>setTimeout(r,1500));}
  window.scrollTo(0,0);
  return JSON.stringify({id, hash:location.hash, w:innerWidth, h:innerHeight, scrollH:document.documentElement.scrollHeight, blocked:/been blocked/i.test(document.body.innerText||'')});
})()`;
process.stdout.write(expr);
