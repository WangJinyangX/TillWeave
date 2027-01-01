import json, tempfile, unittest
from pathlib import Path
from deploy import web_tool_closure as c


class WebClosureTest(unittest.TestCase):
    def test_each_native_stage_actually_invokes_the_compiler(self):
        import shlex
        f=(Path(__file__).resolve().parents[1]/"web/Dockerfile").read_text()
        for abi in ("gnu","musl"):
            stage=f.split(" AS css-"+abi+"\n",1)[1].split("\nFROM ",1)[0]
            calls=[shlex.split(l[4:].split(" && ",1)[0]) for l in stage.replace("\\\n", "").splitlines() if l.startswith("RUN ")]
            self.assertIn(["python3","/recipe/build_binding.py","/build/source.zip","/build/source",
                           "--abi",abi,"--evidence","/out/proof","--output","/out/lightningcss.node"],calls)

    def test_raw_emitted_features_and_source_paths_are_reconstructed(self):
        wp="path+file:///build/source/node#lightningcss_node@0.1.0"
        meta={"packages":[{"id":wp,"name":"lightningcss_node","version":"0.1.0","manifest_path":"/build/source/node/Cargo.toml"}]}
        cargo={"reason":"compiler-artifact","package_id":"registry+https://github.com/rust-lang/crates.io-index#unit@1.0.0",
               "manifest_path":"/build/cargo/registry/src/index-123/unit-1.0.0/Cargo.toml",
               "features":["std"],"target":{"crate_types":["rlib"]},"filenames":[]}
        lib={"reason":"compiler-artifact","package_id":wp,"manifest_path":"/build/source/node/Cargo.toml","features":[],
             "target":{"crate_types":["cdylib"]},"filenames":["/build/target/x/release/liblightningcss.so"]}
        def log(*rows):return "\n".join(json.dumps(r) for r in rows).encode()
        self.assertEqual(c.reconstruct_compiled(log(cargo,{**cargo,"features":["std","alloc"]},lib),meta),
                         [["lightningcss_node","0.1.0",[[]]],["unit","1.0.0",[["std"],["alloc","std"]]]])
        for row in ({**cargo,"manifest_path":"/other/unit/Cargo.toml"},{**cargo,"package_id":"registry+https://example.invalid#unit@1.0.0"}):
            with self.subTest(row=row),self.assertRaises(ValueError): c.reconstruct_compiled(log(row,lib),meta)
        with self.assertRaisesRegex(ValueError,"ambiguous"): c.reconstruct_compiled(log(cargo,lib,lib),meta)

    def test_raw_host_and_target_variants_and_compiled_material_are_both_required(self):
        selected=[["suite","1.0",[""]],["part","2.0",["alloc,std","std"]]]
        compiled=[["suite","1.0",[[]]],["part","2.0",[["std"],["alloc","std"],["std"]]]]
        declared={("part","2.0"):"a"*64,("linux-only","3.0"):"b"*64}
        fetched={"part-2.0.crate":{"name":"part","version":"2.0"}}
        c.verify_compiled_inputs(selected,compiled,declared,fetched)
        with self.assertRaisesRegex(ValueError,"feature variants"):
            c.verify_compiled_inputs(selected,[compiled[0],["part","2.0",[["alloc","std"]]]],declared,fetched)
        with self.assertRaisesRegex(ValueError,"registry archive"):
            c.verify_compiled_inputs(selected,compiled,declared,{"linux-only-3.0.crate":{"name":"linux-only","version":"3.0"}})

    def test_pagination_keeps_originals_and_separate_ecosystems(self):
        calls=[]
        def request(rows):
            calls.append(rows)
            raw=({"results":[{"vulns":[{"id":"EXAMPLE-A"}],"next_page_token":"second"},{}]} if len(calls)==1
                else {"results":[{"vulns":[{"id":"EXAMPLE-B"}]}]})
            return json.dumps(raw).encode()
        with tempfile.TemporaryDirectory() as root:
            dest=Path(root)/"out"
            r=c.audit([("crates.io","alpha","1"),("npm","alpha","1")],dest,request)
            self.assertEqual(r["rawFindings"],[["crates.io","alpha","1",["EXAMPLE-A","EXAMPLE-B"]]])
            self.assertEqual(r["coordinateCount"],2)
            self.assertEqual(calls[1][0]["page_token"],"second")
            self.assertEqual(len(list(dest.glob("*-response.json"))),2)

    def test_reject_missing_scope_or_infinite_pagination(self):
        for raw in [b'{"results":[]}',b'{"results":[{"unknown":"x"}]}',b'{"results":[{"next_page_token":"repeated"}]}']:
            with self.subTest(raw=raw),tempfile.TemporaryDirectory() as root,self.assertRaises(ValueError):
                c.audit([("crates.io","alpha","1")],Path(root)/"out",lambda rows:raw)

    def test_fork_commit_results_require_all_pages_and_the_exact_revision(self):
        ids="a"*40;calls=[]
        def request(q):
            calls.append(q);return json.dumps({"results":[{"next_page_token":"two"} if len(calls)==1 else {"vulns":[{"id":"record"}]}]}).encode()
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(c.advisory_commit(ids,Path(t),request),["record"])
            self.assertEqual(calls,[[{"commit":ids}],[{"commit":ids,"page_token":"two"}]])
        with tempfile.TemporaryDirectory() as t,self.assertRaises(ValueError):
            c.advisory_commit("truncated",Path(t),request)

    def test_native_bundler_rejects_wrong_stage_member_and_archive_before_network(self):
        from deploy import rolldown_source as b
        import base64
        for abi in ("gnu","musl"):
            name="@rolldown/binding-linux-x64-"+abi; path="node_modules/"+name; sri="sha512-"+base64.b64encode(bytes(64)).decode()
            tar="https://registry.npmjs.org/"+name+"/-/binding-linux-x64-"+abi+"-1.6.0.tgz"
            locked={"packages":{path:{"version":"1.6.0","resolved":tar,"integrity":sri}}}
            pkg={"path":path,"name":name,"version":"1.6.0","artifact":{"url":tar,"integrity":sri},
                 "files":[{"path":"rolldown-binding.linux-x64-"+abi+".node","bytes":12,"sha256":b.PINS[abi][1]}]}
            inv={"packages":[pkg],"platform":{"libc":"glibc" if abi=="gnu" else "musl"}}
            def no_network(_):self.fail("non-matching physical inputs should fail before any download")
            with tempfile.TemporaryDirectory() as t:
                with self.assertRaisesRegex(ValueError,"Actual native"):
                    b.binding(abi,locked,inv,[12,"f"*64],Path(t),no_network)
                with self.assertRaisesRegex(ValueError,"official archive"):
                    pkg["artifact"]["url"]+=".different"
                    b.binding(abi,locked,inv,[12,b.PINS[abi][1]],Path(t),no_network)

    def test_incomplete_compiler_binding_fails(self):
        root=Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            proof=Path(tmp); (proof/"receipt.json").write_text('{"sourceArchive":"not from accepted source"}')
            with self.assertRaisesRegex(ValueError,"scope"):
                c.checked(proof,"sha256:"+"0"*64,"gnu",root)


if __name__=="__main__":
    unittest.main()
