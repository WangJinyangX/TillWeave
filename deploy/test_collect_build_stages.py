from pathlib import Path
import tempfile
import unittest
from deploy.collect_build_stages import RECIPES, plan

ROOT=Path(__file__).resolve().parents[1]
SOURCE="a"*40

class BuildCoverageTest(unittest.TestCase):
    def test_actual_maven_launcher_and_one_answer_per_jar(self):
        import hashlib, json
        from deploy.maven_launcher import actual, request_coordinates, verify_response
        with tempfile.TemporaryDirectory() as d:
            h=Path(d);(h/"lib").mkdir();(h/"boot").mkdir()
            j=h/"lib/a.jar";j.write_bytes(b"x")
            spec={"files":{"lib/a.jar":{"sha256":hashlib.sha256(b"x").hexdigest(),"coordinate":"io.test:a:1"}}}
            rows=actual(h,spec)
            self.assertEqual(request_coordinates(rows)["queries"][0]["package"]["name"],"io.test:a")
            self.assertEqual(verify_response(rows,b'{"results":[{}]}'),{})
            self.assertEqual(verify_response(rows,b'{"results":[{"vulns":[{"id":"TEST"}]}]}'),{"lib/a.jar":["TEST"]})
            for raw in (b'{"results":[]}',b'{"results":[{"unexpected":[]}]}',b'{"results":[{"vulns":[{}]}]}'):
                with self.assertRaises(ValueError):verify_response(rows,raw)
            j.write_bytes(b"y")
            with self.assertRaises(ValueError):actual(h,spec)

    def test_seed_must_match_the_exact_candidate_pom(self):
        from deploy.seal_maven_inputs import checked_source_pom_marker
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); h="f"*64
            with self.assertRaises(FileNotFoundError):checked_source_pom_marker(p,h)
            (p/".tillweave-pom-sha256").write_bytes((h+"\n").encode("ascii"))
            self.assertEqual(checked_source_pom_marker(p,h),(h+"\n").encode("ascii"))
            with self.assertRaises(ValueError):checked_source_pom_marker(p,"1"*64)

    def test_exact_export_edges_not_just_sibling_bakes(self):
        targets,_=plan(ROOT,SOURCE,"v1.2.0",ROOT/"api/target/maven-dependencies",ROOT/"native",ROOT/"pure")
        self.assertEqual(targets["api"]["target"].get("contexts"),{"build":"target:api-build"})
        self.assertEqual(targets["web"]["target"].get("contexts"),{"build":"target:web-build"})
        self.assertEqual(targets["web-build"]["target"].get("contexts"),{"css-musl":"target:web-css-musl"})
        self.assertEqual(targets["db-compiler"]["target"].get("contexts"),{"fetch":"target:db-fetch"})
        self.assertEqual(targets["db"]["target"].get("contexts"),{"fetch":"target:db-fetch","compiler":"target:db-compiler"})
        self.assertNotIn("contexts",targets["db-fetch"]["target"])
        self.assertEqual(targets["agent"]["target"]["contexts"],{"tw_consumer":str((ROOT/"native").resolve()),
                         "tw_public_wheels":str((ROOT/"pure").resolve())})
        self.assertEqual([k for k,v in targets.items() if "tw_consumer" in v["target"].get("contexts",{})],["agent"])

    def test_edge_records_compare_renamed_roots_and_reject_content_changes(self):
        from deploy.stage_edges import compare, file_inventory
        import io, tarfile
        def archive(root,items):
            f=io.BytesIO()
            with tarfile.open(fileobj=f,mode="w") as tar:
                for suffix,raw in items:
                    item=tarfile.TarInfo(root+suffix);item.size=len(raw)
                    tar.addfile(item,io.BytesIO(raw))
            f.seek(0)
            return file_inventory(f)
        a=archive("old",[("/a",b"one"),("/b",b"two")])
        self.assertEqual(compare(a,archive("new",[("/a",b"one"),("/b",b"two")]))["files"],2)
        for items in [[("/a",b"one")],[("/a",b"one"),("/b",b"changed")]]:
            with self.assertRaises(ValueError):compare(a,archive("new",items))
        with self.assertRaises(ValueError):archive("root",[("/a",b"x"),("/a",b"x")])

    def test_inert_inspection_removes_only_its_own_container_and_anonymous_volumes(self):
        from unittest.mock import patch
        from deploy.stage_edges import inert
        digest="sha256:"+"9"*64
        cid="3"*64
        with patch("deploy.stage_edges.subprocess.check_output",return_value=cid) as create, patch("deploy.stage_edges.subprocess.run") as remove:
            with self.assertRaisesRegex(ValueError,"demo"):
                with inert(digest) as seen:
                    self.assertEqual(seen,cid)
                    raise ValueError("demo")
            self.assertIn("--read-only",create.call_args.args[0])
            self.assertEqual(remove.call_args.args[0],["docker","rm","-v",cid])
        with patch("deploy.stage_edges.subprocess.check_output") as create:
            with self.assertRaises(ValueError):
                with inert("tag:latest"):pass
            create.assert_not_called()

    def test_actual_resolver_includes_pom_only_and_classifier_inputs(self):
        from deploy.maven_launcher import resolver_inputs,audit_resolver
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def pom(a):
                folder=root/"org"/"sample"/a/"1";folder.mkdir(parents=True)
                p=folder/(a+"-1.pom")
                p.write_text(f"<project><groupId>org.sample</groupId><artifactId>{a}</artifactId><version>1</version></project>")
                return p
            par=pom("parent");lib=pom("lib");jar=lib.with_name("lib-1-tests.jar");jar.write_bytes(b"classifier-test")
            rows=resolver_inputs(root,[par,lib,jar])
            self.assertEqual([r["coordinate"] for r in rows],["org.sample:lib:1","org.sample:parent:1"])
            self.assertEqual(set(rows[0]["files"]),{"lib-1.pom","lib-1-tests.jar"})
            q=Mock(return_value={"findings":{"org/sample/lib/1":["SYNTHETIC"]}})
            result=audit_resolver(rows,root/"out",q)
            self.assertEqual(result["findings"],1)
            self.assertEqual(result["batches"][0]["coordinates"],[r["coordinate"] for r in rows])
            self.assertEqual(q.call_args.args[0],rows)
            with self.assertRaisesRegex(ValueError,"Missing physical"):resolver_inputs(root,[jar])
            par.write_text("<project><groupId>org.other</groupId><artifactId>parent</artifactId><version>1</version></project>")
            with self.assertRaisesRegex(ValueError,"coordinate"):resolver_inputs(root,[par])

    def test_all_actual_stages_and_test_recipes_must_be_named(self):
        targets,bases=plan(ROOT,SOURCE,"v1.2.0",ROOT/"api/target/maven-dependencies",ROOT/"native",ROOT/"pure")
        self.assertEqual(set(targets),{"api-build","api","api-test","web-css-gnu","web-css-musl","web-build","web","db-fetch","db-compiler","db","worker","worker-test","agent"})
        self.assertEqual(len(bases),8)
        self.assertIn("mavenrepo",targets["api-test"]["target"]["contexts"])
        self.assertTrue(all(b.startswith("sha256:") for b in bases.values()))
        self.assertEqual(len(set(v["target"]["tags"][0] for v in targets.values())),13)

    def test_unpinned_or_new_stage_never_reports_complete(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for _,(ctx,name,_) in RECIPES.items():
                p=root/ctx/name
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes((ROOT/ctx/name).read_bytes())
            p=root/"worker/Dockerfile"
            p.write_text("FROM alpine:latest\n")
            with self.assertRaisesRegex(ValueError,"new or unpinned"):
                plan(root,SOURCE,"v1.2.0",root/"cache",root/"native",root/"pure")
            p.write_text((ROOT/"worker/Dockerfile").read_text()+"\nFROM alpine@sha256:"+"b"*64+" AS hidden\n")
            with self.assertRaisesRegex(ValueError,"new or unpinned"):
                plan(root,SOURCE,"v1.2.0",root/"cache",root/"native",root/"pure")

    def test_sealed_seed_ignores_private_metadata_and_detects_wrong_hash(self):
        from deploy.seal_maven_inputs import sealed_seed
        import hashlib, zipfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); seed=root/"cache"; f=seed/"sample"/"lib"/"1"
            f.mkdir(parents=True)
            pom=f/"lib-1.pom"; jar=f/"lib-1.jar"
            pom.write_text("<project><groupId>sample</groupId><artifactId>lib</artifactId><version>1</version></project>")
            with zipfile.ZipFile(jar,"w") as z:
                z.writestr("file","sample")
            for p in (pom,jar):
                p.with_name(p.name+".sha256").write_text(hashlib.sha256(p.read_bytes()).hexdigest())
            (seed/"settings.xml").write_text("<settings/>")
            (f/"_remote.repositories").write_text("fixture")
            out=root/"out"; manifest=sealed_seed(seed,out)
            self.assertEqual(set(manifest),{p.relative_to(seed).as_posix() for p in (pom,jar)})
            self.assertEqual({p.name for p in out.rglob("*") if p.is_file()},
                             {pom.name,jar.name,pom.name+".sha256",jar.name+".sha256"})
            side=jar.with_name(jar.name+".sha256");side.write_text("0"*64)
            with self.assertRaisesRegex(ValueError,"checksum mismatch"):
                sealed_seed(seed,root/"bad")
            side.unlink()
            with self.assertRaisesRegex(ValueError,"without a verified checksum"):
                sealed_seed(seed,root/"missing")

    def test_packaged_runtime_embedded_boot_tool_requires_exact_carrier_and_member(self):
        import hashlib
        import zipfile
        from unittest.mock import patch
        from deploy import collect_build_stages as stages
        actual = stages._BOOT_JARMODE
        self.assertEqual(actual["coordinate"], "org.springframework.boot:spring-boot-jarmode-tools:4.2.1")
        self.assertEqual(actual["member_bytes"], 64769)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); cache = root / "cache"; cache.mkdir()
            carrier = cache / actual["carrier"]
            carrier.parent.mkdir(parents=True)
            body = b"synthetic embedding only"; bundle = root / "api.jar"
            with zipfile.ZipFile(carrier, "w") as z:
                z.writestr(actual["member"], body)
            spec = dict(actual, member_bytes=len(body),
                        member_sha256=hashlib.sha256(body).hexdigest(),
                        carrier_sha256=hashlib.sha256(carrier.read_bytes()).hexdigest())
            def app(name, payload):
                with zipfile.ZipFile(bundle, "w") as z:
                    z.writestr(name, payload)
            with patch.object(stages, "_BOOT_JARMODE", spec):
                app(actual["runtime"], body)
                row = stages.check_packaged_jars(bundle, cache)[actual["runtime"]]
                self.assertEqual(row["matchingInputs"], [])
                self.assertEqual(row["embeddedInput"]["carrierInput"], actual["carrier"])
                self.assertEqual(row["embeddedInput"]["memberSha256"], spec["member_sha256"])
                app("BOOT-INF/lib/unreviewed.jar", body)
                with self.assertRaisesRegex(ValueError, "no identical"):
                    stages.check_packaged_jars(bundle, cache)
                app(actual["runtime"], b"different")
                with self.assertRaisesRegex(ValueError, "no identical"):
                    stages.check_packaged_jars(bundle, cache)
                link = zipfile.ZipInfo(actual["runtime"])
                link.create_system = 3
                link.external_attr = 0o120777 << 16
                with zipfile.ZipFile(bundle, "w") as z:
                    z.writestr(link, body)
                with self.assertRaisesRegex(ValueError, "not an ordinary"):
                    stages.check_packaged_jars(bundle, cache)
                encrypted = zipfile.ZipInfo(actual["runtime"])
                encrypted.flag_bits = 1
                encrypted.file_size = len(body)
                with self.assertRaisesRegex(ValueError, "not an ordinary"):
                    stages._packaged_boot_jarmode(cache, {spec["carrier_sha256"]: [spec["carrier"]]},
                                                  encrypted, spec["member_sha256"])
                app(actual["runtime"], body)
                carrier.rename(carrier.with_name("wrong.jar"))
                with self.assertRaisesRegex(ValueError, "no identical"):
                    stages.check_packaged_jars(bundle, cache)

    def test_packaged_runtime_jars_must_match_exact_builder_bytes(self):
        from deploy.collect_build_stages import check_packaged_jars
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); cache=root/"cache";cache.mkdir()
            (cache/"first.jar").write_bytes(b"actual")
            (cache/"unused.jar").write_bytes(b"cache only")
            bundle=root/"api.jar"
            with zipfile.ZipFile(bundle,"w") as z:
                z.writestr("BOOT-INF/lib/first.jar",b"actual")
            mapped=check_packaged_jars(bundle,cache)
            self.assertEqual(list(mapped),["BOOT-INF/lib/first.jar"])
            self.assertEqual(mapped["BOOT-INF/lib/first.jar"]["matchingInputs"],["first.jar"])
            (cache/"first.jar").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"no identical"):
                check_packaged_jars(bundle,cache)
