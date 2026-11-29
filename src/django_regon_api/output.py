# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

from typing import Any

from django.core.cache import cache
from gov_rejestr_wl_sdk.services.client import GovRejestrWL
from process_logger import ProcessLogger

from django_regon_api import settings
from django_regon_api.settings import GOV_REJESTR_WL_USE_PROD_ENVIRONMENT

logger = ProcessLogger("django_regon_api.output")


def get_cache_key(nip: str, prefix: str = None) -> str:
    return f"{prefix}:{nip}"


# Cache prefixes of the VAT registry lookups; "nip" is the key get_nip_from_gov has always used.
_GOV_CACHE_PREFIXES = {"nip": "django_regon_api_gus_gov", "regon": "django_regon_api_gus_gov_regon"}


# used by
# django_regon_api.views.api.gov, get_nip_from_gov
def search_gov_registry(kind: str, number: str, raw: bool = False) -> dict[str, Any]:
    """
    Look up ``number`` in the VAT registry (wl-api.mf.gov.pl) by ``kind`` ("nip" or "regon"), through the cache.

    :param raw: the registry's own ``subject`` instead of the transformed shape; cached under its own key.
    :raises Exception: whatever the SDK raises when the registry has no data or does not answer.
    """
    cache_key = get_cache_key(number, _GOV_CACHE_PREFIXES[kind] + ("_raw" if raw else ""))
    if cached_data := cache.get(cache_key):
        return cached_data

    client = GovRejestrWL(use_prod_environment=GOV_REJESTR_WL_USE_PROD_ENVIRONMENT)
    search = client.search_by_nip if kind == "nip" else client.search_by_regon
    result = search(number, return_transformed=not raw)

    cache.set(cache_key, result, settings.GET_GOV_DATA_CACHE_TIMEOUT)
    return result


# used by
# django_vat_validator
def get_nip_from_gov(nip: str) -> tuple[Any, dict[str, Any] | None]:
    """
    Check if the provided NIP is a valid VAT payer using GUS GOV API (wl-api.mf.gov.pl).

    This API only returns data for active VAT payers.
    Personal NIPs that are not VAT registered will return null.

    :param nip: The NIP to validate.
    :return: Tuple (is_valid, data) - True if NIP is VAT registered, False otherwise.
    """

    if len(nip) > 2 and nip[:2].isalpha():
        nip = nip[2:]
    try:
        return True, search_gov_registry("nip", nip)
    except Exception as e:
        logger.exception(e)
        return False, None


# used by
# django_vat_validator
def get_nip_from_regon_api(nip: str) -> tuple[bool, dict[str, Any] | None]:
    """
    Check if the provided NIP exists in REGON database (api.stat.gov.pl).

    This API returns data for ALL registered entities including:
    - Active VAT payers
    - Personal NIPs (not VAT registered)
    - Inactive entities

    This is the proper way to validate if a NIP exists and get entity data,
    regardless of VAT registration status.

    :param nip: The NIP to validate (without country prefix).
    :return: Tuple (is_valid, data) - True if NIP exists in REGON, False otherwise.
    """
    if len(nip) > 2 and nip[:2].isalpha():
        nip = nip[2:]

    try:
        from django_regon_api.services.regon_client import RegonApiClient

        cache_key = get_cache_key(nip, "django_regon_api_regon")
        cached_data = cache.get(cache_key)
        if cached_data:
            return True, cached_data

        client = RegonApiClient()
        result = client.search_by_nip(nip, return_transformed=True)
        if result:
            cache.set(cache_key, result, settings.GET_REGON_DATA_CACHE_TIMEOUT)
            return True, result
        else:
            return False, None

    except Exception as e:
        logger.exception(e)
        return False, None
