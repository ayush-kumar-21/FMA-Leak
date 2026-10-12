// Runs the real page in a headless Chrome and clicks through it: every Run button on two compilers, every
// terminal tab, the theme and panel toggles. Fails on any JavaScript error or on a run that does not produce
// one trace section and one result per compiler. Needs Chrome/Chromium and Node >= 22 (built-in WebSocket).
//   node tools/ui-smoke.mjs [target ...]        or:  make ui-smoke
import { spawn, execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';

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
  // editor mode: a real project in a temp folder, the whole file workflow, then leave and re-enter
  const proj = join(mkdtempSync(join(tmpdir(), 'ui-smoke-proj-')), 'demo');
  const edr = JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms)),idle=async()=>{for(let i=0;i<120&&ED.busy;i++)await w(250)};
    const type=(v,k)=>{const i=document.getElementById('ide-inp');i.value=v;i.dispatchEvent(new KeyboardEvent('keydown',{key:k||'Enter',bubbles:true}))};
    const o={};const vis=id=>getComputedStyle(document.getElementById(id)).display;
    o.before=vis('ide');document.getElementById('edbtn').click();await w(1500);
    o.entered={ide:vis('ide'),graphHidden:getComputedStyle(document.querySelector('#stage>svg')).display==='none',iconKept:vis('edbtn')!=='none'&&document.getElementById('edbtn').classList.contains('on'),tree:document.querySelectorAll('#ide-tree .tr').length>3};
    // a new project from the template, through the real dialog
    newProject();await w(500);document.getElementById('np-name').value='demo';document.getElementById('np-loc').value=${JSON.stringify(dirname(proj))};
    document.querySelector('input[name=np-t][value=c]').click();document.querySelector('.mod [data-b=ok]').click();await w(1500);
    o.project=IDE.ws.name;
    // folders and subfolders
    IDE.selected='';startCreate('dir');await w(200);type('src');await w(500);
    IDE.selected='src';startCreate('dir');await w(200);type('util');await w(500);
    IDE.selected='src/util';startCreate('file');await w(200);type('h.c');await w(800);
    o.nested=IDE.tabs.some(t=>t.path==='src/util/h.c');
    // edit and save (the timestamp round trip that once failed)
    const ta=document.getElementById('ed-ta');ta.value='int h(void){return 1;}';ta.dispatchEvent(new Event('input'));await w(150);o.dirty=!!document.querySelector('.ft.on .dot');
    document.getElementById('ide-save').click();await w(700);o.clean=!document.querySelector('.ft.on .dot');
    // run the project's Makefile
    openFile('Makefile');await w(500);document.getElementById('ed-goals').value='run';document.getElementById('ed-run').click();await idle();
    o.run={pill:document.getElementById('ed-pill').textContent,order:ED.order.join('>'),out:document.getElementById('ed-out').textContent.trim().split(String.fromCharCode(10)).pop()};
    // errors, dry run, stop
    document.getElementById('ed-dry').click();await idle();o.dry=document.getElementById('ed-pill').textContent;
    document.getElementById('edbtn').click();await w(400);o.left={ide:vis('ide'),graph:getComputedStyle(document.querySelector('#stage>svg')).display!=='none',iconOff:!document.getElementById('edbtn').classList.contains('on')};
    document.getElementById('edbtn').click();await w(500);o.kept=IDE.ws.name==='demo'&&IDE.tabs.length>=2;
    o.errs=__errs.slice();return JSON.stringify(o)})()`));
  const e = edr.entered || {};
  const edOk = edr.before === 'none' && e.ide === 'grid' && e.graphHidden && e.iconKept && e.tree && edr.project === 'demo' && edr.nested
    && edr.dirty && edr.clean && readFileSync(join(proj, 'src', 'util', 'h.c'), 'utf8') === 'int h(void){return 1;}'
    && edr.run.pill === 'Passed' && edr.run.order === 'hello>run' && edr.run.out === 'hello, world' && edr.dry === 'Preview ready'
    && edr.left.ide === 'none' && edr.left.graph && edr.left.iconOff && edr.kept && edr.errs.length === 0;
  console.log((edOk ? 'ok   ' : 'FAIL ') + 'editor mode, files, save, run' + (edOk ? '' : '  ' + JSON.stringify(edr)));
  // the project made in the editor is the one the graph shows, and its targets run with the same live trace
  const gr = JSON.parse(await ev(`(async()=>{const w=ms=>new Promise(r=>setTimeout(r,ms));const o={};
    await syncGraphSource('workspace');await w(1200);
    o.src=GSRC;o.switch=getComputedStyle(document.getElementById('gsrcsec')).display;o.pipeHidden=getComputedStyle(document.getElementById('pipe')).display==='none';
    o.buttons=[...document.querySelectorAll('#btns button')].map(b=>b.dataset.t).join(',');o.nodes=G.nodes.length;
    ccSel.clear();ccSel.add(CC.find(c=>c.usable).id);renderCompilers();
    const press=async t=>{[...document.querySelectorAll('#btns button')].find(b=>b.dataset.t===t).click();for(let i=0;i<80&&batching;i++)await w(250);await w(1000)};
    await press('clean');                       // so the next run builds from scratch and the trace is deterministic
    await press('run');
    o.trace=[...document.querySelectorAll('#trace li:not(.hd):not(.result) b')].map(b=>b.textContent).join('>');
    o.out=document.getElementById('log').textContent.trim().split(String.fromCharCode(10)).filter(x=>x.includes('hello')).pop();
    o.status=document.getElementById('status').textContent;
    openTerm('res');await w(500);const resText=document.getElementById('res').textContent;
    o.results={cards:[...document.querySelectorAll('#res .rcard>h3')].map(h=>h.textContent).join('|'),rules:[...document.querySelectorAll('#res .t2 tr')].map(r=>r.cells[1]&&r.cells[0].tagName==='TD'?r.cells[1].textContent:'').filter(Boolean).join(','),hasText:resText.includes('Rules that ran'),leak:/ZivSnap|pre-snap|fused/i.test(resText),output:(document.querySelector('#res pre.mini')||{}).textContent};
    document.getElementById('gs-p').click();for(let i=0;i<60&&GSRC!=='project';i++)await w(250);await w(800);o.back={src:GSRC,buttons:document.querySelectorAll('#btns button').length,pipe:!document.body.classList.contains('ws-graph')};
    o.errs=__errs.slice();return JSON.stringify(o)})()`));
  const grOk = gr.src === 'workspace' && gr.switch === 'block' && gr.pipeHidden && gr.buttons === 'build,hello,run,clean' && gr.nodes >= 6
    && gr.trace === 'Rule>Compile>Rule>Run binary' && gr.out === 'hello, world' && /passed/.test(gr.status)
    && gr.results.cards.startsWith('Run summary · make run|Rules that ran|Output') && gr.results.rules === 'hello,run' && gr.results.hasText && !gr.results.leak && /hello, world$/.test(gr.results.output || '')
    && gr.back.src === 'project' && gr.back.buttons === 9 && gr.back.pipe && gr.errs.length === 0;
  console.log((grOk ? 'ok   ' : 'FAIL ') + 'graph shows the open project and runs it' + (grOk ? '' : '  ' + JSON.stringify(gr)));
  done(bad || !tabsOk || !edOk || !grOk ? 1 : 0);
} catch (e) { console.error('FAIL', e.message); done(1); }
