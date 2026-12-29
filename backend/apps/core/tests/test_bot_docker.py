from __future__ import annotations

from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.bot_docker import _bot_network_candidates, _discover_app_network


LIST_NETWORKS = {
    "admin_net": {"Aliases": None, "DNSNames": None},
    "starpay_default": {"Aliases": None, "DNSNames": None},
}

INSPECT_NETWORKS = {
    "admin_net": {
        "Aliases": ["starpay-backend-1", "backend", "starpay-api"],
        "DNSNames": ["starpay-backend-1", "backend", "starpay-api"],
    },
    "starpay_default": {
        "Aliases": ["starpay-backend-1", "backend"],
        "DNSNames": ["starpay-backend-1", "backend"],
    },
}


class BotNetworkCandidateTests(SimpleTestCase):
    def test_skips_admin_net_even_when_backend_alias_is_present(self):
        self.assertEqual(
            _bot_network_candidates(INSPECT_NETWORKS),
            ["starpay_default"],
        )

    def test_list_payload_without_aliases_still_prefers_default_network(self):
        self.assertEqual(
            _bot_network_candidates(LIST_NETWORKS),
            ["starpay_default"],
        )

    def test_backend_alias_ranks_above_default_suffix(self):
        networks = {
            "legacy_default": {"Aliases": ["db"], "DNSNames": ["db"]},
            "starpay_apps": {"Aliases": ["backend"], "DNSNames": ["backend"]},
        }
        self.assertEqual(
            _bot_network_candidates(networks),
            ["starpay_apps", "legacy_default"],
        )

    def test_skips_web_proxy(self):
        networks = {
            "web-proxy": {"Aliases": ["backend"], "DNSNames": ["backend"]},
            "starpay_default": {"Aliases": None, "DNSNames": None},
        }
        self.assertEqual(_bot_network_candidates(networks), ["starpay_default"])


class DiscoverAppNetworkTests(SimpleTestCase):
    def test_inspects_container_when_list_api_omits_aliases(self):
        backend_id = "abc123def456"
        listed = [
            {
                "Id": backend_id,
                "Names": ["/starpay-backend-1"],
                "Labels": {"com.docker.compose.service": "backend"},
                "NetworkSettings": {"Networks": LIST_NETWORKS},
            }
        ]
        inspected = {"NetworkSettings": {"Networks": INSPECT_NETWORKS}}

        def fake_request(method, path, body=None, timeout=10.0):
            if path == "/containers/json":
                return 200, listed
            if path == f"/containers/{backend_id}/json":
                return 200, inspected
            return 404, {}

        with (
            patch("apps.core.bot_docker._request", side_effect=fake_request),
            patch("apps.core.bot_docker._self_container_id", return_value=backend_id),
        ):
            self.assertEqual(_discover_app_network(), "starpay_default")

    def test_ignores_foreign_backend_on_shared_host(self):
        listed = [
            {
                "Id": "storebox111",
                "Names": ["/storebox-backend-1"],
                "Labels": {
                    "com.docker.compose.service": "backend",
                    "com.docker.compose.project": "storebox",
                },
                "NetworkSettings": {
                    "Networks": {
                        "admin_net": {"Aliases": None, "DNSNames": None},
                        "storebox_default": {"Aliases": None, "DNSNames": None},
                    }
                },
            },
            {
                "Id": "starpay222",
                "Names": ["/starpay-backend-1"],
                "Labels": {
                    "com.docker.compose.service": "backend",
                    "com.docker.compose.project": "starpay",
                },
                "NetworkSettings": {"Networks": LIST_NETWORKS},
            },
        ]
        inspected = {
            "storebox111": {
                "NetworkSettings": {
                    "Networks": {
                        "admin_net": {"Aliases": ["backend"], "DNSNames": ["backend"]},
                        "storebox_default": {
                            "Aliases": ["backend"],
                            "DNSNames": ["backend"],
                        },
                    }
                }
            },
            "starpay222": {"NetworkSettings": {"Networks": INSPECT_NETWORKS}},
        }

        def fake_request(method, path, body=None, timeout=10.0):
            if path == "/containers/json":
                return 200, listed
            for cid, payload in inspected.items():
                if path == f"/containers/{cid}/json":
                    return 200, payload
            return 404, {}

        with (
            patch("apps.core.bot_docker._request", side_effect=fake_request),
            patch("apps.core.bot_docker._self_container_id", return_value=""),
        ):
            self.assertEqual(_discover_app_network(), "starpay_default")
