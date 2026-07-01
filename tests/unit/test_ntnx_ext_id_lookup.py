from __future__ import absolute_import, division, print_function

import sys
import types
import unittest
from unittest.mock import patch

ansible_module = types.ModuleType("ansible")
ansible_errors = types.ModuleType("ansible.errors")
ansible_plugins = types.ModuleType("ansible.plugins")
ansible_lookup = types.ModuleType("ansible.plugins.lookup")


class AnsibleError(Exception):
    pass


class LookupBase(object):
    pass


ansible_errors.AnsibleError = AnsibleError
ansible_lookup.LookupBase = LookupBase
sys.modules.setdefault("ansible", ansible_module)
sys.modules["ansible.errors"] = ansible_errors
sys.modules["ansible.plugins"] = ansible_plugins
sys.modules["ansible.plugins.lookup"] = ansible_lookup

from plugins.lookup.ntnx_ext_id import LookupModule


class FakeResponse(object):
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("http error")

    def json(self):
        return self.payload


class FakeSession(object):
    def __init__(self, responses):
        self.responses = list(responses)
        self.verify = None
        self.headers = {}
        self.auth = None
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.responses.pop(0)


class LookupExtIdTests(unittest.TestCase):
    def setUp(self):
        self.lookup = LookupModule()

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_resolves_single_ext_id_by_default_attribute(self, session_cls):
        session = FakeSession([FakeResponse({"data": [{"extId": "cluster-1"}]})])
        session_cls.return_value = session

        result = self.lookup.run(
            ["my-cluster"],
            resource="cluster",
            nutanix_host="pc.example.com",
            nutanix_username="admin",
            nutanix_password="secret",
            validate_certs=False,
        )

        self.assertEqual(result, ["cluster-1"])
        self.assertEqual(session.verify, False)
        self.assertEqual(session.auth, ("admin", "secret"))
        self.assertEqual(
            session.calls[0]["params"]["$filter"],
            "name eq 'my-cluster'",
        )

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_resolves_multiple_terms(self, session_cls):
        session = FakeSession(
            [
                FakeResponse({"data": [{"extId": "vm-1"}]}),
                FakeResponse({"data": [{"extId": "vm-2"}]}),
            ]
        )
        session_cls.return_value = session

        result = self.lookup.run(
            ["vm-one", "vm-two"],
            resource="vm",
            nutanix_host="pc.example.com",
            nutanix_username="admin",
            nutanix_password="secret",
        )

        self.assertEqual(result, ["vm-1", "vm-2"])

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_uses_filter_attribute_override(self, session_cls):
        session = FakeSession([FakeResponse({"data": [{"extId": "user-1"}]})])
        session_cls.return_value = session

        result = self.lookup.run(
            ["alice@example.com"],
            resource="user",
            filter_attribute="username",
            nutanix_host="pc.example.com",
            nutanix_username="admin",
            nutanix_password="secret",
        )

        self.assertEqual(result, ["user-1"])
        self.assertEqual(
            session.calls[0]["params"]["$filter"],
            "username eq 'alice@example.com'",
        )

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_uses_raw_filter(self, session_cls):
        session = FakeSession([FakeResponse({"data": [{"extId": "subnet-1"}]})])
        session_cls.return_value = session

        result = self.lookup.run(
            [],
            resource="subnet",
            filter="name eq 'vlan-100'",
            nutanix_host="pc.example.com",
            nutanix_api_key="api-key",
        )

        self.assertEqual(result, ["subnet-1"])
        self.assertEqual(session.headers["X-Nutanix-Api-Key"], "api-key")
        self.assertEqual(
            session.calls[0]["params"]["$filter"],
            "name eq 'vlan-100'",
        )

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_returns_all_matches_when_fail_on_multiple_is_false(self, session_cls):
        session = FakeSession(
            [FakeResponse({"data": [{"extId": "vm-1"}, {"extId": "vm-2"}]})]
        )
        session_cls.return_value = session

        result = self.lookup.run(
            ["duplicate"],
            resource="vm",
            fail_on_multiple=False,
            nutanix_host="pc.example.com",
            nutanix_username="admin",
            nutanix_password="secret",
        )

        self.assertEqual(result, [["vm-1", "vm-2"]])

    @patch("plugins.lookup.ntnx_ext_id.requests.Session")
    def test_returns_none_when_fail_on_missing_is_false(self, session_cls):
        session = FakeSession([FakeResponse({"data": []})])
        session_cls.return_value = session

        result = self.lookup.run(
            ["missing"],
            resource="cluster",
            fail_on_missing=False,
            nutanix_host="pc.example.com",
            nutanix_username="admin",
            nutanix_password="secret",
        )

        self.assertEqual(result, [None])

    def test_requires_resource(self):
        with self.assertRaises(AnsibleError):
            self.lookup.run(
                ["cluster"],
                nutanix_host="pc.example.com",
                nutanix_username="admin",
                nutanix_password="secret",
            )

    def test_rejects_unknown_resource(self):
        with self.assertRaises(AnsibleError):
            self.lookup.run(
                ["cluster"],
                resource="unknown",
                nutanix_host="pc.example.com",
                nutanix_username="admin",
                nutanix_password="secret",
            )


if __name__ == "__main__":
    unittest.main()