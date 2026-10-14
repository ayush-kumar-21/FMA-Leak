// Runs the real page in a headless Chrome and clicks through it: every Run button on two compilers, every
// terminal tab, the theme and panel toggles. Fails on any JavaScript error or on a run that does not produce
// one trace section and one result per compiler. Needs Chrome/Chromium and Node >= 22 (built-in WebSocket).
//   node tools/ui-smoke.mjs [target ...]        or:  make ui-smoke
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const chrome = [process.env.CHROME,
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe', 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe']
  .find(p => p && existsSync(p));
if (!chrome) { console.error('SKIP: no Chrome/Chromium found (set CHROME=...)'); process.exit(0); }
const PORT = 9400 + Math.floor(Math.random() * 400), APP = process.env.APP_URL || 'http://localhost:8777/';
const proc = spawn(chrome, ['--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), 'ui-smoke-'))}`,
  '--no-first-run', '--window-size=1500,1000', 'about:blank'], { stdio: 'ignore' });
const done = (code) => { proc.kill(); process.exit(code); };
try {
  let page;
  for (let i = 0; i < 40 && !page; i++) { await new Promise(r => setTimeout(r, 250)); try { page = (await (await fetch(`http://127.0.0.1:${PORT}/json`)).json()).find(t => t.type === 'page'); } catch {} }
  const ws = new WebSocket(page.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
  let id = 0; const pend = new Map();
  ws.onmessage = e => { const m = JSON.parse(e.data); if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); } };
  const send = (method, params = {}) => new Promise(r => { const i = ++id; pend.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const ev = async x => { const r = await send('Runtime.evaluate', { expression: x, awaitPromise: true, returnByValue: true }); if (r.result.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 400)); return r.result.result.value; };
  await send('Page.enable'); await send('Runtime.enable'); await send('Page.navigate', { url: APP });
  for (let i = 0; i < 60; i++) { await new Promise(r => setTimeout(r, 500)); if (await ev("typeof CC!=='undefined'&&CC.length>0").catch(() => false) === true) break; }
  await ev("localStorage.clear(); window.__errs=[]; addEventListener('error',e=>__errs.push(e.message)); addEventListener('unhandledrejection',e=>__errs.push(String(e.reason))); 1");
  const targets = process.argv.length > 2 ? process.argv.slice(2) : ['test', 'probe', 'signed', 'oracle', 'check', 'matrix', 'certified'];
  let bad = 0;
  for (const t of targets) {
    const r = JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));
      ccSel.clear();const u=CC.filter(c=>c.usable);u.slice(0,2).forEach(c=>ccSel.add(c.id));renderCompilers();
      await run('${t}');await w(2000);
      return JSON.stringify({n:ccSel.size,hd:document.querySelectorAll('#trace li.hd').length,res:document.querySelectorAll('#trace li.result').length,
        status:document.getElementById('status').textContent,errs:__errs.slice()})})()`));
    const ok = r.hd === r.n && r.res === r.n && r.errs.length === 0 && /passed/.test(r.status) && !/failed/.test(r.status);
    console.log((ok ? 'ok   ' : 'FAIL ') + t.padEnd(10) + r.status + (r.errs.length ? '  JS errors: ' + r.errs.join('; ') : '') + (r.hd !== r.n ? `  trace sections ${r.hd}/${r.n}` : ''));
    bad += !ok;
  }
  // custom run: B=800, lambda=1 is the support-mismatch case. Reference must report infinity, ClampSnap a finite number,
  // and a non-neighbouring pair must be refused -- through the real form, not a hand-built request.
  const cust = async (vals) => JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));
    ccSel.clear();const u=CC.find(c=>c.usable);ccSel.add(u.id);renderCompilers();
    const v=${JSON.stringify(vals)};for(const k in v)document.getElementById(k).value=v[k];
    document.getElementById('c-run').click();await w(400);for(let i=0;i<240&&document.getElementById('c-run').disabled;i++)await w(500);
    return JSON.stringify({msg:document.getElementById('c-msg').textContent,card:document.querySelector('#cmp li')?.textContent||'',errs:__errs.slice()})})()`));
  const base = { 'c-eps': '1', 'c-sens': '1', 'c-lo': '-800', 'c-hi': '800', 'c-fd': '0', 'c-fdp': '1' };
  for (const [name, vals, want] of [
    ['custom reference B=800', { ...base, 'c-mech': 'reference' }, /infinite/],
    ['custom clamp B=800', { ...base, 'c-mech': 'clamp' }, /ε = 1\.0/],
    ['custom refuses non-neighbours', { ...base, 'c-mech': 'zivsnap', 'c-fdp': '5' }, /neighbouring/]]) {
    const r = await cust(vals); const ok = want.test(r.msg) && r.errs.length === 0;
    console.log((ok ? 'ok   ' : 'FAIL ') + name.padEnd(30) + r.msg + (r.errs.length ? '  JS errors: ' + r.errs.join('; ') : '')); bad += !ok;
  }
  // 2D / 3D switch: the same graph either way, flat in 2D, deep in 3D
  const dim = JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));
    const a=V.stats();document.querySelector('#dimsw [data-d="2"]').click();await w(3500);const b=V.stats();
    const on2=document.querySelector('#dimsw .on').dataset.d;
    document.querySelector('#dimsw [data-d="3"]').click();await w(3500);const c=V.stats();
    return JSON.stringify({a,b,c,on2,errs:__errs.slice()})})()`));
  const dimOk = dim.a.dims === 3 && dim.b.dims === 2 && dim.c.dims === 3 && dim.on2 === '2'
    && dim.b.zSpread < 1e-6 && dim.c.zSpread > 5
    && dim.a.nodes === dim.b.nodes && dim.b.nodes === dim.c.nodes && dim.a.links === dim.c.links && dim.errs.length === 0;
  console.log((dimOk ? 'ok   ' : 'FAIL ') + '2D/3D switch'.padEnd(30) + `${dim.a.nodes} nodes, ${dim.a.links} edges kept; z spread 3D ${dim.a.zSpread.toFixed(0)} -> 2D ${dim.b.zSpread} -> 3D ${dim.c.zSpread.toFixed(0)}` + (dim.errs.length ? '  JS errors: ' + dim.errs.join('; ') : ''));
  bad += !dimOk;
  const tabs = JSON.parse(await ev(`(async()=>{const o={};for(const t of ['sel','trace','cmp','res','out','ai']){termTab(t);await new Promise(r=>setTimeout(r,100));o[t]=document.getElementById('t-'+t).classList.contains('on')}
    setTheme('dark',true);setTheme('light',true);panel('pipe',false);panel('side',false);return JSON.stringify({o,errs:__errs.slice()})})()`));
  const tabsOk = Object.values(tabs.o).every(Boolean) && tabs.errs.length === 0;
  console.log((tabsOk ? 'ok   ' : 'FAIL ') + 'tabs, theme, panels' + (tabs.errs.length ? '  JS errors: ' + tabs.errs.join('; ') : ''));
  done(bad || !tabsOk ? 1 : 0);
} catch (e) { console.error('FAIL', e.message); done(1); }
