// Non-sensitive compatibility fixtures for the actual compiled Linux Node binding.
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";
import { createRequire } from "node:module";
import { createHash } from "node:crypto";

const [nativePath] = process.argv.slice(2);
assert.ok(nativePath && nativePath.endsWith(".node"), "Pass the exact built native file");
const require = createRequire(import.meta.url);
const binding = require(resolve(nativePath));
assert.equal(typeof binding.transform,"function");
assert.equal(typeof binding.bundle,"function");
const plain=binding.transform({
  filename:"kiosk.css",code:Buffer.from(".cart { color: red; & .total { display: flex } }"),
  minify:true,sourceMap:true,targets:{chrome:95<<16},drafts:{nesting:true}
});
assert.match(plain.code.toString(),/display:flex/);
assert.match(plain.code.toString(),/\.cart/);
const map=JSON.parse(plain.map.toString());
assert.equal(map.version,3);
assert.ok(map.sources.includes("kiosk.css") && map.mappings.length>0);
const classes=binding.transform({
  filename:"cart.module.css",code:Buffer.from(".total { display: flex }"),
  minify:true,cssModules:true
});
assert.ok(classes.exports.total.name);
assert.ok(classes.code.toString().includes(classes.exports.total.name));
// Keep ordinary syntax errors observable rather than returning a silent empty style.
assert.throws(()=>binding.transform({filename:"invalid.css",code:Buffer.from(".x { color: red } @import url(late.css);"),minify:true,errorRecovery:false}), /@import rules must precede/);

const dir=mkdtempSync(join(tmpdir(),"tillweave-css-"));
try {
  writeFileSync(join(dir,"base.css"),".base { padding: 2px; }");
  writeFileSync(join(dir,"main.css"),'@import "./base.css"; .total { color: red; }');
  const bundled=binding.bundle({filename:join(dir,"main.css"),projectRoot:dir,
    minify:true,sourceMap:true});
  assert.match(bundled.code.toString(),/padding:2px/);
  assert.match(bundled.code.toString(),/\.total/);
  assert.doesNotMatch(bundled.code.toString(),/@import/);
  assert.equal(JSON.parse(bundled.map.toString()).version,3);
} finally {
  const target=resolve(dir);
  assert.equal(dirname(target),resolve(tmpdir()));
  assert.match(basename(target),/^tillweave-css-[a-zA-Z0-9]+$/);
  rmSync(target,{recursive:true});
}
console.log(JSON.stringify({nativeSHA256:createHash("sha256").update(readFileSync(nativePath)).digest("hex"),
  node:process.versions.node,modulesABI:process.versions.modules,platform:process.platform,arch:process.arch,
  cases:["nested-minified-css","source-map","css-module","invalid-css-rejected","bundled-import"]}));
