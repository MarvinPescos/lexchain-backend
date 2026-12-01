# Tampering attacks: add database recovery and validate

Status: ready-for-human
Type: task
Blocked by: 01, 02, 04

`ready-for-human` because the AWS accounts, Supabase settings and the panel demo need a person.

## Attacks and coverage

Each attack comes from the threat model in `../backup&recovery_implementation.md`: an external attacker with access to the application server, its credentials, the database or file storage. The firm is trusted.

**Status**
- **Covered:** works in the code today
- **Built:** code and infra written, but not applied or validated yet
- **Validated:** run for real on staging, see the 2026-11-06 comment
- **Planned:** tracked, not built
- **Gap:** open
- **Accepted:** known limitation, stated in the paper
- **Out of scope:** excluded by the threat model

"Plan" below means `backup&recovery_implementation.md`.

### Live files (Supabase Storage)

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| F1 | Edit a finalized PDF | Verify on open and the scheduled live check (`TAMPERED`), with the OCR diff on request | Restore from archive | **Covered**. The archive stays in the same Supabase project until the S3 provider is switched on | 01; plan 4 (S3) |
| F2 | Replace a seal or signature without changing text | Verify (`TAMPERED`). The diff can't locate it | Restore from archive | **Covered** | None |
| F3 | Repoint `signed_copy_id` or `storage_url` at another file | Verify hashes whatever the row points at, so `TAMPERED` | Restore from archive | **Covered** | None |
| F4 | Delete a finalized PDF | Verify and the scheduled live check (`FILE_MISSING`) | Restore from archive | **Covered** | 04 |

### Archive (backup bucket)

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| A1 | Edit or delete an archived PDF | Scheduled check (`mismatch`, `missing`) | Blocked by Object Lock once on S3 | **Validated** on S3. Supabase's own bucket has no lock | Plan 3, 4 |
| A2 | Upload a new version over an archive key | Nothing yet | Bucket policy denies it | **Validated** | Plan 3.2 |
| A3 | Fill the bucket with junk under new keys | Not detected | Removed after retention expires | **Accepted** | Plan 8 |

### Integrity records (database)

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| R1 | Edit the snapshot hash only | Verify (`baseline_trusted=false`) and the scheduled check | DB backup | **Covered** for detection; recovery **Built** | This issue |
| R2 | Edit the snapshot hash and the PDF | Verify (`SNAPSHOT_COMPROMISED`) | Restore from archive by the on-chain hash; the row itself needs a DB backup | **Validated** | Plan 4 (restore from chain) |
| R3 | Null `backup_key` | Scheduled check (`missing`) | Restore from archive by the on-chain hash; the row itself needs a DB backup | **Validated** | Plan 4 (restore from chain) |
| R4 | Change `lifecycle` away from `FINALIZED` to hide a tampered PDF | Verify reads the chain first, so `TAMPERED` | Correct `lifecycle` from a DB backup, then restore | **Covered** | 04 |
| R5 | Delete a snapshot row | Reconcile job (`snapshot_missing`); verify returns 404 | DB backup | **Covered** for detection; recovery **Built** | 02 |
| R6 | Delete a document row | Reconcile job (`document_missing`) | DB backup | **Covered** for detection; recovery **Built** | 02 |
| R7 | Wipe or encrypt the database | Outage | DB backup | **Validated** for email sign-in. `auth.identities` doesn't load | This issue |

### Other database content

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| D1 | Edit metadata (`file_name`, book, parties, `finalized_by`) | Not detected | DB backup, if noticed in time | **Accepted** | `../tamper-coverage.md` |
| D2 | Edit OCR text, chunks, embeddings or insights to change RAG answers | Not detected | Regenerate from the verified PDF | **Accepted** | `../tamper-coverage.md` |
| D3 | Rewrite audit or verification history | Not detected | DB backup, if noticed in time | **Accepted** | `../tamper-coverage.md` |
| D4 | Edit roles or party access | Not detected | DB backup, if noticed in time | **Accepted** | `../tamper-coverage.md` |
| D5 | Edit a row, then wait until every backup contains the edit | Not detected | Monthly dumps | **Built** | This issue |

### Chain

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| C1 | Overwrite an anchor with the recorder key | Blocked: `DocumentAlreadyRecorded` | Not needed | **Validated** on the current contract only. The contract the app points at still allows it | This issue |
| C2 | Replace an anchor with the owner key, which is on the server | Not by the app | Not through the app | **Gap**, deferred. Fix: plan's contract ownership step | Plan 6 |
| C3 | Anchor a fake document with the stolen recorder key | Issue 02 flags it as `document_missing`, unless the attacker also adds a matching row | Not applicable | **Accepted** | Paper limitation |

