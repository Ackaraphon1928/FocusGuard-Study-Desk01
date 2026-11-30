from __future__ import annotations

import math
from typing import TYPE_CHECKING, cast

import boto3
import httpx

from parentsense_cloud.common.config import CloudConfig
from parentsense_contracts.mqtt import ChairMessage, EnvironmentMessage, PostureMessage

if TYPE_CHECKING:
    from mypy_boto3_ssm.client import SSMClient


class InfluxWriter:
    def __init__(self, url: str, token: str) -> None:
        self.url = url.rstrip("/")
        self.token = token

    def write(self, lines: list[str]) -> None:
        if not lines:
            return
        response = httpx.post(
            f"{self.url}/api/v2/write",
            params={"org": "parentsense", "bucket": "desk", "precision": "s"},
            headers={"Authorization": f"Token {self.token}", "Content-Type": "text/plain; charset=utf-8"},
            content="\n".join(lines).encode(),
            timeout=5,
        )
        response.raise_for_status()


def write_line(config: CloudConfig, line: str | None) -> None:
    if not config.influx_url or line is None:
        return
    client = cast("SSMClient", boto3.client("ssm"))
    parameter = client.get_parameter(Name=config.influx_token_parameter, WithDecryption=True)["Parameter"]
    token = parameter.get("Value")
    if not token:
        raise RuntimeError("InfluxDB token parameter is empty")
    InfluxWriter(config.influx_url, token).write([line])


def _tag(value: str) -> str:
    return value.replace("\\", "\\\\").replace(" ", "\\ ").replace(",", "\\,").replace("=", "\\=")


def _field(value: object) -> str | None:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value}i"
    if isinstance(value, float) and math.isfinite(value):
        return str(value)
    if isinstance(value, str):
        safe = value.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", " ")
        return f'"{safe}"'
    return None


def line_for(topic: str, msg: ChairMessage | EnvironmentMessage | PostureMessage) -> str | None:
    if isinstance(msg, ChairMessage):
        names = ("occupied", "episode_duration_ms", "gyro_rms_deg_s", "accel_dyn_g", "imu_ok")
    elif isinstance(msg, EnvironmentMessage):
        names = ("temperature_c", "humidity_percent", "noise_dbfs")
    else:
        names = ("label", "confidence", "model", "tracker_state", "fps")
    assignment = msg.assignment_id
    if assignment is None or "\n" in assignment or "\r" in assignment:
        return None
    fields = [
        f"{name}={encoded}" for name, value in msg.model_dump(include=set(names)).items()
        if (encoded := _field(value)) is not None
    ]
    if not fields:
        return None
    return f"{topic},thing={_tag(msg.thing_id)},assignment={_tag(assignment)} {','.join(fields)} {int(msg.ts.timestamp())}"
