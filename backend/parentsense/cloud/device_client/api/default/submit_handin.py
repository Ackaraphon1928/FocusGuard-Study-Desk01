from http import HTTPStatus
from typing import Any
from urllib.parse import quote

import httpx

from ... import errors
from ...client import AuthenticatedClient, Client
from ...models.http_validation_error import HTTPValidationError
from ...models.submit_handin_response import SubmitHandinResponse
from ...types import Response


def _get_kwargs(
    thing_id: str,
    handin_id: str,
) -> dict[str, Any]:

    _kwargs: dict[str, Any] = {
        "method": "post",
        "url": "/v1/devices/{thing_id}/handins/{handin_id}/submit".format(
            thing_id=quote(str(thing_id), safe=""),
            handin_id=quote(str(handin_id), safe=""),
        ),
    }

    return _kwargs


def _parse_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> HTTPValidationError | SubmitHandinResponse | None:
    if response.status_code == 202:
        response_202 = SubmitHandinResponse.from_dict(response.json())

        return response_202

    if response.status_code == 422:
        response_422 = HTTPValidationError.from_dict(response.json())

        return response_422

    if client.raise_on_unexpected_status:
        raise errors.UnexpectedStatus(response.status_code, response.content)
    else:
        return None


def _build_response(
    *, client: AuthenticatedClient | Client, response: httpx.Response
) -> Response[HTTPValidationError | SubmitHandinResponse]:
    return Response(
        status_code=HTTPStatus(response.status_code),
        content=response.content,
        headers=response.headers,
        parsed=_parse_response(client=client, response=response),
    )


def sync_detailed(
    thing_id: str,
    handin_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Response[HTTPValidationError | SubmitHandinResponse]:
    """Submit Handin

    Args:
        thing_id (str):
        handin_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[HTTPValidationError | SubmitHandinResponse]
    """

    kwargs = _get_kwargs(
        thing_id=thing_id,
        handin_id=handin_id,
    )

    response = client.get_httpx_client().request(
        **kwargs,
    )

    return _build_response(client=client, response=response)


def sync(
    thing_id: str,
    handin_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> HTTPValidationError | SubmitHandinResponse | None:
    """Submit Handin

    Args:
        thing_id (str):
        handin_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        HTTPValidationError | SubmitHandinResponse
    """

    return sync_detailed(
        thing_id=thing_id,
        handin_id=handin_id,
        client=client,
    ).parsed


async def asyncio_detailed(
    thing_id: str,
    handin_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> Response[HTTPValidationError | SubmitHandinResponse]:
    """Submit Handin

    Args:
        thing_id (str):
        handin_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        Response[HTTPValidationError | SubmitHandinResponse]
    """

    kwargs = _get_kwargs(
        thing_id=thing_id,
        handin_id=handin_id,
    )

    response = await client.get_async_httpx_client().request(**kwargs)

    return _build_response(client=client, response=response)


async def asyncio(
    thing_id: str,
    handin_id: str,
    *,
    client: AuthenticatedClient | Client,
) -> HTTPValidationError | SubmitHandinResponse | None:
    """Submit Handin

    Args:
        thing_id (str):
        handin_id (str):

    Raises:
        errors.UnexpectedStatus: If the server returns an undocumented status code and Client.raise_on_unexpected_status is True.
        httpx.TimeoutException: If the request takes longer than Client.timeout.

    Returns:
        HTTPValidationError | SubmitHandinResponse
    """

    return (
        await asyncio_detailed(
            thing_id=thing_id,
            handin_id=handin_id,
            client=client,
        )
    ).parsed
