# ParentSense work package claims

Who holds which work package (WP). The GitHub issue's assignee is the lock; this table mirrors it so agents can read it offline. Rules: [index, "Claiming a WP"](../2026-11-30-parentsense-plan.md).

To claim an unassigned WP: assign yourself on its issue, push the empty branch `wp/<NN>-<slug>` at once, then update its row here in your WP's first PR (or a small docs PR). Never start a WP that has an assignee or a `wp/<NN>-*` branch on `origin`.

| WP | Issue | Branch | Owner | Status | Depends on | Wave |
|---|---|---|---|---|---|---|
| 00 contracts | [#7](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/7) | `wp/00-contracts` | Okumans (Claude) | Merged ([#21](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/21)) | — | 1 |
| 01 local OpenAPI client | [#8](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/8) | `wp/01-local-openapi-client` | Ackaraphon1928 | Merged ([#22](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/22)) | — | 1 |
| 02a Pi bench | [#9](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/9) | `wp/02a-pi-bench` | — | Open (human with the Pi) | — | 1 |
| 02b posture contract | [#10](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/10) | `wp/02b-posture-contract` | Ackaraphon1928 | Merged ([#23](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/23)) | — | 1 |
| 03 edge assignments | [#11](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/11) | `wp/03-edge-assignments` | Okumans (Claude) | Merged ([#25](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/25)) | 00 (01 for the client) | 2 |
| 04 Console screens | [#12](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/12) | `wp/04-console-assignments` | Okumans (agy, Gemini 4 Neon XHigh) | Merged ([#28](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/28)) | 01, 03 Task 1 | 3 |
| 05 Terraform | [#13](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/13) | `wp/05-cloud-infra` | Okumans (agy, Gemini 4 Neon High) | Merged ([#30](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/30), follow-up [#31](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/31)) | — | 1 |
| 06 cloud API + ingest | [#14](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/14) | `wp/06-cloud-api-ingest` | Okumans (Codex) | Merged ([#27](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/27); Task 7 deploy ready) | 00; 05 for deploy | 2 |
| 07 edge↔cloud bridge | [#15](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/15) | `wp/07-edge-cloud-bridge` | Okumans (Codex) | Merged ([#26](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/pull/26); Pi+AWS check pending) | 00, 03, 06 Task 1 | 3 |
| 08 Portal | [#16](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/16) | `wp/08-portal` | — | Open | 06 Task 1 | 3 |
| 09 activity checks | [#17](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/17) | `wp/09-activity-cascade` | — | Open | 03, 07; 05 for deploy | 4 |
| 10 hand-in + evidence | [#18](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/18) | `wp/10-handin-evidence` | — | Open | 03, 04, 07, 08 | 4 |
| 11 reports + Nudge/Peek | [#19](https://github.com/Ackaraphon1928/FocusGuard-Study-Desk01/issues/19) | `wp/11-reports-nudge` | Ethxnskub | In progress | 06, 07, 08, 09 | 5 |

Status values: Open, Assigned, In progress, In review, Merged, Abandoned.
