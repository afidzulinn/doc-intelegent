// Offline, single-file preview of the same studio included in the authenticated SPA.
import { build } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { mkdir, writeFile } from "node:fs/promises";

const root = new URL("../", import.meta.url);
const result = await build({
  root: fileURLToPath(root), configFile:false, plugins:[react()],
  define: {"process.env.NODE_ENV": JSON.stringify("production")},
  build:{write:false,cssCodeSplit:false, lib:{
    entry:fileURLToPath(new URL("src/workflow/preview.tsx", root)),name:"Studio",formats:["iife"]
  }}
});
const assets = (Array.isArray(result) ? result[0] : result).output;
const js = assets.find(a=>a.type==="chunk").code;
const css = assets.find(a=>a.fileName.endsWith(".css")).source;
const dir = new URL("../docs/workflow/", root);
await mkdir(dir,{recursive:true});
await writeFile(new URL("studio.html",dir),
  '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>DocIntel | Workflow studio</title><style>'
  +css+'</style></head><body><main id="root"></main><script>'+js.replaceAll(/<\/script/gi,"<\\/script")+'</script></body></html>');
