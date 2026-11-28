# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""The lookup routes: identifier check, per-address throttle, cache. The VAT registry SDK is mocked."""

from unittest.mock import patch

import pytest
from django.test import Client

from django_regon_api.output import get_nip_from_gov
from django_regon_api.throttling import RegonLookupThrottle

COMPANY = {"Nip": "1234567890", "Nazwa": "Firma", "Regon": "123456789"}


@pytest.fixture
def registry():
    with patch("django_regon_api.output.GovRejestrWL") as client_class:
        client = client_class.return_value
        client.search_by_nip.return_value = COMPANY
        client.search_by_regon.return_value = COMPANY
        yield client


def _get(path: str, ip: str = "10.0.0.1", headers: dict[str, str] | None = None, **params):
    return Client().get(f"/api/regon/v1/{path}", data=params, REMOTE_ADDR=ip, **(headers or {}))


class TestIdentifierCheck:
    @pytest.mark.parametrize("nip", ["123456789", "12345678901", "12345abcde", "PL1234567890", "１２３４５６７８９０"])
    def test_invalid_nip_is_400_without_a_registry_call(self, registry, nip):
        response = _get(f"nip/{nip}/")

        assert response.status_code == 400
        assert response.json()["data"] == "Invalid NIP"
        registry.search_by_nip.assert_not_called()

    @pytest.mark.parametrize("regon", ["12345678", "1234567890", "1234567890123", "12345678x"])
    def test_invalid_regon_is_400_without_a_registry_call(self, registry, regon):
        response = _get(f"regon/{regon}/")

        assert response.status_code == 400
        assert response.json()["data"] == "Invalid REGON"
        registry.search_by_regon.assert_not_called()

    def test_spaces_and_dashes_are_removed_before_the_lookup(self, registry):
        response = _get("nip/123-456-78 90/")

        assert response.status_code == 200
        registry.search_by_nip.assert_called_once_with("1234567890", return_transformed=True)

    @pytest.mark.parametrize("regon", ["123456789", "12345678901234"])
    def test_regon_of_9_or_14_digits_is_looked_up(self, registry, regon):
        response = _get(f"regon/{regon}/")

        assert response.status_code == 200
        registry.search_by_regon.assert_called_once_with(regon, return_transformed=True)

    def test_invalid_identifier_does_not_spend_the_throttle(self, registry, rates):
        rates(regon_lookup_ip="1/hour")
        _get("nip/123/")

        assert _get("nip/1234567890/").status_code == 200


class TestResponse:
    def test_first_lookup_returns_the_registry_answer(self, registry):
        response = _get("nip/1234567890/")

        assert response.status_code == 200
        assert response.json()["data"] == COMPANY
        assert response.json()["meta"]["status"] == "OK"

    def test_raw_gus_data_asks_for_the_untransformed_answer(self, registry):
        _get("regon/123456789/", raw_gus_data="true")

        registry.search_by_regon.assert_called_once_with("123456789", return_transformed=False)

    def test_registry_error_is_the_no_data_400(self, registry):
        registry.search_by_nip.side_effect = ValueError("No data found")

        response = _get("nip/1234567890/")

        assert response.status_code == 400
        assert response.json()["data"] == "No data found"


class TestCache:
    def test_repeated_identifier_is_served_from_the_cache(self, registry):
        first = _get("nip/1234567890/")
        second = _get("nip/1234567890/", ip="10.0.0.2")

        assert first.json()["data"] == second.json()["data"] == COMPANY
        registry.search_by_nip.assert_called_once()

    def test_raw_and_transformed_answers_are_cached_apart(self, registry):
        _get("regon/123456789/")
        _get("regon/123456789/", raw_gus_data="true")

        assert registry.search_by_regon.call_count == 2

    def test_failed_lookup_is_not_cached(self, registry):
        registry.search_by_nip.side_effect = [ValueError("No data found"), COMPANY]

        assert _get("nip/1234567890/").status_code == 400
        assert _get("nip/1234567890/").status_code == 200

    def test_get_nip_from_gov_shares_the_route_cache(self, registry):
        _get("nip/1234567890/")

        assert get_nip_from_gov("PL1234567890") == (True, COMPANY)
        registry.search_by_nip.assert_called_once()

    def test_get_nip_from_gov_reports_a_failure_as_false(self, registry):
        registry.search_by_nip.side_effect = ValueError("No data found")

        assert get_nip_from_gov("1234567890") == (False, None)


class TestThrottle:
    def test_address_is_refused_after_the_limit(self, registry, rates):
        rates(regon_lookup_ip="2/hour")

        statuses = [_get(path).status_code for path in ("nip/1234567890/", "regon/123456789/", "nip/1234567890/")]
        other_address = _get("nip/1234567890/", ip="10.0.0.2").status_code

        assert statuses == [200, 200, 429]
        assert other_address == 200

    def test_visitors_behind_a_trusted_storefront_have_their_own_buckets(self, registry, rates, settings):
        settings.CLIENT_IP_TRUSTED_PROXIES = ["10.9.9.9"]
        rates(regon_lookup_ip="1/hour")

        def visitor(address: str) -> int:
            return _get("nip/1234567890/", ip="10.9.9.9", headers={"HTTP_X_CLIENT_IP": address}).status_code

        assert [visitor("1.1.1.1"), visitor("2.2.2.2"), visitor("1.1.1.1")] == [200, 200, 429]

    def test_429_carries_retry_after_and_skips_the_registry(self, registry, rates):
        rates(regon_lookup_ip="1/hour")
        _get("nip/1234567890/")

        response = _get("nip/9876543210/")

        assert response.status_code == 429
        assert response["Retry-After"].isdigit()
        assert response.json()["meta"]["status"] == "THROTTLED"
        registry.search_by_nip.assert_called_once()

    def test_unconfigured_scope_uses_the_fallback_rate(self, rates):
        rates()

        assert RegonLookupThrottle().rate == "30/hour"

    @pytest.mark.parametrize("bad", [None, "", "banana", "5/", "x/hour", "5/banana", 5])
    def test_malformed_rate_falls_back_to_the_class_rate(self, rates, bad):
        rates(regon_lookup_ip=bad)

        throttle = RegonLookupThrottle()

        assert throttle.rate == "30/hour"
        assert throttle.num_requests == 30

    def test_configured_rate_wins(self, rates):
        rates(regon_lookup_ip="7/min")

        assert RegonLookupThrottle().num_requests == 7
