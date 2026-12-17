// Opens a page in a real, hidden browser at phone size, runs steps on it, and reports what went wrong.
// Owns: starting Edge, Chrome or Chromium with an empty throwaway profile, clicking what a person could click, and
// failing on script errors, failed steps or a page wider than the screen. Needs Node 22+ and nothing else.
// Not owned: judging whether the page looks good, or standing in for a real phone.
//   node browse.mjs <page.html or http address> [steps.js] [--size 390x844] [--shot picture.png]
// steps.js is plain JavaScript run inside the page. Helpers: await click("Add"), await fill("#name", "Emma"), see("4 left"),
// gone("5 left"). A line holding only "// reopen" reloads the page there, to check that data was kept.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const args = process.argv.slice(2), option = (name, other) => { const i = args.indexOf(name); return i < 0 ? other : args.splice(i, 2)[1]; };
const size = option('--size', '390x844'), shot = option('--shot'), [page, stepsFile] = args;
const stop = (text) => { console.error(text); process.exit(2); };
if (!page || !/^\d+x\d+$/.test(size)) stop('Usage: node browse.mjs <page> [steps.js] [--size 390x844] [--shot picture.png]');
if (typeof WebSocket === 'undefined') stop('Not checked: this needs Node 22 or newer.');
const isWeb = /^https?:/.test(page);
for (const f of [isWeb ? null : page, stepsFile]) if (f && !fs.existsSync(f)) stop(`No such file: ${f}`);

const roots = [process.env['ProgramFiles(x86)'], process.env.ProgramFiles, process.env.LOCALAPPDATA].filter(Boolean);
const browser = [process.env.BROWSE_WITH, ...roots.flatMap((r) => [`${r}/Microsoft/Edge/Application/msedge.exe`, `${r}/Google/Chrome/Application/chrome.exe`]),
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
  '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser', '/usr/bin/microsoft-edge'].find((f) => f && fs.existsSync(f));
