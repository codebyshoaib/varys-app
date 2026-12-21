import { realpathSync as _rp } from 'node:fs'; import { userInfo as _ui } from 'node:os';  // #430 home guard: tests write fake logins under HOME, so never a real one
{ let h = process.env.HOME || '', sb = ''; try { h = _rp(h); } catch {} try { if (process.env.SANDBOX) sb = _rp(process.env.SANDBOX); } catch {}
  if (!sb || !(h + '/').startsWith(sb + '/') || h === _rp(_ui().homedir)) {
    console.error(`REFUSING to run ${process.argv[1]}: it writes fake logins under HOME (${h}). Run it in a sandbox: tests/sandbox.sh node ${process.argv[1]} (or tests/run-ui.sh <name>)`); process.exit(2); } }
// ui_weight.mjs — how heavy is a dashboard page when nobody touches it?
// Loads the page in headless Chromium, lets it settle, then watches a quiet window and reports:
// main-thread task time, script time, requestAnimationFrame callbacks, WebGL contexts, requests
// to other hosts, console errors. Exits 1 if the page is over budget.
//
//   node tests/ui_weight.mjs [url] [--settle 6] [--window 20] [--budget 15] [--phone] [--reduced-motion] [--software] [--machine-ok]
//   --machine-ok: the page reads the machine as "ok" (the 3D view eases Smooth to Light while this PC is busy,
//   so weighing Smooth on a busy PC would weigh Light)
//   PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core   (where to find playwright-core)
//
// Budget (a quiet page should do almost nothing): no WebGL, at most 2 rAF callbacks a second, nothing on the monitors'
// console animating (#139: a red lamp's flare is finite; at rest it only glows, painted once),
// at most 15% of one core (--budget: a page that moves on purpose states its own price) across ALL the browser's processes (renderer + GPU + browser: a WebGL
// scene spends its time in the GPU process, which main-thread metrics never see), no console errors.
// It draws with the machine's GPU, as the operator's browser does (the renderer is in the output);
// --software draws everything on the CPU (SwiftShader), a stricter view where any redraw of the 3D
// table shows up as CPU time (the "needs you" turn costs ~9.5% of a core on this laptop's GPU and ~50%
// drawn in software; GF-23).
import { createRequire } from 'node:module';
import { mkdtempSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
const require = createRequire(import.meta.url);
const pwPath = process.env.PLAYWRIGHT_CORE || 'playwright-core';
const { chromium } = require(pwPath);

const args = process.argv.slice(2);
const flag = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? Number(args[i + 1]) : d; };
const url = args.find(a => a.startsWith('http')) || 'http://localhost:8775/3d';
const SETTLE = flag('settle', 6), WINDOW = flag('window', 20), PHONE = args.includes('--phone'), CALM = args.includes('--reduced-motion');
const SOFT = args.includes('--software'), BUDGET = flag('budget', 15), MACHINE_OK = args.includes('--machine-ok');

// CPU seconds used by the browser launched with our profile dir and every process under it
// (renderer, GPU, utility: only the top one carries the dir on its command line). Linux /proc.
const profile = mkdtempSync(join(tmpdir(), 'ui-weight-'));
function cpuSeconds() {
  const procs = new Map();
  for (const pid of readdirSync('/proc').filter(d => /^\d+$/.test(d))) {
    try {
      const f = readFileSync(`/proc/${pid}/stat`, 'utf8').split(') ')[1].split(' ');
      procs.set(pid, { ppid: f[1], ticks: Number(f[11]) + Number(f[12]),
        mine: readFileSync(`/proc/${pid}/cmdline`, 'utf8').includes(profile) });
    } catch (e) { /* process went away */ }
  }
  const inTree = (pid, depth = 0) => { const p = procs.get(pid); return !!p && (p.mine || (depth < 8 && inTree(p.ppid, depth + 1))); };
  let ticks = 0;
  for (const [pid, p] of procs) if (inTree(pid)) ticks += p.ticks;
  return ticks / 100;
}
const ctx = await chromium.launchPersistentContext(profile, {
  args: SOFT ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist']
    : ['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=gl-egl'],
  reducedMotion: CALM ? 'reduce' : 'no-preference',
  ...(PHONE ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true } : { viewport: { width: 1280, height: 800 } }) });