### Backups

| # | Attack | Detected by | Recovered by | Status | Tracked in |
|---|---|---|---|---|---|
| B1 | Delete or read dumps from the server | Role is add-only | Blocked by IAM and Object Lock | **Validated** | Plan 3 |
| B2 | Stop backups or replication unnoticed | Alerts | Fix, then re-sync | **Validated**, but denied requests can trip the dump alarm early | Plan 5, this issue |
| B3 | Tamper with data that replicates to RDS | Same as the original attack | Restore RDS to just before the edit | **Validated** | This issue |

### Out of scope

| # | Attack | Note |
|---|---|---|
| O1 | Tampering by the firm itself | Firm is trusted |
| O2 | Compromise of the owner's AWS admin login or owner wallet | Compliance locks still hold until retention expires |
| O3 | Tampering before anchoring | Finalize checks the file against the upload, but can't tell if the upload was correct. A review prompt before finalize would reduce this |
| O4 | Compromised server returning false verdicts | Verify runs on the server. Anyone can re-hash a PDF and read the chain independently |

## Scope

### Database recovery

Targets: about 5 minutes of data loss through RDS, and 1 hour through dumps if replication is lost.

| Layer | Worst-case loss | Kept for | Covers |
|---|---|---|---|
| RDS copy with AWS Backup continuous backups | About 5 minutes plus replication lag | Up to 35 days | App tables |
| Hourly `pg_dump` to locked S3 | 1 hour | 7 days | Everything, including `auth` |
| Monthly `pg_dump` to locked S3 | 1 month | The firm's retention period | Everything, including `auth`. For tampering noticed late (D5) |

- [x] Follow the plan's sections 3.2 and 5 for dumps and buckets.
- [x] Follow section 5.1 for RDS and AWS Backup.

### Before validation

- [x] Check both accounts' plans and credit balances in the Billing console.
- [x] Use the real chain: `get_blockchain_provider` returns the mock unless `ENVIRONMENT == "development"`.
- [x] Finish issue 04.
- [x] Work through plan section 4: S3 provider merged in #52, restore from chain merged in #54.

## Validation

Run each attack for real and keep the evidence.

| Attacks | Test | Evidence |
|---|---|---|
| F1, F2, F3 | Tamper, open the document, view the diff, restore | Screenshots, hash matching the chain |
| F4 | Delete the PDF, verify, restore | The new verdict, hash matching the chain |
| A1, A2 | Run plan section 7 rows 5, 6 and 7 | `AccessDenied` output |
| R1, R2, R3 | Edit the rows, verify, restore | Verdicts and a restored document |
| R4 | Change `lifecycle` on a tampered document, verify | `TAMPERED`, not `NOT_ANCHORED` |
| R5, R6 | Delete the rows, run the reconcile job | `snapshot_missing`, `document_missing` |
| R7, B3 | Write marked rows, tamper with one, restore RDS to just before the edit | Rows that survived, measured data loss and restore time |
| R7 | Load a dump into a fresh Supabase project, confirm a login | Measured restore time |
| C1 | Call `storeDocumentHash` on an anchored ID | Reverted transaction |
| B1 | Run plan section 7 row 9 | `AccessDenied` output |
| B2 | Stop the dump task and the subscription | Alert received |

## After validation

- [x] Delete the RDS instance and the AWS Backup plan.
- [x] Check that nothing else is billing in either account. Resources checked 2026-11-06; the invoice itself lags, so look again a day later.
- [ ] Record the measured data loss and restore times in the paper.

## Comments

2026-11-05: dumps, RDS infra, runbook and `S3BackupProvider` merged in #52 but not applied, so the two recovery checkboxes above stay open. Issues 01, 02 and 04 are resolved. C2 is deferred. What remains is the human work: apply the infra, run validation, tear down.

2026-11-06: validation run finished on Base Sepolia, staging AWS and a Supabase free project, then torn down. Evidence is local in `validation-evidence/` and isn't committed. All rows below passed except where noted.

| Attacks | Result |
|---|---|
| F1 to F4 | Detected, restored, hash matched the chain |
| A1, A2, B1 | `AccessDenied`, including an admin delete of a Compliance object |
| R1 to R6 | Expected verdicts and findings. R4's restore was refused with 409 until `lifecycle` was put back |
| B2 | Replication alert received. Missing-dump alarm fired, 41 minutes after the worker stopped instead of about two hours, see below |
| B3 | Restored to 22:01:16Z, one minute before the edit. `MARK-kept` came back on Supabase and live RDS, 22 tables matched, 0 rows lost |
| R7 | Dump loaded into a fresh project in 596 seconds, from a dump about 50 minutes old. App tables and 11 `auth.users` matched, and a real password sign-in returned a token |
| C1 | **Failed on the contract the app uses, passed on the current contract** |

