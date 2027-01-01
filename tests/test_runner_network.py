"""Only synthetic data and mocked service results. Never probe a network."""
import hashlib
from unittest import TestCase
from unittest.mock import patch

from profiles.runner import ready


class Isolated(TestCase):
    def test_bound_sources(self):
        data = {"mac": "02:11:22:33:44:55", "addresses": [
            "192.0.2.10", "2001:db8::11:22ff:fe33:4455", "fe80::11:22ff:fe33:4455"]}
        records = [{"local": a} for a in data["addresses"]]
        link = dict(address=data["mac"], ifname="eth7", addr_info=records)
        self.assertEqual(ready.addresses(data, [link]), "eth7")
        for flag in ["dadfailed", "temporary", "tentative", "deprecated", "stable-privacy"]:
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                ready.addresses(data, [dict(link, addr_info=records[:2] + [
                    dict(records[2], **{flag: True})])])
        with self.assertRaises(ValueError):
            ready.addresses(data, [dict(link, addr_info=records + [{"local": "2001:db8::4"}])])
        with self.assertRaises(ValueError):
            ready.addresses(data, [link, link])

    @patch.object(ready, "BUNDLE")
    def test_proxy_is_explicit(self, bundle):
        bundle.read_bytes.return_value = b"public trust fixture"
        policy = dict(live=True, proxy="http://proxy.example:3128", checks=["test.example"],
                      trust=hashlib.sha256(bundle.read_bytes()).hexdigest())
        self.assertEqual(ready.proxy_env(policy)["https_proxy"], policy["proxy"])
        self.assertEqual(ready.proxy_env({"live": False}), {})
        for change in (dict(proxy=""), dict(proxy="http://user@proxy.example:3128"),
                       dict(trust="wrong"), dict(checks=[]), dict(checks=["-bad"])):
            with self.assertRaises(ValueError):
                ready.proxy_env(dict(policy, **change))

    @patch.object(ready, "POLICY")
    def test_missing_contract(self, policy):
        policy.lstat.side_effect = FileNotFoundError
        with self.assertRaises(FileNotFoundError):
            ready.policy("iid-isolated-example")