const page = ctx.pages()[0] || await ctx.newPage();
page.setDefaultTimeout(120000);
const renderer = await page.evaluate(() => {  // before the page's own script is watched: which renderer draws
  const c = document.createElement('canvas').getContext('webgl'), e = c && c.getExtension('WEBGL_debug_renderer_info');
  return e ? c.getParameter(e.UNMASKED_RENDERER_WEBGL) : 'unknown';
});
const errors = [], foreign = new Set();
page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', e => errors.push(String(e)));
page.on('request', r => { const u = new URL(r.url()); if (!['localhost', '127.0.0.1'].includes(u.hostname) && u.protocol.startsWith('http')) foreign.add(u.hostname); });
await page.addInitScript(() => {
  window.__w = { raf: 0, webgl: 0, probes: 0 };
  const raf = window.requestAnimationFrame.bind(window);
  window.requestAnimationFrame = (cb) => raf((t) => { window.__w.raf++; cb(t); });
  const gc = HTMLCanvasElement.prototype.getContext;
  // the scene's Auto asks once whether a GPU draws (#136): a canvas marked data-gf-probe, let go at once, is a question, not a drawing
  HTMLCanvasElement.prototype.getContext = function (kind, ...rest) { if (/webgl/i.test(kind)) window.__w[this.dataset && this.dataset.gfProbe ? 'probes' : 'webgl']++; return gc.call(this, kind, ...rest); };
});
if (MACHINE_OK) await page.addInitScript(() => { const f = window.fetch; window.fetch = async (...a) => { const r = await f(...a);
  if (String(a[0]).startsWith('/api/state')) { const j = await r.clone().json(); if (j.machine) j.machine.level = 'ok';
    return new Response(JSON.stringify(j), { status: r.status, headers: r.headers }); } return r; }; });
const cdp = await ctx.newCDPSession(page);
await cdp.send('Performance.enable');
await page.goto(url, { waitUntil: 'load' });
await page.waitForTimeout(SETTLE * 1000);
const m = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.map(x => [x.name, x.value]));
const a = await m(), rafA = await page.evaluate(() => window.__w.raf), cpuA = cpuSeconds();
await page.waitForTimeout(WINDOW * 1000);
const cpuB = cpuSeconds(), b = await m(), w = await page.evaluate(() => window.__w);
// what still moves at the end of the quiet window, by name (the attention motion of the tasks that need you is meant to)
const moving = await page.evaluate(() => {
  const out = {}, con = [];
  for (const a of document.getAnimations()) {
    if (a.playState !== 'running') continue;
    const name = a.animationName || a.id || 'unnamed', el = a.effect && a.effect.target;
    out[name] = (out[name] || 0) + 1;
    if (el && el.closest && el.closest('.mcon')) con.push(name);
  }
  return { out, con, lamps: document.querySelectorAll('.mcon .ml[data-mon]').length };
});
await ctx.close();
rmSync(profile, { recursive: true, force: true });

const task = b.TaskDuration - a.TaskDuration, script = b.ScriptDuration - a.ScriptDuration;
const out = {
  url, viewport: (PHONE ? 'phone 390x844' : 'desktop 1280x800') + (CALM ? ', reduced motion' : ''), quiet_window_s: WINDOW, renderer,
  browser_cpu_pct_of_core: +(100 * (cpuB - cpuA) / WINDOW).toFixed(1),
  main_thread_pct_of_core: +(100 * task / WINDOW).toFixed(1),
  script_ms_per_s: +(1000 * script / WINDOW).toFixed(1),
  raf_per_s: +((w.raf - rafA) / WINDOW).toFixed(1),
  webgl_contexts: w.webgl, webgl_probes: w.probes,
  other_hosts: [...foreign],
  console_errors: errors.slice(0, 5),
  animations_at_rest: moving.out, monitor_lamps: moving.lamps, console_animating: moving.con,
  dom_nodes: b.Nodes, js_heap_mb: +(b.JSHeapUsedSize / 1048576).toFixed(1),
};
const over = [];
if (out.webgl_contexts) over.push('uses WebGL');
if (out.raf_per_s > 2) over.push(`animation loop running (${out.raf_per_s} frames/s at rest)`);
out.cpu_budget_pct = BUDGET;
if (out.browser_cpu_pct_of_core > BUDGET) over.push(`busy at rest (${out.browser_cpu_pct_of_core}% of a core, budget ${BUDGET}%)`);
if (errors.length) over.push('console errors');
if (moving.con.length) over.push(`the monitors' console animates at rest (${moving.con.join(', ')})`);
out.verdict = over.length ? 'OVER BUDGET: ' + over.join('; ') : 'within budget';
console.log(JSON.stringify(out, null, 1));
process.exit(over.length ? 1 : 0);
