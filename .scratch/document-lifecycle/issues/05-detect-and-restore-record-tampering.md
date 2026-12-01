# Detect and restore tampered records, including metadata

Status: ready-for-agent
Type: task
GitHub: #55

Attack IDs (D1, C1, R4) refer to `03-tampering-attacks-and-database-recovery.md`. This closes the "Metadata" accepted limitation in `../tamper-coverage.md`.

## Problem

Only the PDF has both an alert and a one-click restore. Three kinds of database tampering don't:

- **Metadata (D1):** editing `file_name`, the book entry or who finalized a document is never detected. The chain has only the PDF hash, so there is nothing to compare against.
- **Snapshot row:** if only the snapshot is edited, verify returns `AUTHENTIC` with `baseline_trusted=false`, the daily job logs an archive mismatch, and nobody is notified. Restore does nothing, because it stops at `AUTHENTIC`.
- **`lifecycle` (R4):** verify catches it, but restore refuses until the column is fixed by hand from a dump.

Two related problems stay silent as well:

- **Archive problems:** a missing or bad archive only reaches the logs, so nobody learns the recovery copy is gone until they need it.
- **Owner key use (C2):** `correctDocumentHash` can replace any anchor, and the app never looks at the event it leaves. A replaced hash then becomes the value every check trusts.

## Design

The rule stays the same as for the PDF: the chain says what is genuine, and the locked archive holds the bytes to get it back.

1. **Freeze:** at finalize, build a canonical JSON metadata record and hash it.
2. **Prove:** anchor the hash through the existing `storeDocumentHash` under the ID `{document_id}:metadata`. No contract change.
3. **Keep:** archive the JSON beside the PDF, at `{document_id}/metadata-{hash}.json`.
4. **Detect:** the scheduled job and verify rebuild the record from the live row and compare hashes. A mismatch is diffed against the archived JSON to name the changed fields.
5. **Alert:** notify the document owner, once per altered value, and record the finding for the integrity report.
6. **Restore:** the existing Restore action repairs everything it finds, using values read or derived from the chain and archive only. It is always a person's click, never automatic.

## Part 0: move to the current contract

Blocks everything below. The app points at `0xf5307Cb00D5241701b4d8d08949912CA1ed4C48c`, which has no write-once or recorder checks (C1), so a metadata anchor there proves nothing.

- [ ] Point `CONTRACT_ADDRESS` at `0xB0aDef83C81D06BDF2c19Ad8a150796fD0E0069E`, and set `CHAIN_SCAN_FROM_BLOCK` to its deployment block.
- [ ] Confirm the server wallet is an authorized recorder on it.
- [ ] Add a one-off re-anchor script. It anchors a document only when its live PDF, snapshot and old-contract hash all agree, and lists the rest for a person to review. Dry run by default.
- [ ] Have the same script write the metadata record and anchor for each document it re-anchors.

Document A from the C1 run can't be repaired on the old contract, so it lands in the review list.

## Part 1: the metadata record

Fields, decided by what the app allows after finalize:

| Field | In the record | Why |
|---|---|---|
| `file_name`, `doc_no`, `page_no` | Yes | `ACTION_RENAME` and `ACTION_CORRECT_ENTRY` are refused once finalized |
| `book_id` | Yes | A book holding documents can't be deleted |
| `finalized_at`, `user_id` | Yes | Set once |
| `finalized_by` | Yes, with a rule | `ondelete=SET NULL`. `NULL` counts as a match only when the anchored user no longer exists, so an attacker can't clear it to hide a change |
| Parties | No | `ACTION_SHARE` isn't limited by stage, so parties change after finalize |

- [ ] Add a `metadata_record(document)` builder with sorted keys and fixed formats, so the same row always gives the same bytes. Add a `version` field so the record can change later.
- [ ] Add `metadata_sha256` to `document_snapshots` (migration, nullable). It only locates the archive for the anchor retry below. Checks never trust it.

## Part 2: anchor at finalize

