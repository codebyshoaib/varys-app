// make_icons.mjs: render the dashboard's .ico and phone home-screen icon from godfather-icon.svg, and the desktop
// app's launcher icons (#51): icons/godfather-<size>.png, 16 … 1024, the block on a rounded light plate so it reads
// on light and dark panels alike (setup.sh copies them into hicolor on Linux and builds the .icns on macOS).
// Needs playwright-core (PLAYWRIGHT_CORE) and ImageMagick (`magick`). Run after changing the SVG:
//   node make_icons.mjs              everything
//   node make_icons.mjs --launcher   only icons/ (no ImageMagick needed)
import { createRequire } from 'node:module';
import { readFileSync, mkdtempSync, rmSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
import { mkdirSync } from 'node:fs';
const S = dirname(fileURLToPath(import.meta.url));
const LAUNCHER_ONLY = process.argv.includes('--launcher');
const uri = 'data:image/svg+xml;base64,' + readFileSync(join(S, 'godfather-icon.svg')).toString('base64');
const T = mkdtempSync(join(tmpdir(), 'gf-icons-'));
const b = await chromium.launch();
const p = await b.newPage();
await p.emulateMedia({ colorScheme: 'light' });  // the .ico and the phone icon use the dark block
const shot = async (size, body, out) => {
  await p.setViewportSize({ width: size, height: size });
  await p.setContent(`<body style="margin:0;width:${size}px;height:${size}px">${body}</body>`);
  await p.waitForTimeout(100);
  await p.screenshot({ path: out, omitBackground: true });
};
// the launcher icons: a rounded plate (the 3D view's floor colour) with a thin edge, the block on it. Small sizes
// give the block more of the plate, so it still reads at 16 px.
mkdirSync(join(S, 'icons'), { recursive: true });
for (const s of [16, 22, 24, 32, 48, 64, 128, 256, 512, 1024]) {
  const pad = s <= 24 ? 0 : Math.round(s * 0.06), plate = s - 2 * pad, block = Math.round(plate * (s <= 32 ? 0.86 : 0.72));
  const edge = Math.max(1, Math.round(s / 128));
  await shot(s, `<div style="width:${s}px;height:${s}px;display:grid;place-items:center"><div style="box-sizing:border-box;width:${plate}px;height:${plate}px;`
    + `border-radius:${Math.round(plate * 0.23)}px;background:#e8e6e0;border:${edge}px solid #c9c6bd;display:grid;place-items:center">`
    + `<img src="${uri}" width="${block}" height="${block}"></div></div>`, join(S, 'icons', `godfather-${s}.png`));
}
if (LAUNCHER_ONLY) { await b.close(); rmSync(T, { recursive: true, force: true }); console.log('wrote icons/godfather-16 … -1024.png'); process.exit(0); }
const ico = [];
for (const s of [16, 32, 48]) { const f = join(T, `${s}.png`); await shot(s, `<img src="${uri}" width="${s}" height="${s}" style="display:block">`, f); ico.push(f); }
// the phone draws its own rounded corners; give it the 3D view's floor colour, with room around the block
await shot(180, `<div style="width:180px;height:180px;background:#e8e6e0;display:grid;place-items:center"><img src="${uri}" width="124" height="124"></div>`,
  join(S, 'godfather-icon-180.png'));
// the installable app (manifest.webmanifest): 192 and 512, and a maskable 512 whose block sits inside the
// safe circle (the middle 80%) so a launcher may crop it to any shape
for (const s of [192, 512]) {
  const inner = Math.round(s * 0.69);
  await shot(s, `<div style="width:${s}px;height:${s}px;background:#e8e6e0;display:grid;place-items:center"><img src="${uri}" width="${inner}" height="${inner}"></div>`,
    join(S, `godfather-icon-${s}.png`));
}
await shot(512, `<div style="width:512px;height:512px;background:#e8e6e0;display:grid;place-items:center"><img src="${uri}" width="300" height="300"></div>`,
  join(S, 'godfather-icon-maskable-512.png'));
await b.close();
execFileSync('magick', [...ico, join(S, 'godfather-icon.ico')]);
rmSync(T, { recursive: true, force: true });
console.log('wrote godfather-icon.ico (16, 32, 48), godfather-icon-180.png, -192, -512 and -maskable-512');
