# parentsense-contracts

Shared pure-pydantic contracts for ParentSense: the assignment schema and state transitions, the evidence ledger, activity verdicts, hand-in and evidence models, family rules, and the MQTT, Shadow and command payloads. It has no I/O and no dependency on `backend/` or `cloud/`.

The edge `backend/` and the `cloud/` Lambdas both import it, so the wire format is defined once. Every model is frozen, strict and rejects extra fields, except the `*Reported` Shadow models, which ignore extras so a newer device can report fields an older reader does not know.

## Adding a field

1. Edit the model.
2. Add or extend a test in `tests/`.
3. Regenerate the JSON Schema (below).
4. Commit the model, the test and `schema/` together.

`tests/test_export.py` fails when `schema/` is out of date.

## How to parse

Every model is strict, so pick the entry point that matches where the data came from.

- **Wire data** (MQTT payloads, Shadow documents, HTTP bodies, all read as bytes): `Model.model_validate_json(raw)`.
- **DynamoDB items** (datetimes as strings, numbers as `Decimal`): `Model.model_validate(item, strict=False)`. Do not round-trip through `json.dumps(item, default=str)`: that turns `Decimal` into a string, which strict mode rejects.
- **FastAPI**: do not use these models directly as request-body parameters. FastAPI validates the already-decoded dict in Python mode, and strict mode rejects str to enum/datetime and list to tuple. Accept the raw body and call `model_validate_json`, or define a separate non-strict request model. Response models are fine.

Shadow notes:

- AWS IoT Shadows drop null attributes (and may drop empty containers) from stored `desired` documents. That is why every nullable field on a model that travels in a `desired` document defaults to `None` (and `decisions` / `cancelled` default to empty).
- AWS deltas are partial documents. Never parse a delta as `SettingsDesired` or `AssignmentsDesired`; parse the full `current.state.desired` instead.
- `SettingsReported.family` and `.pairing` are the tolerant `ReportedFamilyRules` / `ReportedPairing`. They accept a plain `FamilyRules` / `PairingReport` (converted on validation); typed callers can use `ReportedFamilyRules.from_rules(...)` / `ReportedPairing.from_report(...)`. Compare desired with reported by `model_dump()`, not by `==` across the two types.
- `assignments_shadow_fits` is the authority on the Shadow size budget (at most 20 items and 7 000 bytes). Items with 80-character Thai titles fit only about 13 to a document, because Thai is 3 bytes per character in UTF-8.

Cloud-published messages such as `HandinResultMessage` still carry the full `Envelope`: fill `source` and `clock_synced` like any device message.

## Commands

Run from the repository root:

```sh
uv run --project contracts --locked python -m unittest discover -s contracts/tests -v
uv run --project contracts --locked pyright -p contracts
uv run --project contracts --locked python -m parentsense_contracts.export contracts/schema
```

The last command regenerates `contracts/schema/`, one `<ModelName>.schema.json` per top-level model.