- [ ] In `workflow/finalization.py`, archive the JSON alongside the PDF, read it back and check it. Finalize already refuses to anchor without a good archive, so keep that behaviour.
- [ ] Anchor the PDF first, then the metadata. The PDF anchor stays the point of no return.
- [ ] A failed metadata anchor doesn't undo finalize. Add a scheduled retry in `celery_app.py`, in the style of `retry-draft-revocations`, that anchors the hash of the archived JSON. Never rebuild it from the live row, which may have changed.
- [ ] Add a provider read for the metadata anchor. A `DocumentAlreadyRecorded` on retry counts as done if the hash matches.
- [ ] `ChainReconciliation`: ignore IDs ending in `:metadata` when listing documents, or every one is reported as `document_missing`.

## Part 3: detect

Keep the PDF verdict about the PDF. `AUTHENTIC` must not change meaning.

- [ ] Add to `DocumentVerificationResponse`: `metadata_status` (`MATCH`, `ALTERED`, `NOT_ANCHORED`, `UNAVAILABLE`) and `metadata_changes` (field, anchored value, current value).
- [ ] Add the check to `_verify` in `blockchain/service.py`, including `report=false`. It needs no OCR.
- [ ] Add to `SnapshotArchive.verify`: the same metadata check, plus a snapshot check that runs even when the live file is `AUTHENTIC`. Report them in `BackupVerificationResponse`, separate from the archive statuses.
- [ ] `lifecycle` not `FINALIZED` while the chain has an anchor counts as a record finding too.
- [ ] A chain or archive read failure is unknown: log it, and don't record or alert.
- [ ] Set `BACKUP_VERIFY_SECONDS=3600` in the validation `.env`. Keep the code default.

## Part 4: alert and report

- [ ] Add `NotificationType.RECORD_ALTERED`. `SAEnum` is a native enum, so this needs a migration.
- [ ] Notify `finalized_by`, falling back to the owner, naming what changed. Example: "`file_name` of {file_name} was changed from X to Y."
- [ ] Deduplicate on document, finding kind and altered value through notification metadata, as `ChainReconciliation._alert` does. `latest_scheduled_finding` can't do this: it only sees tamper verdicts, and these findings can sit on an `AUTHENTIC` file.
- [ ] Record each finding in `verification_results` so the integrity report shows it, and add it to `IntegrityReportSummary`.

## Part 5: archive alerts

Today `_check` in `snapshot/backups.py` returns `missing` for any fetch error, so an outage looks like a lost archive. Fix that before alerting on it.

- [ ] Split a real not-found from a read failure. A read failure gets a new `unavailable` status: logged, no alert.
- [ ] When the snapshot disagrees with the chain, judge the archive by the chain hash, so a snapshot edit is reported as a record finding and not also as a bad archive.
- [ ] Notify on `missing`, `mismatch` and `unrecoverable` with `NotificationType.ARCHIVE_PROBLEM`, once per document and status, through the same dedupe as Part 4. `unverified` raises nothing, because the chain couldn't be read.
- [ ] Send it to `finalized_by`, falling back to the owner, and to `BACKUP_ALERT_EMAIL` through `send_backup_alert`. Losing a recovery copy matters to whoever runs the backups too.
- [ ] Say in the alert that restore won't work for that document until the archive is back.

## Part 6: watch the owner key

This detects use of the owner key. It doesn't stop it, so C2 stays open.

- [ ] Add to `BlockchainProvider` a read of `DocumentRecordCorrected`, `RecorderSet` and `OwnershipTransferred`, chunked like `list_anchored_document_ids`, where a failed chunk raises so a partial list never passes as complete.
- [ ] Add a scheduled `chain.watch_owner_events` task with `CHAIN_OWNER_WATCH_SECONDS`, default 3600. Rescan from `CHAIN_SCAN_FROM_BLOCK` every run, as reconcile does, because a stored cursor is one more value an attacker could move.
- [ ] Ignore the `RecorderSet` and `OwnershipTransferred` events from the contract's constructor, and any `RecorderSet` for the configured server wallet at deployment.
- [ ] Notify every lawyer and `BACKUP_ALERT_EMAIL` with `NotificationType.ANCHOR_CORRECTED`, once per transaction hash. Include the document ID, previous hash, new hash, reason and transaction link. `:metadata` IDs count, and the alert says which record changed.
- [ ] Alert on every correction, including deliberate ones. The app can't tell them apart, and a person can dismiss a real correction.
- [ ] Add `anchor_corrected` to `DocumentVerificationResponse`, so a document whose anchor was replaced doesn't show a plain `AUTHENTIC`. It comes from the same event read, not from a database flag, and verify treats a failed read as unknown.
- [ ] Don't change restore. It still follows the current chain hash, so reverting a correction stays a manual decision using the previous hash in the alert.

