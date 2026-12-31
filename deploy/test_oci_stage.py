import io,hashlib,json,tarfile,unittest
from deploy import oci_stage as m

class ImageIdentity(unittest.TestCase):
    def build(self,mode="index",wrong=None):
        bio=io.BytesIO(); blobs={}
        def add(raw):
            data=(raw if isinstance(raw,bytes) else json.dumps(raw,sort_keys=True).encode())
            d=m.digest(data);blobs[d]=data;return {"digest":d,"size":len(data)}
        layer=add(b"actual compressed content fixture")
        diff=m.digest(b"uncompressed content fixture")
        cfg=add({"architecture":"amd64","os":"linux","rootfs":{"diff_ids":[diff]}})
        manifest=add({"schemaVersion":2,"config":cfg,"layers":[layer]})
        other={"size":19,"digest":"sha256:"+"f"*64,"platform":{"os":"linux","architecture":"arm64"}}
        child={**manifest,"platform":{"os":"linux","architecture":"amd64"}}
        index=add({"schemaVersion":2,"manifests":[child,other]})
        root=index if mode=="index" else manifest
        with tarfile.open(fileobj=bio,mode="w") as a:
            def put(name,data):
                ti=tarfile.TarInfo(name);ti.size=len(data);a.addfile(ti,io.BytesIO(data))
            put("index.json",json.dumps({"manifests":[root]}).encode())
            for d,data in blobs.items():
                if wrong=="missing-layer" and d==layer["digest"]:continue
                if wrong=="missing-manifest" and d==manifest["digest"]:continue
                if wrong=="corrupt-layer" and d==layer["digest"]:data=b"other"
                put("blobs/sha256/"+d[7:],data)
        bio.seek(0)
        meta={"containerimage.digest":root["digest"],"containerimage.descriptor":root}
        return bio,root["digest"],[diff],meta,cfg["digest"]
    def test_index_or_platform_preserves_actual_layers_with_foreign_architecture_absent(self):
        for mode in ("index","manifest"):
            b,root,layers,meta,c=self.build(mode)
            got=m.bind(b,root,layers,meta)
            self.assertEqual((got["config"],got["orderedDiffIds"]),(c,layers))
            self.assertIn(root,got["ancestry"])
            self.assertEqual(len(got["compressedLayerDigests"]),1)
    def test_classic_loaded_config_must_also_be_proven(self):
        b,r,l,meta,c=self.build("manifest");meta["containerimage.config.digest"]=c
        self.assertEqual(m.bind(b,c,l,meta)["config"],c)
    def test_absent_corrupt_or_unrelated_is_not_accepted(self):
        for err in ("missing-layer","missing-manifest","corrupt-layer","config","root","loaded","diff","size"):
            b,r,l,meta,c=self.build(wrong=err)
            bad="sha256:"+"0"*64
            if err=="config":meta["containerimage.config.digest"]=bad
            if err=="root":meta["containerimage.digest"]=bad
            if err=="loaded":r=bad
            if err=="diff":l=[bad]
            if err=="size":meta["containerimage.descriptor"]["size"]+=1
            with self.subTest(error=err),self.assertRaises(ValueError):m.bind(b,r,l,meta)


    def test_pinned_remote_parent_can_select_an_installed_platform_but_build_requires_actual_index(self):
        b,r,l,meta,c=self.build()
        got=m.bind(b,r,l,meta)
        b.seek(0)
        with self.assertRaises(ValueError):m.bind(b,got["platformManifest"],l,meta)
        b.seek(0)
        self.assertEqual(m.bind(b,got["platformManifest"],l,meta,built=False)["config"],c)
