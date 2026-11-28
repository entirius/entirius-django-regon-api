# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

import logging

from django_utils.api.decorators import api_view, parse_parameters, require_http_method
from django_utils.api.exceptions import BadRequest
from django_utils.api.responses import Response

from django_regon_api.dto.regon_params import RegonParams
from django_regon_api.identifiers import NIP, REGON, IdentifierRule, validated_identifier
from django_regon_api.output import search_gov_registry
from django_regon_api.throttling import RegonLookupThrottle, throttled

logger = logging.getLogger("debug")


@api_view
@parse_parameters(RegonParams.Schema())
@require_http_method("GET")
@validated_identifier("nip", NIP)
@throttled(RegonLookupThrottle)
def search_by_nip(request, params: RegonParams, nip: str, *args, **kwargs) -> Response:
    return _search(NIP, nip, raw=bool(params.raw_gus_data))


@api_view
@parse_parameters(RegonParams.Schema())
@require_http_method("GET")
@validated_identifier("regon", REGON)
@throttled(RegonLookupThrottle)
def search_by_regon(request, params: RegonParams, regon: str, *args, **kwargs) -> Response:
    return _search(REGON, regon, raw=bool(params.raw_gus_data))


def _search(rule: IdentifierRule, number: str, raw: bool) -> Response:
    try:
        return Response(search_gov_registry(rule.name.lower(), number, raw=raw))
    except Exception as e:
        logger.exception(e, extra={"code": rule.exception_code})
        raise BadRequest("No data found", rule.exception_code) from e
