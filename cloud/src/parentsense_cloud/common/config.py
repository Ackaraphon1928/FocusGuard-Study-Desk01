import os
from dataclasses import dataclass

TABLE_KEYS: dict[str, bool] = {
    "households": False,
    "memberships": True,
    "students": True,
    "devices": False,
    "pairing_codes": False,
    "assignments": True,
    "windows": True,
    "timeline": True,
    "handins": False,
    "evidence": True,
    "reports": True,
    "commands": False,
    "ingest_dedupe": False,
    "audit": True,
}


@dataclass(frozen=True)
class CloudConfig:
    stage: str
    table_names: dict[str, str]
    media_bucket: str
    influx_url: str
    influx_token_parameter: str
    iot_data_endpoint: str
    bedrock_region: str
    bedrock_vision_model_id: str
    bedrock_text_model_id: str
    handin_gemini_project: str
    handin_gemini_credentials: str


def load_config() -> CloudConfig:
    env = os.environ
    return CloudConfig(
        stage=env.get("STAGE", "prod"),
        table_names={name: env.get(f"TABLE_{name.upper()}", name) for name in TABLE_KEYS},
        media_bucket=env.get("MEDIA_BUCKET", ""),
        influx_url=env.get("INFLUX_URL", ""),
        influx_token_parameter=env.get("INFLUX_TOKEN_PARAMETER", ""),
        iot_data_endpoint=env.get("IOT_DATA_ENDPOINT", ""),
        bedrock_region=env.get("BEDROCK_REGION", env.get("AWS_REGION", "us-east-1")),
        bedrock_vision_model_id=env.get("BEDROCK_VISION_MODEL_ID", ""),
        bedrock_text_model_id=env.get("BEDROCK_TEXT_MODEL_ID", ""),
        handin_gemini_project=env.get("HANDIN_GEMINI_PROJECT", ""),
        handin_gemini_credentials=env.get("HANDIN_GEMINI_CREDENTIALS", ""),
    )
