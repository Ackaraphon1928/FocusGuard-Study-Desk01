from http import HTTPStatus
from typing import Any, cast
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.dispute_evidence_request import DisputeEvidenceRequest
from ...models.http_validation_error import HTTPValidationError
from ...types import Response


def _get_kwargs(
    thing_id: str,
    evidence_id: str,
    *,
    body: DisputeEvidenceRequest,
) -> dict[str, Any]:
    headers: dict[str, Any] = {}

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v1/devices/{thing_id}/evidence/{evidence_id}/dispute".format(
            thing_id=quote(str(thing_id), safe=""),
            evidence_id=quote(str(evidence_id), safe=""),
        ),
    }

    _kwargs["json"] = body.to_dict()

    headers["Content-Type"] = "application/json"

    _kwargs["headers"] = headers
    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Any | HTTPValidationError | None:
    if response.status_code == 204:
        response_204 = cast(Any, None)
        return response_204

    if response.status_code == 422:
        response_422 = HTTPValidationError.from_dict(response.json())

        return response_422

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[Any | HTTPValidationError]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    thing_id: str,
    evidence_id: str,
    *,
    client: AuthenticatedClient | Client,
    body: DisputeEvidenceRequest,
) -> Response[Any | HTTPValidationError]:
    """Dispute Evidence

    Args:
        thing_id (str):
        evidence_id (str):
        body (DisputeEvidenceRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | HTTPValidationError]
    """

    kwargs = _get_kwargs(
        thing_id=thing_id,
        evidence_id=evidence_id,
        body=body,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    thing_id: str,
    evidence_id: str,
    *,
    client: AuthenticatedClient | Client,
    body: DisputeEvidenceRequest,
) -> Any | HTTPValidationError | None:
    """Dispute Evidence

    Args:
        thing_id (str):
        evidence_id (str):
        body (DisputeEvidenceRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | HTTPValidationError
    """

    return sync_detailed(
        thing_id=thing_id,
        evidence_id=evidence_id,
        client=client,
        body=body,
    ).parsed


async def asyncio_detailed(
    thing_id: str,
    evidence_id: str,
    *,
    client: AuthenticatedClient | Client,
    body: DisputeEvidenceRequest,
) -> Response[Any | HTTPValidationError]:
    """Dispute Evidence

    Args:
        thing_id (str):
        evidence_id (str):
        body (DisputeEvidenceRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[Any | HTTPValidationError]
    """

    kwargs = _get_kwargs(
        thing_id=thing_id,
        evidence_id=evidence_id,
        body=body,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    thing_id: str,
    evidence_id: str,
    *,
    client: AuthenticatedClient | Client,
    body: DisputeEvidenceRequest,
) -> Any | HTTPValidationError | None:
    """Dispute Evidence

    Args:
        thing_id (str):
        evidence_id (str):
        body (DisputeEvidenceRequest):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Any | HTTPValidationError
    """

    return (
        await asyncio_detailed(
            thing_id=thing_id,
            evidence_id=evidence_id,
            client=client,
            body=body,
        )
    ).parsed
