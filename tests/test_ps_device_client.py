import asyncio
import json
import ssl
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.parentsense.cloud.credentials import IotCredentials, SigV4Auth, device_api
from backend.parentsense.cloud.device_client import AuthenticatedClient
from backend.parentsense.cloud.device_client.api.default import create_evidence
from backend.parentsense.cloud.device_client.models import CreateEvidenceRequest, EvidenceKind

NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
CERT_DIR = Path("/unused/test-certs")
API_URL = "https://device-api.example.test"
REGION = "ap-southeast-1"


class DeviceClientTest(unittest.TestCase):
    def setUp(self) -> None:
        self.now = NOW
        self.fetches = 0
        self.requests: list[httpx.Request] = []
        self.credentials = IotCredentials(
            "credentials.example.test", "desk-role", "desk001", CERT_DIR,
            transport=httpx.MockTransport(self.credentials_response),
        )

    def credentials_response(self, request: httpx.Request) -> httpx.Response:
        self.assertEqual(request.method, "GET")
        self.assertEqual(str(request.url), "https://credentials.example.test/role-aliases/desk-role/credentials")
        self.assertEqual(request.headers["x-amzn-iot-thingname"], "desk001")
        self.fetches += 1
        return httpx.Response(200, json={
            "credentials": {
                "accessKeyId": "example-key",
                "secretAccessKey": "example-secret",
                "sessionToken": f"example-token-{self.fetches}",
                "expiration": (self.now + timedelta(minutes=15)).isoformat(),
            },
        })

    def test_reuses_credentials_and_refreshes_at_five_minute_boundary(self) -> None:
        original = self.credentials.get(self.now)
        self.now += timedelta(minutes=9, seconds=59)
        self.assertIs(self.credentials.get(self.now), original)
        self.assertEqual(self.fetches, 1)
        self.now += timedelta(seconds=1)
        refreshed = self.credentials.get(self.now)
        self.assertEqual(refreshed.token, "example-token-2")
        self.assertEqual(self.fetches, 2)
        self.assertIs(self.credentials.get(self.now), refreshed)

    def test_default_transport_loads_the_ca_and_device_certificate(self) -> None:
        credentials = IotCredentials("credentials.example.test", "desk-role", "desk001", CERT_DIR)
        with (
            patch.object(ssl, "create_default_context", autospec=True) as create_context,
            patch.object(httpx, "Client", autospec=True) as create_client,
        ):
            context = create_context.return_value
            request = httpx.Request(
                "GET", "https://credentials.example.test/role-aliases/desk-role/credentials",
                headers={"x-amzn-iot-thingname": "desk001"},
            )
            response = self.credentials_response(request)
            response.request = request
            create_client.return_value.__enter__.return_value.get.return_value = response
            credentials.get(NOW)
        create_context.assert_called_once_with(cafile=str(CERT_DIR / "AmazonRootCA1.pem"))
        context.load_cert_chain.assert_called_once_with(
            str(CERT_DIR / "certificate.pem.crt"), str(CERT_DIR / "private.pem.key"),
        )
        self.assertIs(create_client.call_args.kwargs["verify"], context)

    def test_expired_provider_response_is_not_cached(self) -> None:
        self.now = NOW - timedelta(minutes=16)
        with self.assertRaisesRegex(ValueError, "already expired"):
            self.credentials.get(NOW)
        self.now = NOW
        self.assertEqual(self.credentials.get(self.now).token, "example-token-2")

    def record_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json={"put_url": "https://uploads.example.test/photo", "max_bytes": 1024})

    def assert_signed(self, request: httpx.Request) -> None:
        authorization = request.headers["Authorization"]
        self.assertTrue(authorization.startswith("AWS4-HMAC-SHA256 Credential=example-key/"))
        self.assertIn(f"/{REGION}/execute-api/aws4_request", authorization)
        self.assertEqual(request.headers["x-amz-security-token"], "example-token-1")
        self.assertIn("x-amz-date", request.headers)

    def test_sigv4_signs_httpx_headers_in_configured_region(self) -> None:
        with httpx.Client(
            auth=SigV4Auth(self.credentials, REGION, now=lambda: self.now),
            transport=httpx.MockTransport(self.record_request),
        ) as client:
            client.post(API_URL, json={"value": 1})
        self.assert_signed(self.requests[0])

    def test_sigv4_refuses_cleartext_before_fetching_credentials(self) -> None:
        with httpx.Client(
            auth=SigV4Auth(self.credentials, REGION, now=lambda: self.now),
            transport=httpx.MockTransport(self.record_request),
        ) as client:
            with self.assertRaisesRegex(ValueError, "require HTTPS"):
                client.post("http://device-api.example.test", json={})
        self.assertEqual(self.fetches, 0)
        self.assertEqual(self.requests, [])

    def make_client(self) -> AuthenticatedClient:
        return device_api(
            API_URL, self.credentials, region=REGION, now=lambda: self.now,
            transport=httpx.MockTransport(self.record_request),
        )

    def evidence(self) -> CreateEvidenceRequest:
        return CreateEvidenceRequest(
            evidence_id="ev-1", assignment_id="a-1", kind=EvidenceKind.POSTURE,
            label="SLOUCH", at=NOW, bytes_=512,
        )

    def test_generated_create_evidence_posts_and_decodes_the_response(self) -> None:
        with self.make_client() as client:
            response = create_evidence.sync("desk001", client=client, body=self.evidence())
        request, = self.requests
        self.assertEqual((request.method, request.url.path), ("POST", "/v1/devices/desk001/evidence"))
        self.assertEqual(json.loads(request.content), self.evidence().to_dict())
        self.assert_signed(request)
        self.assertIsNotNone(response)
        self.assertEqual(response.put_url, "https://uploads.example.test/photo")
        self.assertEqual(response.max_bytes, 1024)

    def test_generated_async_client_signs_the_same_request(self) -> None:
        async def call() -> None:
            async with self.make_client() as client:
                response = await create_evidence.asyncio("desk001", client=client, body=self.evidence())
            self.assertIsNotNone(response)

        asyncio.run(call())
        self.assert_signed(self.requests[0])
