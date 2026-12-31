// Measure the actual runner's isolated test browser, not a system browser or user profile.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {createReadStream} from "node:fs";
import {readFile,readdir,realpath,stat,writeFile} from "node:fs/promises";
import {join,relative,resolve,sep} from "node:path";
import {chromium} from "@playwright/test";
const [receipt]=process.argv.slice(2);
const root=resolve(process.env.PLAYWRIGHT_BROWSERS_PATH??"");
assert.ok(receipt && process.platform==="linux" && process.env.RUNNER_TEMP && root===join(resolve(process.env.RUNNER_TEMP),"tw-playwright-browsers"));
const expected=JSON.parse(await readFile("node_modules/playwright-core/browsers.json","utf8")).browsers;
const files=[];
async function fingerprint(file){
 const h=createHash("sha256"); for await(const chunk of createReadStream(file))h.update(chunk);return h.digest("hex");
}
async function inventory(dir){
 for(const item of await readdir(dir,{withFileTypes:true})){
  const path=join(dir,item.name);const rel=relative(root,path);
  if(dir===root && item.name===".links") continue; // npm/Playwright checkout pointer, not executable material.
  if(item.isDirectory()) await inventory(path);
  else if(item.isSymbolicLink()){
   const dest=await realpath(path);assert.ok(dest.startsWith(root+sep));files.push({path:rel,type:"link",target:relative(root,dest)});
  }else{
   assert.ok(item.isFile());files.push({path:rel,bytes:(await stat(path)).size,sha256:await fingerprint(path)});
  }
 }
}
await inventory(root);
const server=await chromium.launchServer({headless:true,host:"127.0.0.1"});
let outcome;
try{
 const pid=server.process().pid;
 const binary=await realpath("/proc/"+pid+"/exe");
 assert.ok(binary.startsWith(root+sep));
 const browser=await chromium.connect(server.wsEndpoint());
 try{
  const page=await browser.newPage();await page.setContent("<title>Tool identity</title><p>ready</p>");assert.equal(await page.title(),"Tool identity");
  const version=browser.version();const role=expected.find(x=>x.name==="chromium-headless-shell");assert.ok(role);
  assert.equal(version,role.browserVersion);
  const maps=await readFile("/proc/"+pid+"/maps","utf8");
  const libs=[...new Set(maps.split("\n").map(v=>v.match(/^\S+\s+\S+\s+\S+\s+\S+\s+\d+\s+(\/.*)$/)?.[1]).filter(x=>x && x.match(/\.so(?:\.\d+)*$/)))].sort();
  const loaded=[];
  for(const lib of libs){const actual=await realpath(lib);assert.ok(actual.startsWith(root+sep) || actual.startsWith("/usr/") || actual.startsWith("/lib"));loaded.push({path:actual.startsWith(root+sep)?relative(root,actual):actual,sha256:await fingerprint(actual)});}
  outcome={headlessVersion:version,revision:role.revision,binary:relative(root,binary),binarySHA256:await fingerprint(binary),loaded};
 }finally{await browser.close();}
}finally{await server.close();}
const identity={platform:process.platform+"/"+process.arch,playwrightManifestSHA256:await fingerprint("node_modules/playwright-core/browsers.json"),
 executable:outcome,actualInstall:files.sort((a,b)=>a.path.localeCompare(b.path))};
await writeFile(receipt,JSON.stringify(identity)+"\n",{flag:"wx"});
console.log("Verified actual isolated headless browser",outcome.headlessVersion,"installed files",files.length);
