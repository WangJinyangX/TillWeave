"""Pure transport / exact identity tests, no network, Docker, package installs or provider calls."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from agent import materials as m


class MaintainedAgentMaterialsTest(unittest.TestCase):
    def test_fixed_manifest_and_original_roles(self):
        lock=m.locked_manifest()
        rows=lock["pureWheelOfficialRoster"]
        self.assertEqual(len(rows),15)
        self.assertEqual(sum(r["size"] for r in rows),1515500)
        self.assertNotIn("pydantic-core",{r["name"] for r in rows})
        self.assertEqual([x[1] for x in m.ROWS],[974932540,974991913])
        self.assertEqual(lock["nativeAssets"]["sourceBundle"]["memberCount"],204)

    def test_exact_public_release_and_reject_changed_asset(self):
        assets=[{"id":i,"name":row["filename"],"state":"uploaded","size":row["size"],
                 "digest":"sha256:"+row["sha256"],"browser_download_url":m.public_url(row)} for row,i in m.ROWS]
        release={"id":m.RELEASE_ID,"tag_name":m.TAG,"target_commitish":m.TAG_COMMIT,
                 "draft":False,"prerelease":True,"assets":assets}
        m.match_repo({"id":m.REPO_ID,"full_name":m.OWNER_REPO,"private":False})
        m.match_tag({"ref":"refs/tags/"+m.TAG,"object":{"type":"commit","sha":m.TAG_COMMIT}})
        m.match_release(release)
        for field,wrong in (("size",1),("digest","sha256:"+"a"*64),("id",1),
                            ("browser_download_url","https://example.com/fake"),("state","new")):
            x=copy.deepcopy(release);x["assets"][0][field]=wrong
            with self.assertRaises(ValueError):m.match_release(x)
        for key,bad in (("draft",True),("prerelease",False),("target_commitish","a"*40)):
            x=copy.deepcopy(release);x[key]=bad
            with self.assertRaises(ValueError):m.match_release(x)

    def test_official_redirect_scope(self):
        end="/github-production-release-asset/"+str(m.REPO_ID)+"/abc-def?token=x"
        self.assertTrue(m.official_redirect("https://release-assets.githubusercontent.com"+end))
        for url in ("https://example.com"+end,"http://release-assets.githubusercontent.com"+end,
                    "https://release-assets.githubusercontent.com"+end.replace(str(m.REPO_ID),"9"),
                    "https://release-assets.githubusercontent.com"+end+"#x",
                    "https://user@release-assets.githubusercontent.com"+end):
            self.assertFalse(m.official_redirect(url))

    def test_exact_range_and_reject_status_or_changed_identity(self):
        response=Mock(code=206,headers={"Content-Length":"3","Content-Range":"bytes 0-2/6","ETag":'"same"'})
        self.assertEqual(m.response_identity(response,0,2,6,None),'"same"')
        with self.assertRaises(ValueError):m.response_identity(response,0,2,6,'"different"')
        for status in (403,429,200):
            response.code=status
            with self.assertRaises(ValueError):m.response_identity(response,0,2,6,None)

    def test_exact_local_context_and_wrong_bytes_or_extra_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); data=b"public fixture"; row={"filename":"synthetic.whl","size":len(data),"sha256":hashlib.sha256(data).hexdigest()}
            q=root/row["filename"];q.write_bytes(data)
            self.assertEqual(m.exact_context(root,[row]),root)
            self.assertEqual(m.same_fd_bytes(q,len(data)),data)
            with self.assertRaises(ValueError):m.same_fd_bytes(q,len(data)-1)
            q.write_bytes(b"changed")
            with self.assertRaises(ValueError):m.exact_context(root,[row])
            q.write_bytes(data);(root/"extra").write_bytes(b"x")
            with self.assertRaises(ValueError):m.exact_context(root,[row])

    def test_notice_tree_exact_body_and_no_extra(self):
        for n in (".","../x","a/../b","/absolute","C:x","a\\b","a//b","a/./b"):
            with self.assertRaises(ValueError):m.safe_member(n)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"notice";selected={"NOTICE.json":b"fixture","notices/bodies/a":b"another"}
            m.write_notices(root,selected);expected=m.notice_roster(selected)
            m.verify_notice_tree(root,expected)
            (root/"extra").mkdir()
            with self.assertRaises(ValueError):m.verify_notice_tree(root,expected)
            (root/"extra").rmdir()
            (root/"notices/bodies/a").write_bytes(b"x")
            with self.assertRaises(ValueError):m.verify_notice_tree(root,expected)

    def test_source_first_reuses_only_exact_explicit_context_before_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); native=root/"native";native.mkdir()
            for row,_ in m.ROWS:
                (native/row["filename"]).write_bytes(b"not the real material")
            opener=Mock()
            with patch.dict(m.os.environ,{},clear=True):
                with self.assertRaises(ValueError):m.prepare_native(root,selected=str(native),opener=opener)
            opener.open.assert_not_called()


    def test_safe_failure_diagnostic_retains_only_fixed_phase_category_status(self):
        import urllib.error
        secret="https://example.invalid/private?token=NEVER_EMIT"
        cases=[
            (m.MaterialVerificationError("maintained-metadata-http-429"),"native-release-metadata",{"phase":"native-release-metadata","category":"maintained-metadata-http","httpStatus":429}),
            (m.MaterialVerificationError("maintained-asset-sha"),"native-source",{"phase":"native-source","category":"unknown-validation-error"}),
            (m.MaterialVerificationError("maintained-transport-sha"),"native-source",{"phase":"native-source","category":"maintained-transport-sha"}),
            (ValueError(secret),secret,{"phase":"unknown","category":"validation-error"}),
            (m.MaterialVerificationError(secret),"pure-wheel",{"phase":"pure-wheel","category":"unknown-validation-error"}),
            (urllib.error.URLError(secret),"native-source",{"phase":"native-source","category":"network-error"}),
            (urllib.error.HTTPError(secret,403,secret,{},None),"native-source",{"phase":"native-source","category":"http-error","httpStatus":403}),
            (PermissionError(secret),"github-env",{"phase":"github-env","category":"permission-error"}),
        ]
        for exc,phase,expected in cases:
            actual=m.failure_diagnostic(exc,phase)
            self.assertEqual(actual,expected)
            self.assertNotIn(secret,json.dumps(actual))



if __name__=="__main__":
    unittest.main()
