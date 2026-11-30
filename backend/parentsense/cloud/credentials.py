"""Temporary device credentials and SigV4 authentication for the generated client."""

from __future__ import annotations

import os
import re
import ssl
from collections.abc import AsyncGenerator, Callable, Generator
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import cast
from urllib.parse import quote

import httpx
from anyio import to_thread
from botocore.auth import SigV4Auth as BotocoreSigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from .device_client import AuthenticatedClient

_REFRESH_BUFFER = timedelta(minutes=5)


class _TemporaryCredentials(BaseModel):
    model_config = ConfigDict(strict=True)
    access_key: str = Field(alias="accessKeyId", min_length=1, repr=False)
    secret_key: str = Field(alias="secretAccessKey", min_length=1, repr=False)
    token: str = Field(alias="sessionToken", min_length=1, repr=False)
    expiration: AwareDatetime


class _CredentialResponse(BaseModel):
    credentials: _TemporaryCredentials


class IotCredentials:
    def __init__(
        self, endpoint: str, role_alias: str, thing_id: str, cert_dir: Path,
        *, transport: httpx.MockTransport | None = None,
    ) -> None:
        if not re.fullmatch(r"[A-Za-z0-9.-]+", endpoint):
            raise ValueError("The IoT credentials endpoint must be a hostname")
        if not re.fullmatch(r"[A-Za-z0-9_=,@-]{1,128}", role_alias):
            raise ValueError("Invalid IoT role alias")
        self._url = f"https://{endpoint}/role-aliases/{quote(role_alias, safe='')}/credentials"
        self._thing_id = thing_id
        self._cert_dir = cert_dir
        self._transport = transport
        self._lock = Lock()
        self._cached: tuple[Credentials, datetime] | None = None

    def get(self, now: datetime) -> Credentials:
        with self._lock:
            cached = self._cached
            if cached is not None and now < cached[1] - _REFRESH_BUFFER:
                return cached[0]

            verify: bool | ssl.SSLContext = True
            if self._transport is None:
                verify = ssl.create_default_context(cafile=str(self._cert_dir / "AmazonRootCA1.pem"))
                verify.load_cert_chain(
                    str(self._cert_dir / "certificate.pem.crt"),
                    str(self._cert_dir / "private.pem.key"),
                )
            with httpx.Client(verify=verify, transport=self._transport, trust_env=False) as client:
                response = client.get(self._url, headers={"x-amzn-iot-thingname": self._thing_id})
                response.raise_for_status()
            try:
                fresh = _CredentialResponse.model_validate_json(response.content).credentials
            except ValidationError:
                raise ValueError("Invalid IoT credential response") from None
            if fresh.expiration <= now:
                raise ValueError("IoT credential response already expired")
            credentials = Credentials(fresh.access_key, fresh.secret_key, fresh.token)
            self._cached = credentials, fresh.expiration
            return credentials


class SigV4Auth(httpx.Auth):
    def __init__(
        self, creds: IotCredentials, region: str, *, now: Callable[[], datetime] | None = None,
    ) -> None:
        if now is None:
            from ..runtime import ParentSenseRuntime

            now = ParentSenseRuntime.now
        self._creds = creds
        self._region = region
        self._now = now

    def _sign(self, request: httpx.Request) -> None:
        if request.url.scheme != "https":
            raise ValueError("Device API requests require HTTPS")
        aws_request = AWSRequest(
            method=request.method, url=str(request.url),
            headers=dict(request.headers), data=request.content,
        )
        signer = BotocoreSigV4Auth(self._creds.get(self._now()), "execute-api", self._region)
        signer.add_auth(aws_request)
        for name in ("Authorization", "X-Amz-Date", "X-Amz-Security-Token"):
            request.headers[name] = cast(str, aws_request.headers[name])

    def sync_auth_flow(self, request: httpx.Request) -> Generator[httpx.Request, httpx.Response, None]:
        request.read()
        self._sign(request)
        yield request

    async def async_auth_flow(self, request: httpx.Request) -> AsyncGenerator[httpx.Request, httpx.Response]:
        await request.aread()
        await to_thread.run_sync(self._sign, request)
        yield request


def device_api(
    base_url: str, creds: IotCredentials, *, region: str | None = None,
    now: Callable[[], datetime] | None = None, transport: httpx.MockTransport | None = None,
) -> AuthenticatedClient:
    region = region or os.getenv("AWS_REGION") or os.getenv("AWS_DEFAULT_REGION") or "us-east-1"
    # The generated client installs an empty auth header, which SigV4 replaces before sending.
    return AuthenticatedClient(
        base_url=base_url, token="", prefix="", timeout=httpx.Timeout(10),
        httpx_args={"auth": SigV4Auth(creds, region, now=now), "transport": transport, "trust_env": False},
        raise_on_unexpected_status=True,
    )