if (!browser) stop('Not checked: no Edge, Chrome or Chromium found. Set BROWSE_WITH to its path.');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'browse-'));
const child = spawn(browser, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`, '--no-first-run', 'about:blank'], { stdio: 'ignore' });
let finishing = false;
async function finish(code) {
  if (finishing) return;
  finishing = true;
  try { child.kill(); } catch {}
  for (let i = 0; i < 10; i++) { await sleep(200); try { fs.rmSync(profile, { recursive: true, force: true }); break; } catch { /* the browser still holds it */ } }
  process.exit(code);
}
child.on('error', (err) => { console.error(`Not checked: could not start browser (${err.message}).`); finish(2); });
setTimeout(() => { console.error('Stopped: it took longer than 90 seconds.'); finish(1); }, 90000);

let port;
for (let i = 0; i < 80 && !port; i++) { await sleep(250); try { port = fs.readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n'); } catch { /* not started yet */ } }
if (!port?.[1]) { console.error('Not checked: the browser did not start.'); await finish(2); }
const ws = new WebSocket(`ws://127.0.0.1:${port[0]}${port[1]}`), waiting = {}, problems = [];
if (!await new Promise((done) => { ws.onopen = () => done(true); ws.onerror = () => done(false); })) {
  console.error('Not checked: the browser started, but this session may not connect to it. A sandbox often blocks that; run it outside the sandbox.');
  await finish(2);
}
let n = 0, session, loaded = () => {};
const send = (method, params = {}, sessionId = session) => new Promise((ok) => { waiting[++n] = ok; ws.send(JSON.stringify({ id: n, method, params, sessionId })); });
ws.onmessage = (m) => {
  const d = JSON.parse(m.data);
  if (d.id) return waiting[d.id]?.(d.result ?? { error: d.error });
  if (d.method === 'Page.loadEventFired') loaded();
  if (d.method === 'Runtime.exceptionThrown') { const x = d.params.exceptionDetails; const at = x.stackTrace?.callFrames?.[0] || x;
    problems.push(`Script error: ${(x.exception?.description || x.text).split('\n')[0]} at ${(at.url || x.url || 'the page').split('/').pop()}, line ${at.lineNumber + 1}, column ${at.columnNumber + 1}`); }
  if (d.method === 'Page.javascriptDialogOpening') { console.log(`Message shown (accepted): ${d.params.message}`); send('Page.handleJavaScriptDialog', { accept: true, promptText: d.params.defaultPrompt || '' }); }
};
const HELPERS = `
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const shown = (e) => e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
  const words = (e) => (e.innerText || e.value || e.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
  const text = () => document.body.innerText.replace(/\\s+/g, ' ');
  const has = (t) => text().toLowerCase().includes(t.toLowerCase());  // styles can change capitals, so they don't count
  const see = (t) => { if (!has(t)) throw Error('Expected to see "' + t + '". The page shows: ' + text().slice(0, 600)); };
  const gone = (t) => { if (has(t)) throw Error('Did not expect to see "' + t + '".'); };
  const click = async (what) => {
    let all = []; try { all = [...document.querySelectorAll(what)].filter(shown); } catch { /* words, not a selector */ }
    if (!all.length) {
      const can = [...document.querySelectorAll('button, a, summary, label, input[type=submit], input[type=button], [role=button], [onclick], [data-id], [data-open]')].filter(shown);
      all = can.filter((e) => words(e) === what); if (!all.length) all = can.filter((e) => words(e).includes(what));
      if (!all.length) throw Error('Nothing to click called "' + what + '". There is: ' + can.map(words).join(' | ').slice(0, 500));
    }
    const e = all[0]; if (e.disabled) throw Error('"' + what + '" is switched off.');
    e.scrollIntoView({ block: 'center', behavior: 'instant' }); await wait(30);
    const r = e.getBoundingClientRect(), top = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (top && top !== e && !e.contains(top) && !top.contains(e)) throw Error('"' + what + '" is covered by something else, so a person could not tap it.');
    e.click(); await wait(80);
  };
  const fill = async (where, value) => {
    const e = [...document.querySelectorAll(where)].find(shown); if (!e) throw Error('No visible field ' + where);
    if (e.disabled) throw Error(where + ' is switched off.');
    if (e.type === 'checkbox' || e.type === 'radio') {
      if (e.checked !== !!value) e.click();
      if (e.checked !== !!value) throw Error(where + ' did not change.');
    } else {
      e.value = value; if (e.value !== String(value)) throw Error(where + ' does not accept "' + value + '".');
      e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }
    await wait(30);
  };`;
async function run(code) {
  const r = await send('Runtime.evaluate', { expression: `(async () => {${HELPERS}\n${code}\n})()`, awaitPromise: true, returnByValue: true, userGesture: true });
  if (r.exceptionDetails) throw Error((r.exceptionDetails.exception?.description || r.exceptionDetails.text).replace(/\n\s+at [\s\S]*/, ''));
  return r.result?.value;
}
async function open(method, params) { const done = new Promise((r) => { loaded = r; }); const r = await send(method, params); if (r.errorText) throw Error(r.errorText); await Promise.race([done, sleep(15000)]); await sleep(300); }

let parts = 0;
try {
  const { targetId } = await send('Target.createTarget', { url: 'about:blank' }, undefined);
  session = (await send('Target.attachToTarget', { targetId, flatten: true }, undefined)).sessionId;
  await send('Page.enable'); await send('Runtime.enable');
  const [width, height] = size.split('x').map(Number);
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 800 });
  await open('Page.navigate', { url: isWeb ? page : pathToFileURL(path.resolve(page)).href });
  const checkWide = async () => {
    const wide = await run('return document.documentElement.scrollWidth;');
    if (wide > width + 1) problems.push(`The page is ${wide} wide on a ${width} wide screen, so it scrolls sideways.`);
  };
  await checkWide();
  const steps = stepsFile ? fs.readFileSync(stepsFile, 'utf8').split(/^[ \t]*\/\/ reopen[ \t]*\r?$/m) : [];
  for (const [i, code] of steps.entries()) { if (i) { await open('Page.reload'); await checkWide(); } await run(code); parts++; await checkWide(); }
} catch (err) { problems.push(`${stepsFile ? `Part ${parts + 1} of the steps: ` : ''}${err.message}`); }
if (shot && session) { const r = await send('Page.captureScreenshot', { format: 'png' }); if (r.data) fs.writeFileSync(shot, Buffer.from(r.data, 'base64')); }
const listed = [...new Set(problems)].map((p) => { const times = problems.filter((x) => x === p).length; return times > 1 ? `${p} (${times} times)` : p; });
console.log(problems.length ? listed.join('\n') : stepsFile ? 'Opened without errors, and every step worked.' : 'Opened without errors. Nothing was clicked: give it steps to check what the page does.');
await finish(problems.length ? 1 : 0);
