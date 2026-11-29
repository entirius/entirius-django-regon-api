# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""NIP and REGON checks of the lookup routes: digits only, after spaces and dashes are removed."""

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps

from django.http import HttpRequest, HttpResponse
from django_utils.api.exceptions import BadRequest


@dataclass(frozen=True)
class IdentifierRule:
    name: str
    lengths: tuple[int, ...]
    exception_code: int


NIP = IdentifierRule(name="NIP", lengths=(10,), exception_code=5001)
REGON = IdentifierRule(name="REGON", lengths=(9, 14), exception_code=5003)


def normalize_identifier(value: str, rule: IdentifierRule) -> str:
    """The identifier without spaces and dashes; ``BadRequest`` unless it is all digits of an allowed length."""
    number = value.replace(" ", "").replace("-", "")
    if number.isascii() and number.isdigit() and len(number) in rule.lengths:
        return number
    raise BadRequest(f"Invalid {rule.name}", rule.exception_code)


def validated_identifier(kwarg: str, rule: IdentifierRule) -> Callable:
    """Replaces the URL kwarg with its normalized value before the view (and its throttle) runs."""

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def _wrapped(request: HttpRequest, *args, **kwargs) -> HttpResponse:
            kwargs[kwarg] = normalize_identifier(kwargs[kwarg], rule)
            return view(request, *args, **kwargs)

        return _wrapped

    return decorator
