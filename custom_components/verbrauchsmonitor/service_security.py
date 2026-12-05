"""Permission helpers for integration service actions."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from homeassistant.core import ServiceCall, SupportsResponse
from homeassistant.exceptions import Unauthorized, UnknownUser


async def async_admin_service_handler(
    hass: Any,
    handler: Callable[[ServiceCall], Awaitable[Any] | Any],
    call: ServiceCall,
) -> Any:
    """Run a service handler only for an authenticated Home Assistant admin.

    Calls without a user ID are internal/system calls. This intentionally
    matches Home Assistant's async_register_admin_service behavior.
    """
    if call.context.user_id:
        user = await hass.auth.async_get_user(call.context.user_id)
        if user is None:
            raise UnknownUser(context=call.context)
        if not user.is_admin:
            raise Unauthorized(context=call.context)

    result = handler(call)
    if hasattr(result, "__await__"):
        return await result
    return result


def async_register_admin_service(
    hass: Any,
    domain: str,
    service: str,
    handler: Callable[[ServiceCall], Awaitable[Any] | Any],
    *,
    schema: Any = None,
    supports_response: SupportsResponse = SupportsResponse.NONE,
) -> None:
    """Register an admin-only service, including response-capable services.

    Home Assistant's async_register_admin_service helper currently does not
    expose the supports_response parameter. Registering through this wrapper
    preserves that feature while applying the same admin authorization check.
    """
    hass.services.async_register(
        domain,
        service,
        partial(async_admin_service_handler, hass, handler),
        schema=schema,
        supports_response=supports_response,
    )
