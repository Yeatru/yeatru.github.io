import { cpSync, existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = path.join(repoRoot, 'site');
const output = path.join(repoRoot, 'dist');

if (!existsSync(source) || !statSync(source).isDirectory()) {
  throw new Error('Missing site/ source directory.');
}
if (!output.startsWith(repoRoot + path.sep) || output === source) {
  throw new Error('Unsafe build output path.');
}

rmSync(output, { recursive: true, force: true });
mkdirSync(output, { recursive: true });
cpSync(source, output, { recursive: true, preserveTimestamps: true });

// ---------------------------------------------------------------------------
// Performance pass: inline critical (above-the-fold) CSS into every HTML page
// and load the full stylesheet asynchronously. This removes the 330 KB
// render-blocking stylesheet from the FCP critical path. Source site/ HTML is
// never modified — the transform is applied only to the built dist/.
//
// critical.css is a generated artifact (see /tmp/lh/extract-critical.js). It is
// regenerated manually whenever site/styles.css changes. If it is absent the
// build still succeeds (no injection) so deploys never break.
// ---------------------------------------------------------------------------
const criticalPath = path.join(repoRoot, 'critical.css');
let criticalCss = null;
if (existsSync(criticalPath)) {
  criticalCss = readFileSync(criticalPath, 'utf8').trim();
  // Safety: a stray </style> in the CSS would break the inline block.
  if (criticalCss.includes('</style>')) {
    console.warn('critical.css contains </style>; skipping CSS injection.');
    criticalCss = null;
  }
}

const LINK_RE = /<link\b[^>]*>/gi;
// Marker so re-runs are idempotent. Must match ONLY our styles.css async link
// (the site already async-loads Bootstrap with the same media=print pattern).
const ALREADY_INJECTED = /<link\b[^>]*styles\.css[^>]*media\s*=\s*["']print["']/i;

function* walkHtml(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* walkHtml(full);
    else if (entry.isFile() && entry.name.toLowerCase().endsWith('.html')) yield full;
  }
}

let injected = 0, skipped = 0, untouched = 0;
if (criticalCss) {
  const styleBlock = `<style>${criticalCss}</style>`;
  for (const file of walkHtml(output)) {
    let html = readFileSync(file, 'utf8');
    if (ALREADY_INJECTED.test(html)) { skipped++; continue; }
    const tags = html.match(LINK_RE);
    if (!tags) { untouched++; continue; }
    let changed = false;
    for (const tag of tags) {
      if (!/styles\.css/i.test(tag)) continue;
      if (!/\brel\s*=\s*["']stylesheet["']/i.test(tag)) continue;
      const hrefMatch = tag.match(/\bhref\s*=\s*(["'])([^"']*styles\.css[^"']*)\1/i);
      if (!hrefMatch) continue;
      const href = hrefMatch[2];
      const replacement =
        styleBlock +
        `<link rel="stylesheet" href="${href}" media="print" onload="this.media='all'">` +
        `<noscript><link rel="stylesheet" href="${href}"></noscript>`;
      html = html.replace(tag, replacement);
      changed = true;
    }
    if (changed) { writeFileSync(file, html); injected++; }
    else untouched++;
  }
}

console.log(`Built static site from site/ to dist/ (injected critical CSS: ${injected}, already: ${skipped}, no-link: ${untouched}).`);