Limit: the watcher runs on the same server that holds the key, so an attacker who controls that server can stop it. The event stays on the public chain, so the record survives, but this doesn't replace moving the key off the server.

## Part 7: restore

Extend `POST /documents/{id}/restore` in `workflow/restoration.py`.

- [ ] Run for any finding, not only a bad PDF. `restored=false` is returned only when nothing at all is wrong.
- [ ] Read the chain before the lifecycle check, so an edited `lifecycle` no longer blocks the restore.
- [ ] Repair in one transaction, in this order: `lifecycle`, snapshot, PDF, metadata.
- [ ] Snapshot values: `file_sha256` from the chain, `size_bytes` from the archived PDF, `backup_key` from the document ID and chain hash, `signed_copy_id` from the `signed_copies` row whose `sha256` matches the chain. If no such row exists, leave the column, say so in the response, and point to a database backup.
- [ ] Metadata values: from the archived JSON, only after it re-hashes to the anchored hash.
- [ ] Log every change in `/history`, with old and new values.
- [ ] Add what was repaired to `RestoreResponse`, and tell the frontend when to offer Restore for these findings, alongside the existing `permissions` flags.

## Docs

- [ ] `docs/frontend-verify-screen.md` and `docs/frontend-invitations-and-restore.md`: `metadata_status`, `metadata_changes`, the new notification, and when to show Restore.
- [ ] `../tamper-coverage.md`: update the Metadata, Snapshot row, `lifecycle`, Archive and C2 rows, and remove the metadata accepted limitation. C2 becomes detected, not fixed.
- [ ] `infra/backups/RECOVERY.md`: step 5 of "Restore a dump" no longer needs the column fixed by hand.

## Acceptance criteria

Write the tests first. Run them with `TEST_DB_URL` on port 5436.

- [ ] Finalize anchors both hashes and archives both files.
- [ ] A failed metadata anchor leaves the document finalized, and the retry anchors the archived JSON even if the row was edited in between.
- [ ] Editing each field in the record gives `ALTERED`, naming that field, on verify and in the scheduled job.
- [ ] Adding or removing a party raises nothing.
- [ ] Deleting the user who finalized raises nothing. Clearing `finalized_by` while that user exists gives `ALTERED`.
- [ ] A document with no metadata anchor gives `NOT_ANCHORED`, not `ALTERED`.
- [ ] A snapshot-only edit on a good PDF notifies once across repeated runs, and the PDF stays `AUTHENTIC`.
- [ ] A chain outage produces no alert and no finding.
- [ ] One restore fixes an edited `lifecycle`, snapshot, PDF and metadata together, and the next verify is clean.
- [ ] Restore refuses an archived JSON that doesn't match the anchored hash.
- [ ] A forged restore can't write anything the chain and archive don't support.
- [ ] The weekly reconcile doesn't report `:metadata` IDs.
- [ ] A deleted archive notifies once across repeated runs.
- [ ] A storage outage during the check gives `unavailable` and no alert.
- [ ] A snapshot-only edit raises the record finding only, with no archive alert.
- [ ] `correctDocumentHash` on a PDF anchor and on a `:metadata` anchor each alert once, naming the old and new hash.
- [ ] A transferred owner or a newly authorized recorder alerts once. Deployment events don't.
- [ ] Verify shows `anchor_corrected` for a corrected document, and an event read failure doesn't report it as uncorrected.
- [ ] A failed event scan raises and alerts nothing from a partial list.
- [ ] The re-anchor script skips a document whose hashes disagree.

Rerun D1, R4, C2 and the snapshot attacks from issue 03 on the real stack and record the results there.

## Later

- If `user_id` is the edited field, the real owner can't reach Restore. Let the lawyer in `finalized_by` restore too, or add an admin path.
- Protect approved OCR text the same way: moved to `06-detect-and-restore-analysis-tampering.md`, together with chunks and insights. Audit history stays out of scope.

## Comments
