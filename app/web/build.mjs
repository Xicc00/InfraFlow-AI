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
const favicon = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" fill="#0F9F8F"/><path d="M8 21 L14 11 L18 17 L21 13 L25 21" fill="none" stroke="#fff" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
fs.writeFileSync(path.join(out, "favicon.svg"), favicon);
fs.cpSync(path.join(here, "fonts"), path.join(out, "fonts"), { recursive: true });   // self-hosted (CSP: fonts from 'self' only)
fs.writeFileSync(path.join(out, "index.html"), `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#0E1B2E">
<meta name="description" content="InfraFlow AI — AI admin assistant: policy answers with sources, receipt checks and approvals.">
<title>InfraFlow AI</title>
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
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
