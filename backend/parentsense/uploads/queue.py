"""Private on-disk media and a retry journal for the upload worker."""

from __future__ import annotations

import logging
import os
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory, mkstemp
from threading import RLock
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from parentsense_contracts.assignment import HandinMethod
from parentsense_contracts.evidence import EvidencePhoto
from parentsense_contracts.handin import HandinVerdict

from ..cloud.device_client import AuthenticatedClient
from ..cloud.device_client.api.default import create_evidence, create_handin, dispute_evidence, submit_handin
from ..cloud.device_client.errors import UnexpectedStatus
from ..cloud.device_client.models import (
    CreateHandinRequest,
    CreateHandinResponse,
    CreateEvidenceRequest,
    CreateEvidenceResponse,
    DisputeEvidenceRequest,
    EvidenceKind as CloudEvidenceKind,
    HandinFile,
    HandinMethod as CloudHandinMethod,
    SubmitHandinResponse,
)
from ..views import HandinView

_log = logging.getLogger(__name__)
_REF = re.compile(r"[A-Za-z0-9_-]{1,128}")
_ERROR = "Couldn't upload. Retrying."
_EVIDENCE_PREFIX = "ev-"
_UPLOAD_ERRORS = (httpx.HTTPError, httpx.InvalidURL, OSError, UnexpectedStatus, ValueError, KeyError)


class UploadItem(BaseModel):
    kind: Literal["handin"] = "handin"
    view: HandinView
    attempt: int = Field(ge=1)
    sizes: tuple[int, ...]
    sent: int = Field(default=0, ge=0)
    cloud_id: str | None = None
    tries: int = 0
    next_try: AwareDatetime | None = None
    note: str | None = None
    link: str | None = None

    @property
    def ref(self) -> str:
        return self.view.handin_id

    def page_name(self, index: int) -> str:
        # The UUID also identifies a photo batch when the device renews expired URLs.
        return f"{self.ref}-{index + 1}.jpg"

    def status(self, status: Literal["queued", "uploading", "checking", "failed", "done"]) -> UploadItem:
        view = self.view.model_copy(update={"status": status, "error": _ERROR if status == "failed" else None})
        return self.model_copy(update={"view": view})


class EvidenceUpload(BaseModel):
    kind: Literal["evidence"] = "evidence"
    photo: EvidencePhoto
    size: int = Field(gt=0, le=524_288)
    episode: str | None = None
    uploaded: bool = False
    rejected: bool = False
    sent_note: str | None = None
    tries: int = 0
    next_try: AwareDatetime | None = None
    # When the photo was saved on the desk (the desk's clock): the notice and the delay count from here.
    queued_at: AwareDatetime | None = None

    @property
    def ref(self) -> str:
        return self.photo.evidence_id

    @property
    def dispute_pending(self) -> bool:
        return self.photo.disputed and self.photo.dispute_note != self.sent_note


