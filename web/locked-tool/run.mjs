// Narrow calls for the reviewed root manifest; developer-facing npm run commands are unchanged.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { delimiter, dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";
const root=dirname(dirname(fileURLToPath(import.meta.url)));
assert.equal(resolve(process.cwd()),root);
const pkg=JSON.parse(readFileSync(resolve(root,"package.json"),"utf8"));
const scripts={dev:"vite",build:"vue-tsc --noEmit && vite build",preview:"vite preview",test:"playwright test"};
assert.deepEqual(pkg.scripts,scripts);
const [task,...args]=process.argv.slice(2);
const commands={
 build:[["node_modules/vue-tsc/bin/vue-tsc.js","--noEmit"],["node_modules/vite/bin/vite.js","build"]],
 preview:[["node_modules/vite/bin/vite.js","preview"]],
 test:[["node_modules/@playwright/test/cli.js","test"]],
 "install-chromium":[["node_modules/@playwright/test/cli.js","install","--with-deps","chromium","--only-shell"]]
};
assert.ok(Object.hasOwn(commands,task));
if(task==="build" || task==="install-chromium")assert.equal(args.length,0);
const env={...process.env,PATH:[resolve(root,"node_modules/.bin"),process.env.PATH??""].join(delimiter),
 npm_lifecycle_event:task,npm_lifecycle_script:scripts[task]??"",npm_package_name:pkg.name,npm_package_version:pkg.version,INIT_CWD:root};
for(const command of commands[task]){
 const p=spawnSync(process.execPath,[...command,...args],{stdio:"inherit",cwd:root,env});
 if(p.error)throw p.error;
 if(p.status!==0){process.exitCode=p.status??1;break;}
}
