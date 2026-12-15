// Builds the React app into ../infraflow/static (committed, so the server needs no Node.js).
//   npm install && npm run build        (or: node build.mjs --watch)
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);
let esbuild;
try { esbuild = require("esbuild"); } catch { esbuild = require(process.env.ESBUILD_PATH || "/opt/npm-tools/node_modules/esbuild"); }
const out = path.resolve(here, "../infraflow/static");
const nodePaths = [path.join(here, "node_modules"), ...(process.env.NODE_PATH || "").split(path.delimiter).filter(Boolean)];

fs.rmSync(out, { recursive: true, force: true });
fs.mkdirSync(out, { recursive: true });
const result = await esbuild.build({
  entryPoints: { app: path.join(here, "src/main.jsx"), style: path.join(here, "src/styles.css") },
  bundle: true, minify: true, sourcemap: false, format: "esm", target: ["es2020"], jsx: "automatic",
  outdir: out, entryNames: "[name]-[hash]", metafile: true, nodePaths, logLevel: "info", external: ["/fonts/*"],
  define: { "process.env.NODE_ENV": '"production"' },
});
const files = Object.keys(result.metafile.outputs).map((f) => path.basename(f));
const js = files.find((f) => f.startsWith("app-") && f.endsWith(".js"));
const css = files.find((f) => f.startsWith("style-") && f.endsWith(".css"));
const favicon = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#5B4BFF"/><stop offset="1" stop-color="#16C6B8"/></linearGradient></defs><rect width="40" height="40" rx="12" fill="url(#g)"/><path d="M13 30V14.5a4.5 4.5 0 0 1 4.5-4.5H27" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/><path d="M13 20.5h9" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round" opacity=".78"/><circle cx="28.5" cy="20.5" r="2.7" fill="#fff"/></svg>`;
fs.writeFileSync(path.join(out, "favicon.svg"), favicon);
fs.cpSync(path.join(here, "fonts"), path.join(out, "fonts"), { recursive: true });   // self-hosted (CSP: fonts from 'self' only)
// installable app (PWA): icons, the manifest and the service worker (home screen, offline shell, push notifications)
fs.cpSync(path.join(here, "icons"), path.join(out, "icons"), { recursive: true });
fs.copyFileSync(path.join(here, "sw.js"), path.join(out, "sw.js"));
fs.writeFileSync(path.join(out, "manifest.webmanifest"), JSON.stringify({
  name: "InfraFlow AI", short_name: "InfraFlow", description: "AI admin assistant: policy answers, receipts, approvals and requests",
  id: "/", start_url: "/", scope: "/", display: "standalone", background_color: "#F4F5FB", theme_color: "#5B4BFF",
  icons: [{ src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" }, { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
    { src: "/icons/icon-maskable-512.png", sizes: "512x512", type: "image/png", purpose: "maskable" }],
  shortcuts: [{ name: "Snap a receipt", url: "/#/receipts", icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }] },
    { name: "Ask AI", url: "/#/ask", icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }] },
    { name: "Approvals", url: "/#/approvals", icons: [{ src: "/icons/icon-192.png", sizes: "192x192" }] }],
}, null, 1));
fs.writeFileSync(path.join(out, "index.html"), `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#F4F5FB">
<meta name="description" content="InfraFlow AI — AI admin assistant: policy answers with sources, receipt checks and approvals.">
<title>InfraFlow AI</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="manifest" href="/manifest.webmanifest">
<link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="InfraFlow">
<link rel="preload" href="/fonts/InstrumentSans-Regular.woff" as="font" type="font/woff" crossorigin>
<link rel="stylesheet" href="/${css}">
</head>
<body>
<div id="root"></div>
<noscript>InfraFlow AI needs JavaScript.</noscript>
<script type="module" src="/${js}"></script>
</body>
</html>
`);
for (const f of fs.readdirSync(out)) console.log(`  ${f.padEnd(28)} ${(fs.statSync(path.join(out, f)).size / 1024).toFixed(1)} kB`);

// Fingerprint of the source the bundle was built from: tests/bundle_test.py fails when JSX or CSS changed after the
// last build, so a pushed change never reaches the server as an old bundle (the server does not build the web app).
import crypto from "node:crypto";
const walk = (d) => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]));
const sources = [...walk(path.join(here, "src")), ...walk(path.join(here, "icons")), path.join(here, "sw.js"), path.join(here, "build.mjs"), path.join(here, "package.json")]
  .map((f) => path.relative(here, f).split(path.sep).join("/")).sort();
const h = crypto.createHash("sha256");
// line endings normalised: a checkout on Windows (CRLF) gives the same fingerprint as Linux
for (const f of sources) { h.update(f + "\0"); h.update(fs.readFileSync(path.join(here, f)).toString("latin1").replace(/\r\n/g, "\n"), "latin1"); h.update("\0"); }
fs.writeFileSync(path.join(out, "build-info.json"), JSON.stringify({ source_sha256: h.digest("hex"), files: sources.length, app: js, style: css }, null, 1) + "\n");
