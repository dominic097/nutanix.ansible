# Copyright: (c) 2026, Nutanix
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function

__metaclass__ = type

DOCUMENTATION = r"""
name: ntnx_ext_id
author:
  - Nutanix
short_description: Resolve Nutanix resource ext_id values from human-readable terms
description:
  - Resolve one or more Nutanix Prism Central resource identifiers to their ext_id values.
  - Credentials can be supplied directly or through environment variables.
options:
  _terms:
    description:
      - Terms to resolve.
    type: list
    elements: str
  resource:
    description:
      - Nutanix resource type to query.
    type: str
    required: true
  filter_attribute:
    description:
      - Attribute used for equality matching when C(filter) is not provided.
    type: str
  filter:
    description:
      - Raw OData filter to send directly to the API.
    type: str
  fail_on_multiple:
    description:
      - Fail when a term resolves to multiple results.
    type: bool
    default: true
  fail_on_missing:
    description:
      - Fail when a term does not resolve to any result.
    type: bool
    default: true
  nutanix_host:
    description:
      - Prism Central hostname or IP.
    type: str
    required: true
  nutanix_port:
    description:
      - Prism Central API port.
    type: str
    default: "9440"
  nutanix_username:
    description:
      - Prism Central username.
    type: str
  nutanix_password:
    description:
      - Prism Central password.
    type: str
  nutanix_api_key:
    description:
      - Prism Central API key.
    type: str
  validate_certs:
    description:
      - Whether to verify SSL certificates.
    type: bool
    default: true
requirements:
  - requests
"""

EXAMPLES = r"""
- name: Resolve a cluster ext_id by name
  ansible.builtin.debug:
    msg: "{{ lookup('nutanix.ncp.ntnx_ext_id', 'my-cluster', resource='cluster') }}"

- name: Resolve multiple VM ext_ids
  ansible.builtin.debug:
    msg: "{{ query('nutanix.ncp.ntnx_ext_id', 'vm1', 'vm2', resource='vm') }}"

- name: Resolve a user ext_id by username
  ansible.builtin.debug:
    msg: "{{ lookup('nutanix.ncp.ntnx_ext_id', 'alice@example.com', resource='user', filter_attribute='username') }}"

- name: Use a raw filter
  ansible.builtin.debug:
    msg: "{{ lookup('nutanix.ncp.ntnx_ext_id', resource='subnet', filter=\"name eq 'vlan-100'\") }}"
"""

RETURN = r"""
_raw:
  description:
    - ext_id value for lookup mode or list of ext_id values for query mode.
"""

import os

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

try:
    import requests
except ImportError as exc:
    REQUESTS_IMPORT_ERROR = exc
else:
    REQUESTS_IMPORT_ERROR = None


RESOURCE_CONFIG = {
    "cluster": {
        "path": "/api/clustermgmt/v4.0/config/clusters",
        "default_filter_attribute": "name",
        "items_key": "data",
    },
    "vm": {
        "path": "/api/vmm/v4.0/ahv/config/vms",
        "default_filter_attribute": "name",
        "items_key": "data",
    },
    "user": {
        "path": "/api/iam/v4.0/authn/users",
        "default_filter_attribute": "username",
        "items_key": "data",
    },
    "subnet": {
        "path": "/api/networking/v4.0/config/subnets",
        "default_filter_attribute": "name",
        "items_key": "data",
    },
}


class LookupModule(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        if REQUESTS_IMPORT_ERROR:
            raise AnsibleError("The python 'requests' library is required: %s" % REQUESTS_IMPORT_ERROR)

        resource = kwargs.get("resource")
        if not resource:
            raise AnsibleError("'resource' is required")

        resource = resource.lower()
        if resource not in RESOURCE_CONFIG:
            raise AnsibleError(
                "Unsupported resource '%s'. Supported values: %s"
                % (resource, ", ".join(sorted(RESOURCE_CONFIG.keys())))
            )

        raw_filter = kwargs.get("filter")
        if not terms and not raw_filter:
            raise AnsibleError("Provide one or more lookup terms or a raw 'filter'")

        host = kwargs.get("nutanix_host") or os.environ.get("NUTANIX_HOST")
        port = str(kwargs.get("nutanix_port") or os.environ.get("NUTANIX_PORT") or "9440")
        username = kwargs.get("nutanix_username") or os.environ.get("NUTANIX_USERNAME")
        password = kwargs.get("nutanix_password") or os.environ.get("NUTANIX_PASSWORD")
        api_key = kwargs.get("nutanix_api_key") or os.environ.get("NUTANIX_API_KEY")
        validate_certs = kwargs.get("validate_certs")
        if validate_certs is None:
            validate_certs = _env_bool(os.environ.get("VALIDATE_CERTS"), True)

        if not host:
            raise AnsibleError("'nutanix_host' is required")
        if not api_key and (not username or not password):
            raise AnsibleError(
                "Either 'nutanix_api_key' or both 'nutanix_username' and 'nutanix_password' are required"
            )

        session = requests.Session()
        session.verify = validate_certs
        session.headers.update({"Accept": "application/json"})
        if api_key:
            session.headers.update({"X-Nutanix-Api-Key": api_key})
        else:
            session.auth = (username, password)

        config = RESOURCE_CONFIG[resource]
        filter_attribute = kwargs.get("filter_attribute") or config["default_filter_attribute"]
        fail_on_multiple = kwargs.get("fail_on_multiple", True)
        fail_on_missing = kwargs.get("fail_on_missing", True)

        results = []
        if raw_filter:
            ext_ids = self._resolve_ext_ids(session, host, port, config, raw_filter)
            results.append(
                self._coerce_result(ext_ids, fail_on_multiple=fail_on_multiple, fail_on_missing=fail_on_missing)
            )
        else:
            for term in terms:
                odata_filter = "%s eq %s" % (filter_attribute, _quote_odata_value(term))
                ext_ids = self._resolve_ext_ids(session, host, port, config, odata_filter)
                results.append(
                    self._coerce_result(ext_ids, fail_on_multiple=fail_on_multiple, fail_on_missing=fail_on_missing)
                )

        return results

    def _resolve_ext_ids(self, session, host, port, config, filter_expression):
        url = "https://%s:%s%s" % (host, port, config["path"])
        response = session.get(url, params={"$filter": filter_expression}, timeout=30)
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise AnsibleError("Failed to resolve ext_id via %s: %s" % (url, exc))

        payload = response.json()
        items = payload.get(config["items_key"], [])
        ext_ids = []
        for item in items:
            ext_id = item.get("extId") or item.get("ext_id")
            if ext_id is not None:
                ext_ids.append(ext_id)
        return ext_ids

    def _coerce_result(self, ext_ids, fail_on_multiple=True, fail_on_missing=True):
        if not ext_ids:
            if fail_on_missing:
                raise AnsibleError("No matching resource found")
            return None
        if len(ext_ids) > 1:
            if fail_on_multiple:
                raise AnsibleError("Multiple matching resources found: %s" % ", ".join(ext_ids))
            return ext_ids
        return ext_ids[0]


def _quote_odata_value(value):
    return "'%s'" % str(value).replace("'", "''")


def _env_bool(value, default):
    if value is None:
        return default
    return str(value).strip().lower() not in ("0", "false", "no", "off")