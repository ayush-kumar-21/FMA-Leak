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
  const tabs = JSON.parse(await ev(`(async()=>{const o={};for(const t of ['sel','trace','cmp','res','out','ai']){termTab(t);await new Promise(r=>setTimeout(r,100));o[t]=document.getElementById('t-'+t).classList.contains('on')}
    setTheme('dark',true);setTheme('light',true);panel('pipe',false);panel('side',false);return JSON.stringify({o,errs:__errs.slice()})})()`));
  const tabsOk = Object.values(tabs.o).every(Boolean) && tabs.errs.length === 0;
  console.log((tabsOk ? 'ok   ' : 'FAIL ') + 'tabs, theme, panels' + (tabs.errs.length ? '  JS errors: ' + tabs.errs.join('; ') : ''));
  // the rules editor: write rules, run them, check the path, the error line, the dry run and Stop
  const edr = JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms)),idle=async()=>{for(let i=0;i<120&&ED.busy;i++)await w(250)};
    const set=(t,g,inc)=>{const a=document.getElementById('ed-ta');a.value=t;a.dispatchEvent(new Event('input'));document.getElementById('ed-goals').value=g;document.getElementById('ed-inc').checked=!!inc};
    const o={};document.getElementById('edbtn').click();await w(500);o.opened=edOpen();
    set('a:\\n\\t@echo A\\nb: a\\n\\t@echo B\\nc: b\\n\\t@echo C\\n','c',false);
    document.getElementById('ed-run').click();await idle();o.order=ED.order.join('>');o.states=Object.values(ED.state).join(',');o.pill=document.getElementById('ed-pill').textContent;
    document.getElementById('ed-dry').click();await idle();o.dry=document.getElementById('ed-pill').textContent;
    set('first:\\n    echo spaces\\n','first',false);document.getElementById('ed-run').click();await idle();
    o.diagLine=ED.diags.length&&ED.diags[0].line;o.errPill=document.getElementById('ed-pill').textContent;
    set('slow:\\n\\t@sleep 61\\n','slow',false);document.getElementById('ed-run').click();await w(1200);o.busy=ED.busy;
    document.getElementById('ed-stop').click();await idle();o.stopped=document.getElementById('ed-pill').textContent;
    document.getElementById('ed-close').click();o.closed=!edOpen();o.errs=__errs.slice();return JSON.stringify(o)})()`));
  const edOk = edr.opened && edr.order === 'a>b>c' && /^done(,done)*$/.test(edr.states) && edr.pill === 'Passed' && edr.dry === 'Preview ready'
    && edr.diagLine === 2 && /Failed/.test(edr.errPill) && edr.busy === true && edr.stopped === 'Stopped' && edr.closed && edr.errs.length === 0;
  console.log((edOk ? 'ok   ' : 'FAIL ') + 'rules editor' + (edOk ? '' : '  ' + JSON.stringify(edr)));
  done(bad || !tabsOk || !edOk ? 1 : 0);
} catch (e) { console.error('FAIL', e.message); done(1); }
