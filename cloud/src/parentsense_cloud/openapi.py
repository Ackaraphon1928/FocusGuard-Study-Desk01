import json
from pathlib import Path

from fastapi import FastAPI

from parentsense_cloud.device.app import create_device_app
from parentsense_cloud.portal.app import create_portal_app


def render_openapi(app: FastAPI) -> str:
    return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    output = Path(__file__).resolve().parents[2] / "openapi"
    output.mkdir(exist_ok=True)
    for name, factory in (("device", create_device_app), ("portal", create_portal_app)):
        (output / f"{name}.json").write_text(render_openapi(factory()), encoding="utf-8")


if __name__ == "__main__":
    main()
