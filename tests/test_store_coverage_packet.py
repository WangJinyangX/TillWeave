"""Only the sanitized synthetic evidence packet contract, no model or live resources."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]

class PacketTest(unittest.TestCase):
    def module(self):
        spec=importlib.util.spec_from_file_location("coverage_packet",ROOT/"agent/evaluation/coverage_packet.py")
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

    def test_projection_keeps_real_refs_and_suppresses_identity_and_unexpected_fields(self):
        m=self.module()
        card={"id":"PRIVATE_SENTINEL","trace":{"status":"complete","question":"explain","model":"PRIVATE_SENTINEL",
              "check":"orders","refs":["compare.0.net"],"tools":[{"tool":"compare","position":0,"cookie":"PRIVATE_SENTINEL"}],
              "requests":2,"inputTokens":40,"outputTokens":5,"elapsedMs":90},
              "facts":{"compare.0.net":{"label":"Net","value":"3.00","observation":"PRIVATE_SENTINEL"}},"nextCheck":"orders"}
        rep={"rows":[{"store":{"id":"PRIVATE_SENTINEL","code":"A"},"current":{"amounts":{"paid":"3.00","refund":"0.00","net":"3.00","secret":"PRIVATE_SENTINEL"}},"baseline":{"amounts":{"paid":"0.00","refund":"0.00","net":"0.00"}}}]}
        item=m.project(card,rep)
        self.assertEqual(item["selectedReferences"],["compare.0.net"]);self.assertNotIn("PRIVATE_SENTINEL",json.dumps(item))
        self.assertEqual(item["displayedNextCheck"],"orders");self.assertEqual(item["storeRows"][0]["code"],"A")
        card["trace"]["refs"]=["missing.0.ref"]
        with self.assertRaises(ValueError):m.project(card,rep)

    def test_store_only_inside_new_private_trial_and_never_overwrite(self):
        m=self.module()
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);base=root/".local/acceptance";base.mkdir(parents=True)
            with self.assertRaises(ValueError):m.destination(root,"../misdirect")
            own=m.destination(root,"tillweave-app-test-aabbccddeeff")
            self.assertEqual(own.parent,base)
            m.record(own,"case-5",{"synthetic":True})
            with self.assertRaises(FileExistsError):m.record(own,"case-5",{})
            with self.assertRaises(ValueError):m.record(own,"../../another",{})
            with self.assertRaises(FileExistsError):m.destination(root,"tillweave-app-test-aabbccddeeff")