Measured RDS restore: 622 seconds to a ready instance. The end-to-end figure of 2,990 seconds includes about 39 minutes spent waiting on a blocked load step, so don't quote it as restore time.

**C1.** The app points at `0xf5307Cb00D5241701b4d8d08949912CA1ed4C48c`, deployed before commit `b8cb632`, with no write-once or recorder checks. The overwrite succeeded (tx `071bfa68a39934bb498e4750ebdc3fa661f63ab152cf723b3cf1b58e756e7a7d`, block 54894583), and document A now verifies as `SNAPSHOT_COMPROMISED` there. That anchor can't be repaired. The contract also appears open to any wallet, though only our own key was tested.

Rerun on `0xB0aDef83C81D06BDF2c19Ad8a150796fD0E0069E`, deployed from `dadba76`: the overwrite landed as a reverted transaction (`0x0044c35465c39ac6ea559cae86341e55d3f48734f6a22a7c85c63f0189e74bc4`, status 0), the hash didn't change, and simulating it gave `DocumentAlreadyRecorded`. Simulated writes from an unauthorized wallet gave `NotRecorder`, and `correctDocumentHash` gave `NotOwner`. This ran against the contract directly, not through the app. The owner key can still replace an anchor by design, so C2 stays open.

**Follow-ups**

- Point `CONTRACT_ADDRESS` at the current contract and re-anchor. Nothing the app anchors today has the write-once protection.
- The missing-dump alarm subtracts every 4xx on the bucket from the PUT count (`infra/backups/database.tf`), so the three denied B1 requests cancelled a real dump. Anyone can trigger a false alarm this way. It can't hide a real outage.
- A dump doesn't restore `auth.identities`, `sessions` or `refresh_tokens`: those load before `auth.users` and fail their foreign keys. Email sign-in still works. Other providers weren't tested and would likely need `identities` back.
- RDS can't reach Supabase over IPv6. This run went through a `socat` relay on the bastion. Production needs the IPv4 add-on and a NAT gateway.
- The reconcile scan only covered this run, because its start block was moved to 54868277 to finish within the timeout. A full scan from the deployment block timed out.
- `backend` has no `.dockerignore`, so images may contain env files.
- `GasBenchmark.t.sol`: `test_gas_local_precision` fails with `DocumentAlreadyRecorded` because it reuses an ID. The three fork tests need RPC env vars.

## Rerun for #55, 2026-11-06

Run on the local stack against contract `0xB0aDef83C81D06BDF2c19Ad8a150796fD0E0069E`, after re-anchoring 25 documents with their metadata anchors. Restores called the restore service directly as the owner, not over HTTP with a real login.

| Attack | Verify | Scheduled check | Restore |
|---|---|---|---|
| D1: `file_name` and `doc_no` edited | PDF `AUTHENTIC`, `metadata_status=ALTERED`, field named | One alert per field | Values back, `MATCH` |
| R1: snapshot hash edited | `AUTHENTIC`, `baseline_trusted=false` | Alert | Hash back from the chain, trusted again |
| R2: snapshot hash edited and file repointed | `SNAPSHOT_COMPROMISED` | File and record alerts | One restore fixed both |
| R4: `lifecycle` set to `SIGNED` and file repointed | `TAMPERED` | File and record alerts | One restore fixed both, no manual step |
| C2: anchor replaced with the owner key, on a throwaway `:metadata` ID | Not run on a real document | Alert with old and new hash; a second run added none | Manual by design |

- A second scheduled run added no alerts for D1, R1, R2 or R4.
- The scheduled check flagged the 8 documents with no archive through `ARCHIVE_PROBLEM`. Repair archived 6 of them.
- Weekly reconcile: 26 IDs checked, `:metadata` IDs ignored. Its one finding is `c1-rerun-doc`, left on the contract by the C1 rerun, so it's expected.

**Not validated**

- `anchor_corrected` on a real document. Doing so would mark a real document as corrected for good.
- Quick check on open through the frontend.

**Found in this run**

- Every Celery worker crashed on start: features imported the backup alert from `app.workers`, which made a circular import. Tests missed it, because they never import `app.celery_app` first. Fixed in `74465cb` and `3ffcb68`, with a test.
- `BACKUP_VERIFY_SECONDS` was missing from `.env`, so checks were still daily. Set to 3600.

**Left out of the re-anchor**

`2ac31e27`, `50797ede` and `189cae87` were tamper tests with a live file that differs from the snapshot, so they have no anchor on this contract and report `VERIFICATION_UNAVAILABLE`.
