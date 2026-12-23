"""Authenticated database export endpoint."""
from __future__ import annotations

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from .backup_gate import async_database_job



class DatabaseExportView(HomeAssistantView):
    """Serve the database export only to authenticated Home Assistant admins."""

    url = "/api/verbrauchsmonitor/database/export"
    name = "api:verbrauchsmonitor:database_export"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        """Create and return a fresh private export."""
        user = request["hass_user"]
        if not user.is_admin:
            raise web.HTTPForbidden()
        hass: HomeAssistant = request.app["hass"]
        from .database import export_database_payload
        filename = "verbrauchsmonitor-datenbank.json"
        payload = await async_database_job(hass, export_database_payload, hass)
        return web.Response(
            text=payload,
            content_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"},
        )


class SettlementPdfView(HomeAssistantView):
    """Serve a frozen settlement as a PDF to authenticated administrators."""

    url = "/api/verbrauchsmonitor/settlement/{settlement_id}/{language}"
    name = "api:verbrauchsmonitor:settlement_pdf"
    requires_auth = True

    async def get(self, request: web.Request, settlement_id: str, language: str) -> web.Response:
        """Generate the PDF solely from the stored settlement result."""
        from .database import load_settlement
        from .settlement_document import settlement_document_pdf
        from .settlement_report import settlement_report_lines
        from .settlement_directions import document_directions, directional_document

        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        if language not in {"de", "en"}:
            raise web.HTTPNotFound()
        hass: HomeAssistant = request.app["hass"]
        archive = await async_database_job(hass, load_settlement, hass, settlement_id)
        if not archive or not archive.get("result_snapshot"):
            raise web.HTTPNotFound()
        mode = request.query.get("mode", "download")
        directions = document_directions(archive)
        separate = len(directions) == 2 and archive.get("billing_policy_version", 1) >= 2
        direction = request.query.get("direction")
        if direction is not None and direction not in directions:
            raise web.HTTPNotFound()
        if separate and direction is None:
            direction = directions[0]
        if direction:
            archive = directional_document(archive, direction)
        if mode == "preview":
            from datetime import timedelta
            from html import escape
            from urllib.parse import parse_qsl, urlsplit

            from homeassistant.components.http.auth import async_sign_path

            download = async_sign_path(hass, request.path + (f"?direction={direction}" if direction else ""), timedelta(minutes=30))
            switch = ""
            if separate:
                labels = {"consumption": "Verbrauch" if language == "de" else "Consumption", "feed_in": "Einspeisung" if language == "de" else "Feed-in"}
                switch = "<nav>" + " ".join(
                    f'<a href="{escape(async_sign_path(hass, request.path + f"?mode=preview&direction={d}", timedelta(minutes=30)))}"' + (' aria-current="page"' if d == direction else '') + f'>{labels[d]}</a>'
                    for d in directions) + "</nav>"
            download_url = urlsplit(download)
            download_fields = "".join(
                f'<input type="hidden" name="{escape(name)}" value="{escape(value)}">'
                for name, value in parse_qsl(download_url.query)
            )
            report_text = escape("\n".join(settlement_report_lines(archive, language == "de")))
            title = "Abrechnung öffnen" if language == "de" else "Open settlement"
            save = "Abrechnung speichern" if language == "de" else "Save settlement"
            return web.Response(
                text=f"""<!doctype html>
<html lang="{language}">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ margin: 0; min-height: 100dvh; display: flex; flex-direction: column; font: 1rem system-ui; }}
form {{ padding: .75rem; background: #eef4f7; }}
button {{ font: inherit; padding: .65rem 1rem; color: white; background: #1565c0;
          border: 0; border-radius: .4rem; cursor: pointer; }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; padding: 1rem; }}
</style>
{switch}
<form method="get" action="{escape(download_url.path)}">
{download_fields}
<button type="submit">{save}</button>
</form>
<pre>{report_text}</pre>
</html>""",
                content_type="text/html",
                headers={"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"},
            )
        if mode not in {"inline", "download"}:
            raise web.HTTPNotFound()
        disposition = "inline" if mode == "inline" else "attachment"
        number = archive.get("settlement_number")
        filename = f"VerbrauchsMonitor-{number}.pdf" if number else "VerbrauchsMonitor-Abrechnung.pdf"
        payload = await hass.async_add_executor_job(settlement_document_pdf, archive, language == "de")
        return web.Response(
            body=payload, content_type="application/pdf",
            headers={
                "Content-Disposition": f'{disposition}; filename="{filename}"',
                "Cache-Control": "private, no-store",
                **({"X-VM-Settlement-Directions": ",".join(directions), "X-VM-Settlement-Direction": direction} if separate else {}),
            },
        )


class BillingPeriodPreviewView(HomeAssistantView):
    """Read-only calendar preview for the integration's authorized forms."""

    url = "/api/verbrauchsmonitor/billing-period/remaining"
    name = "api:verbrauchsmonitor:billing_period_remaining"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        if not request["hass_user"].is_admin:
            raise web.HTTPForbidden()
        from .settlement import months_in_explicit_period
        try:
            payload = await request.json()
            if not isinstance(payload, dict) or set(payload) != {"start", "end"}:
                raise ValueError("Invalid period preview")
            start, end = payload["start"], payload["end"]
            if not isinstance(start, str) or not isinstance(end, str) or len(start) != 10 or len(end) != 10:
                raise ValueError("Invalid dates")
            result = months_in_explicit_period(start, end)
        except (ValueError, TypeError, OverflowError):
            result = None
        return web.json_response({"months": result}, headers={"Cache-Control": "private, no-store"})
