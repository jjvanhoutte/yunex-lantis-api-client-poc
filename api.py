from __future__ import annotations

import json
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


TOKEN_URL = (
    "https://sso-prod.yunextraffic-be.cloud/realms/external/"
    "protocol/openid-connect/token"
)
COUNTING_URL = "https://verkeerstellingenlantis.yunextraffic-be.cloud/v1/counting"
CLIENT_ID = "lantis-api-consumer"
USER_AGENT = "verkeerstellingen-yunex/0.1.0"
REQUEST_TIMEOUT_SECONDS = 60


class YunexAPIError(RuntimeError):
    """Raised when authentication or a Yunex API request fails."""


def _request_bytes(request: Request, operation: str) -> bytes:
    try:
        with urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.read()
    except HTTPError as error:
        raise YunexAPIError(
            f"{operation} mislukt met HTTP-status {error.code}."
        ) from error
    except URLError as error:
        raise YunexAPIError(f"{operation} mislukt: {error.reason}") from error


def get_access_token(client_secret: str, client_id: str = CLIENT_ID) -> str:
    if not client_secret.strip():
        raise ValueError("Vul het Yunex-clientgeheim in.")
    if not client_id.strip():
        raise ValueError("Vul de Yunex API client-ID in.")

    body = urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id.strip(),
            "client_secret": client_secret,
        }
    ).encode("utf-8")
    request = Request(
        TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    response_body = _request_bytes(request, "Yunex-authenticatie")
    try:
        response = json.loads(response_body)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise YunexAPIError("Yunex-authenticatie gaf ongeldige JSON terug.") from error

    access_token = response.get("access_token") if isinstance(response, dict) else None
    if not isinstance(access_token, str) or not access_token:
        raise YunexAPIError(
            "Het antwoord van Yunex-authenticatie bevat geen toegangstoken."
        )
    return access_token


def _utc_isoformat(value: datetime, parameter: str) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{parameter} moet een tijdzone bevatten.")
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def download_counts(
    *,
    client_secret: str,
    start: datetime,
    end: datetime,
    device_id: str | None = None,
    client_id: str = CLIENT_ID,
) -> bytes:
    """Fetch raw Yunex CSV bytes for a UTC-normalized time range."""
    start_value = _utc_isoformat(start, "Begintijd")
    end_value = _utc_isoformat(end, "Eindtijd")
    if start_value >= end_value:
        raise ValueError("De einddatum en -tijd moeten na de begintijd liggen.")

    token = get_access_token(client_secret, client_id)
    parameters = {"from": start_value, "to": end_value}
    if device_id and device_id.strip():
        parameters["deviceId"] = device_id.strip()
    request = Request(
        f"{COUNTING_URL}?{urlencode(parameters)}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "text/csv",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    return _request_bytes(request, "Yunex-tellingenaanvraag")
