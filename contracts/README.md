# parentsense-contracts

Shared pure-pydantic contracts for ParentSense: the assignment schema and state transitions, the evidence ledger, activity verdicts, hand-in and evidence models, family rules, and the MQTT, Shadow and command payloads. It has no I/O and no dependency on `backend/` or `cloud/`.

The edge `backend/` and the `cloud/` Lambdas both import it, so the wire format is defined once. Every model is frozen, strict and rejects extra fields, except the `*Reported` Shadow models, which ignore extras so a newer device can report fields an older reader does not know.

## Adding a field

1. Edit the model.
2. Add or extend a test in `tests/`.
3. Regenerate the JSON Schema (below).
4. Commit the model, the test and `schema/` together.

`tests/test_export.py` fails when `schema/` is out of date.

## Commands

Run from the repository root:

```sh
uv run --project contracts --locked python -m unittest discover -s contracts/tests -v
uv run --project contracts --locked pyright -p contracts
uv run --project contracts --locked python -m parentsense_contracts.export contracts/schema
```

The last command regenerates `contracts/schema/`, one `<ModelName>.schema.json` per top-level model.