def _write_private(path: Path, data: bytes) -> None:
    fd, name = mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class UploadQueue:
    def __init__(
        self, root: Path, client: AuthenticatedClient | None, thing_id: str, *, s3: httpx.Client | None = None,
    ) -> None:
        self.root = root
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.root.chmod(0o700)
        self._client = client
        self._thing_id = thing_id
        self._s3 = s3 or httpx.Client(trust_env=False, timeout=15)
        self._lock = RLock()
        for staging in root.glob(".stage-*"):
            if staging.is_dir():
                shutil.rmtree(staging)

    def _path(self, ref: str) -> Path:
        if not _REF.fullmatch(ref):
            raise ValueError("Invalid upload reference")
        return self.root / ref

    def put(self, item: UploadItem, pages: tuple[bytes, ...]) -> None:
        if item.sizes != tuple(map(len, pages)):
            raise ValueError("Upload metadata does not match the pages")
        self._put_directory(item, tuple((item.page_name(index), data) for index, data in enumerate(pages)))

    def _put_directory(self, item: UploadItem | EvidenceUpload, files: tuple[tuple[str, bytes], ...]) -> None:
        with self._lock, TemporaryDirectory(dir=self.root, prefix=".stage-") as stage:
            staging = Path(stage)
            for name, data in files:
                _write_private(staging / name, data)
            _write_private(staging / "item.json", item.model_dump_json().encode())
            staging.rename(self._path(item.ref))

    def get(self, ref: str) -> UploadItem | None:
        with self._lock:
            try:
                return UploadItem.model_validate_json((self._path(ref) / "item.json").read_bytes())
            except FileNotFoundError:
                return None

    def items(self) -> list[UploadItem]:
        with self._lock:
            items: list[UploadItem] = []
            for path in sorted(self.root.iterdir()):
                if path.is_dir() and _REF.fullmatch(path.name) and not path.name.startswith(_EVIDENCE_PREFIX):
                    try:
                        item = self.get(path.name)
                    except ValidationError:
                        _log.warning("Unreadable upload journal for %s", path.name)
                        continue
                    if item is not None and item.ref == path.name:
                        # A power cut after updating the journal may have left a sent file.
                        for index in range(item.sent):
                            (path / item.page_name(index)).unlink(missing_ok=True)
                        items.append(item)
            return items

    def pending(self) -> list[UploadItem]:
        return [item for item in self.items() if item.view.status in {"queued", "uploading", "failed"}]

    def discard(self, ref: str) -> None:
        with self._lock:
            path = self._path(ref)
            if path.exists():
                shutil.rmtree(path)

    def retry(self, ref: str) -> HandinView | None:
        with self._lock:
            item = self.get(ref)
            if item is None or item.view.status != "failed":
                return None
            retry = item.status("queued").model_copy(update={"next_try": None})
            self._save(retry)
            return retry.view

    def complete(self, item: UploadItem, verdict: HandinVerdict) -> None:
        with self._lock:
            done = item.status("done")
            self._save(done.model_copy(update={
                "view": done.view.model_copy(update={"verdict": verdict}),
                "sent": len(item.sizes),
            }))
            for index in range(len(item.sizes)):
                (self._path(item.ref) / item.page_name(index)).unlink(missing_ok=True)

    def _save(self, item: UploadItem | EvidenceUpload) -> bool:
        with self._lock:
            path = self._path(item.ref) / "item.json"
            if not path.is_file():
                return False  # cancellation removed the journal while a request was in flight
            _write_private(path, item.model_dump_json().encode())
            return True

    def put_evidence(self, item: EvidenceUpload, jpeg: bytes) -> None:
        if len(jpeg) != item.size or not item.ref.startswith(_EVIDENCE_PREFIX):
            raise ValueError("Invalid evidence upload")
        self._put_directory(item, (("photo.jpg", jpeg),))

    def get_evidence(self, ref: str) -> EvidenceUpload | None:
        if not _REF.fullmatch(ref) or not ref.startswith(_EVIDENCE_PREFIX):
            return None
        with self._lock:
            try:
                return EvidenceUpload.model_validate_json((self._path(ref) / "item.json").read_bytes())
            except FileNotFoundError:
                return None

    def evidence_items(self) -> list[EvidenceUpload]:
        with self._lock:
            evidence: list[EvidenceUpload] = []
            for path in sorted(self.root.glob(f"{_EVIDENCE_PREFIX}*")):
                try:
                    item = self.get_evidence(path.name)
                except ValidationError:
                    _log.warning("Unreadable evidence journal for %s", path.name)
                    continue
                if item is not None and item.ref == path.name:
                    if item.uploaded or item.rejected:
                        (path / "photo.jpg").unlink(missing_ok=True)
                    evidence.append(item)
            return evidence

    def evidence_jpeg(self, ref: str) -> bytes:
        with self._lock:
            return (self._path(ref) / "photo.jpg").read_bytes()

    def update_evidence(self, ref: str, **changes: object) -> EvidenceUpload | None:
        with self._lock:
            item = self.get_evidence(ref)
            if item is None or item.rejected:
                return None
            updated = item.model_copy(update=changes)
            self._save(updated)
            if updated.uploaded or updated.rejected:
                (self._path(ref) / "photo.jpg").unlink(missing_ok=True)
            return updated

    def _put_jpeg(self, put_url: str, data: bytes, size: int, max_bytes: int) -> None:
        url = httpx.URL(put_url)
        if url.scheme != "https" or not url.host:
            raise ValueError("An HTTPS upload URL is required")
        if len(data) != size or size > max_bytes:
            raise ValueError("The upload did not allow this JPEG")
        self._s3.put(url, content=data, headers={
            "Content-Type": "image/jpeg", "Content-Length": str(size),
        }).raise_for_status()

    def _send_dispute(self, item: EvidenceUpload, client: AuthenticatedClient) -> None:
        note = item.photo.dispute_note
        if item.dispute_pending and note is not None:
            response = dispute_evidence.sync_detailed(
                self._thing_id, item.ref, client=client, body=DisputeEvidenceRequest(note=note),
            )
            if response.status_code != 204:
                raise ValueError("The cloud did not accept the dispute")
            self.update_evidence(item.ref, sent_note=note)

    def _send_evidence(self, item: EvidenceUpload, client: AuthenticatedClient) -> None:
        if item.uploaded:
            self._send_dispute(item, client)
            return
        photo = item.photo
        response = create_evidence.sync_detailed(self._thing_id, client=client, body=CreateEvidenceRequest(
            evidence_id=item.ref, assignment_id=photo.assignment_id, kind=CloudEvidenceKind(photo.kind.value),
            label=photo.label, at=photo.at, bytes_=item.size,
        ))
        if response.status_code == 403:
            self.update_evidence(item.ref, rejected=True)
            return
        upload = response.parsed
        if not isinstance(upload, CreateEvidenceResponse):
            raise ValueError("The cloud did not register the evidence photo")
        latest = self.get_evidence(item.ref)
        if latest is not None:
            self._send_dispute(latest, client)
            data = self.evidence_jpeg(latest.ref)
            self._put_jpeg(upload.put_url, data, latest.size, upload.max_bytes)
            self.update_evidence(latest.ref, uploaded=True, tries=0, next_try=None)

    def _presign(self, item: UploadItem, client: AuthenticatedClient) -> CreateHandinResponse:
        response = create_handin.sync(self._thing_id, client=client, body=CreateHandinRequest(
            assignment_id=item.view.assignment_id,
            method=CloudHandinMethod(item.view.method.value),
            files=[
                HandinFile(name=item.page_name(index), content_type="image/jpeg", bytes_=size)
                for index, size in enumerate(item.sizes)
            ],
            note=item.note,
            link=item.link,
        ))
        if not isinstance(response, CreateHandinResponse):
            raise ValueError("Hand-in registration failed")
        if item.cloud_id is not None and item.cloud_id != response.handin_id:
            raise ValueError("The cloud changed the identifier of a photo batch")
        return response

    def _send(self, item: UploadItem, client: AuthenticatedClient, now: datetime) -> bool:
        checking = item.view.status == "checking"
        if item.cloud_id is None or item.sent < len(item.sizes):
            response = self._presign(item, client)
            item = item.model_copy(update={"cloud_id": response.handin_id})
            if not self._save(item):
                return False
            urls = {upload.name: upload for upload in response.uploads}
            for index in range(item.sent, len(item.sizes)):
                name = item.page_name(index)
                upload = urls.get(name)
                size = item.sizes[index]
                if upload is None:
                    raise ValueError("The presigned upload did not allow this page")
                path = self._path(item.ref) / name
                self._put_jpeg(upload.put_url, path.read_bytes(), size, upload.max_bytes)
                item = item.model_copy(update={"sent": index + 1})
                if not self._save(item):
                    return False
                path.unlink(missing_ok=True)
        if item.view.method is not HandinMethod.mark_done or checking:
            assert item.cloud_id is not None
            if self.get(item.ref) is None:
                return False
            submitted = submit_handin.sync(self._thing_id, item.cloud_id, client=client)
            if not isinstance(submitted, SubmitHandinResponse):
                raise ValueError("The cloud did not accept the upload")
        # A lost MQTT session may miss a result. An idempotent submit asks the cloud to replay it.
        finished = item.status("checking").model_copy(update={"next_try": now + timedelta(seconds=60)})
        return self._save(finished) and not checking

    def run_once(self, now: datetime) -> int:
        if self._client is None:
            return 0
        completed = 0
        for item in self.items():
            if item.view.status not in {"queued", "uploading", "failed", "checking"}:
                continue
            if item.next_try is not None and item.next_try > now:
                continue
            if item.view.status != "checking":
                item = item.status("uploading")
            if not self._save(item):
                continue
            try:
                completed += int(self._send(item, self._client, now))
            except _UPLOAD_ERRORS as exc:
                with self._lock:
                    current = self.get(item.ref)
                    if current is None:
                        continue
                    tries = current.tries + 1
                    status = "checking" if item.view.status == "checking" else "failed"
                    self._save(current.status(status).model_copy(update={
                        "tries": tries, "next_try": now + timedelta(seconds=min(2 ** min(tries, 9), 300)),
                    }))
                _log.info("Upload %s will retry (%s)", item.ref, type(exc).__name__)
        for evidence in self.evidence_items():
            if evidence.rejected or (evidence.uploaded and not evidence.dispute_pending):
                continue
            if evidence.next_try is not None and evidence.next_try > now:
                continue
            try:
                self._send_evidence(evidence, self._client)
                completed += 1
            except _UPLOAD_ERRORS as exc:
                tries = evidence.tries + 1
                self.update_evidence(
                    evidence.ref, tries=tries, next_try=now + timedelta(seconds=min(2 ** min(tries, 9), 300)),
                )
                _log.info("Evidence %s will retry (%s)", evidence.ref, type(exc).__name__)
        return completed

    def close(self) -> None:
        self._s3.close()
        if self._client is not None:
            self._client.get_httpx_client().close()
