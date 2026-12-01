# Reset a desk's pairing and Console PIN

The product has no "unpair" button yet. This runbook puts a paired desk back to first-run setup by hand, so you can pair it again: to repeat the pairing demo, or to move the desk to another guardian account. It was last done on `desk001` on 1 Dec 2026.

## Where pairing state lives

A paired desk records its owner in three places. Clear all three, **in this order**:

| # | Where | What it holds | Why the order matters |
|---|---|---|---|
| 1 | DynamoDB `ps-<stage>-devices`, item `pk = <thing name>` | `household_id`, `student_id`, `family`, `pairing_pending` | While `household_id` is set, the pairing Lambda refuses to register a new code and the Portal answers "This desk is already paired" |
| 2 | IoT named Shadow `settings` of the thing | desired `household_id`, `student_id`, family rules, `config_version` | The desk re-reads this Shadow every time it connects. If it still holds the IDs, the desk re-pairs itself |
| 3 | `ps_kv` table in the Pi's `backend/data/focusguard.sqlite3` | `pairing_identity`, `family_rules`, `family_rules_pending`, `family_config_version`, and the PIN (`pin.record`, `pin.failures`) | The desk only applies settings whose `config_version` is at least the stored one. A new pairing starts at version 1, so a leftover higher version would make the desk ignore it |

The Console PIN exists only on the Pi (scrypt hash in `ps_kv`). It is never sent to the cloud, so a forgotten PIN can only be reset at the desk.

## What you need

- **AWS CLI access:** the `parentsense` SSO profile (`aws sso login --profile parentsense`). Run the AWS commands yourself; agents don't call real AWS.
- **The thing name:** `PARENTSENSE_THING_NAME` in the Pi's `backend/.env`, `desk001` on the course desk.
- **The stage:** `dev`, which gives the prefix `ps-dev`. The region is `ap-southeast-1`.
- **SSH to the Pi** and the path of the checkout the backend runs from.

## Steps

### 0. Stop the backend and back up the database (Pi)

Stop the FocusGuard backend (Ctrl-C in its terminal or tmux window), so nothing writes to the database or the Shadow while you work. Then take a consistent copy:

```sh
cd <checkout>/backend/data
python3 - <<'EOF'
import sqlite3, time
src = sqlite3.connect("focusguard.sqlite3")
dst = sqlite3.connect(time.strftime("focusguard.sqlite3.bak-%Y%m%d-%H%M-prereset"))
src.backup(dst)
EOF
```

### 1. Remove the owner from the device record (AWS)

```sh
aws dynamodb update-item --profile parentsense --region ap-southeast-1 \
  --table-name ps-dev-devices --key '{"pk":{"S":"desk001"}}' \
  --update-expression 'REMOVE household_id, student_id, #f, pairing_pending' \
  --expression-attribute-names '{"#f":"family"}'
```

No output means it worked. The item itself stays, which is fine: the pairing Lambda reuses it.

### 2. Clear the settings Shadow (AWS)

```sh
aws iot-data update-thing-shadow --profile parentsense --region ap-southeast-1 \
  --endpoint-url "https://$(aws iot describe-endpoint --profile parentsense --region ap-southeast-1 \
      --endpoint-type iot:Data-ATS --query endpointAddress --output text)" \
  --thing-name desk001 --shadow-name settings \
  --cli-binary-format raw-in-base64-out \
  --payload '{"state":{"desired":null,"reported":null}}' /dev/null
```

`--endpoint-url` is needed because the CLI's default IoT data endpoint is not the ATS one the stack uses.

### 3. Clear the desk's local pairing state (Pi)

To reset the pairing only (the Console PIN stays):

```sh
cd <checkout>/backend/data
python3 - <<'EOF'
import sqlite3
keys = ("pairing_identity", "family_rules", "family_rules_pending", "family_config_version")
db = sqlite3.connect("focusguard.sqlite3", timeout=10)
with db:
    n = db.execute(f"DELETE FROM ps_kv WHERE key IN ({','.join('?' * len(keys))})", keys).rowcount
print("deleted", n)
EOF
```

To reset the Console PIN as well, add `"pin.record", "pin.failures"` to `keys`.

### 4. Start the backend and pair again

1. Start the backend as usual (see the [README](../README.md) and the [hardware guide](HARDWARE.md)).
2. Open the Console's Setup screen:
   - **PIN reset too:** set a PIN first. The pairing code appears once the PIN is saved.
   - **PIN kept:** the pairing code appears straight away.
3. In the Portal, use **Pair a desk** with that code within 10 minutes.
4. The Console then shows "Paired with *household*", and the Portal shows the desk with family rules at `config_version` 1.

To check the desk's side without the Console, run `curl -s localhost:8080/api/pairing` on the Pi. It shows `paired` and `pin_set`. Once a PIN is set and the desk is unpaired, the call issues a pairing code. That code is the same one the Console shows.

## What this does not reset

- **Assignments.** Cloud assignment rows are keyed by thing (`ps-dev-assignments`, `pk = <thing name>`), not by household, and so is the `assignments` Shadow. The Pi keeps its local `ps_assignments` history and the `assignments_shadow_sync` marker.
  - **Same household:** if you re-pair to the same household, assignments carry on unchanged.
  - **Different household:** the old household's assignment rows for this desk are still published to it. Clearing those rows, the `assignments` Shadow, `assignments_shadow_sync` and the local assignment tables is a separate, larger cleanup that this runbook doesn't cover.
- **Household data.** Windows, timeline, hand-ins, evidence and reports stay in DynamoDB and S3 under the old household. S3 media still expires after 30 days.
- **The desk's certificate and IoT identity.** These belong to the thing, not the household, so a reset doesn't touch them.

## Undo

- **The Pi side:** stop the backend and copy the backup over `focusguard.sqlite3`. Remove any `-wal` and `-shm` files next to it first.
- **The cloud side:** pair again through the Portal. It writes both the device record and the Shadow.
