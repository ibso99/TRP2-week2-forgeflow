# Release register

Times are UTC in December 2026, rounded here to seconds. The [release table](ledger/releases.csv) contains the precise times, complete run IDs and revisions. The [run index](ledger/runs.csv) also lists attempts without an activated version.

| Run | Version | UTC | Revision recorded by the harness | Evidence |
|---|---|---|---|---|
| Halden 2 | 1.0.0 | Dec 15 14:26:36 | `8154dc2291245aee6f0bf32a99927e39b3766440` | Build, seq 36 |
| Halden 2 | 1.1.0 | Dec 15 14:31:50 | `8154dc2291245aee6f0bf32a99927e39b3766440` | Change, seq 329 |
| Halden 3 | 1.0.0 | Dec 16 06:31:40 | `58f4a1f8d546a696087fed19e4639c5b955be95c` | Build, seq 620 |
| Halden 3 | 1.1.0 | Dec 16 06:35:37 | `58f4a1f8d546a696087fed19e4639c5b955be95c` | Change, seq 973 |
| Pantry 4 | 1.0.0 | Dec 19 13:11:13 | `e97c92df7c8669ae326eebd4ec5eeac0f68268fc` | Receipt, seq 1538 |
| Pantry 5 | 1.0.0 | Dec 19 14:35:14 | `51e3d1e68c9743f25f422c2ddfd33d940b0f6781` | Receipt after recovery, seq 2109 |
| Pantry 6 | 1.0.0 | Dec 19 17:48:28 | `84b6408846a49189a743be9a7cf1dbb4b28bae21` | Matching delivery, seq 4473 |

For the Pantry releases, see [Run 4](conversations/pantry-4.json), [Run 5](conversations/pantry-5.json) and [Run 6](conversations/pantry-6.json) for the complete run IDs, local product commits, interview decisions and review routes. The [13:11 walkthrough](verification/release-review.md) explains which issue and identity evidence is missing.

Halden switched policies within a single harness revision per run. [Development history](verification/harness-history.tsv) records those local revisions. The Pantry revisions refer to generated local Git products. These hashes are distinct from the public harness commit. The [Phase 18](verification/phase18.md) and [Phase 19](verification/phase19.md) rehearsals are excluded from this register.

Pantry 1 and 2 ended in build errors. Pantry 4 rejected an unsupported change. Pantry 5 required manual recovery after an unavailable response. Pantry 6 logged a cancelled announcement, then activated on a matching delivery. The available records show no Pantry 1.1.0 release. No attempt is identified here as the official final selection.
