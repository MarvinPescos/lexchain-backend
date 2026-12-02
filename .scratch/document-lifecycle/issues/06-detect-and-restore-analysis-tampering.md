# Detect and restore tampered analysis: approved text, chunks and insights

Status: needs-triage
Type: task
GitHub: #62

Attack runs go in #49. This closes the "OCR text, chunks, insights" row and the "Chunks and insights" accepted limitation in `../tamper-coverage.md`. It reuses the metadata machinery from #55 (issue 05) wherever it can.

## Problem

Once a document is finalized, the app gives no way to change its derived data:

- **Approved text:** `extraction.reviewed_text` is locked once `reviewed_at` is set, and review needs `AWAITING_REVIEW`.
- **Chunks:** rebuilt only by the enrich job, which needs `ENRICHING`.
- **Insight:** `summary`, `labels`, `entities`, `risk_flags` and `confidence` are written only by the enrich job. There is no insights router.

Nothing anchors or checks this data, though. Anyone with database access can `UPDATE` it, and nothing will notice: verify doesn't check it, `verify-backups` doesn't check it, and Tamper Reports never lists it.

- Edited **labels, entities or risk flags** change what the lawyer and the parties see. For example, a risk clause can be hidden, or a party name changed.
- Edited **chunk text** changes RAG answers. Q&A can then misstate the contract while the PDF still verifies as `AUTHENTIC`.
- Edited **approved text** feeds search and any later re-chunk.

The coverage doc currently says to recover by regenerating from the verified PDF. That can't give back the genuine record: the OCR review is a person's edit, and the LLM analysis isn't deterministic, so a re-run produces a different record. The coverage doc's own fallback idea, a hash stored in the database, sits in the same database the attacker can already edit.

## Design

Use the same rule as the metadata record: the chain says what is genuine, and the archive holds the bytes to get it back.

Finalize already refuses until processing is `COMPLETED` (`ensure_processed` in `workflow/finalization.py`), so all of the analysis exists at finalize and can be frozen there.

1. **Freeze:** in `finalize`, after `archive_metadata`, build a canonical JSON analysis record with `canonical_json`.
2. **Keep:** archive it with `SnapshotArchive.archive_analysis` at `{document_id}/analysis-{hash}.json`, read back and checked. A failed archive refuses finalize, as metadata does. It goes in the existing `BACKUP_BUCKET` in the backups account, beside the PDF and the metadata JSON. That bucket is already write-once under Object Lock, so this needs no infra change.
3. **Prove:** anchor the hash under `{document_id}:analysis`, after the metadata anchor. A failure doesn't undo finalize.
4. **Detect:** `RecordCheck.analysis` rebuilds the record from the live rows and compares hashes. On a mismatch, diff against the archived JSON only after that JSON re-hashes to the anchor.
5. **Alert and report:** add an `analysis` record kind. It then flows through `_record_findings`, `RECORD_ALTERED` alerts with their existing dedupe, `verification_results` and Tamper Reports.
6. **Restore:** `/documents/{id}/restore` and Restore all write the archived values back. Restored chunks get `embedding_vec = NULL` and are re-embedded.

Keep it separate from `:metadata`. The metadata record is small, and its diff names single fields. Putting the full text in it would bloat every metadata check and mix two kinds of finding.

## The analysis record

| Part | In the record | Notes |
|---|---|---|
| `approved_text`, `reviewed_by`, `reviewed_at` | Yes | `approved_text` is the property on `DocumentExtraction` |
| Chunks: `chunk_index`, `text`, `strategy`, `engine`, `engine_version` | Yes | Ordered by `chunk_index` |
| Embeddings (`embedding`, `embedding_vec`) | No | Floats don't serialize stably. `reembed_chunks` rebuilds them from the chunk text |
| Insight: `summary`, `labels`, `entities`, `risk_flags`, `confidence`, `engine`, `engine_version` | Yes | JSONB, with keys sorted by `canonical_json` |
| Raw OCR: `text`, `blocks`, `flags`, `meta` | No | Superseded by the approved text |
| `version` | Yes | Same reason as `METADATA_RECORD_VERSION` |

## Work

### Records (`snapshot/records.py`)

- [ ] Add `analysis_record(extraction, chunks, insight)`, `analysis_anchor_id` and `analysis_key`, beside their metadata equivalents.
- [ ] Generalise `is_metadata_anchor` into a check for any record anchor, then update its callers. `ChainReconciliation` (`reconciliation.py:75`) must skip `:analysis` IDs. `owner_watch.py:131` must name an analysis record as one and strip the right suffix.
- [ ] Add `RecordCheck.analysis`, returning a check with the same shape as `MetadataCheck`. Report changes by part, such as `approved_text`, `chunks[3].text` and `insight.risk_flags`. Give long text a short excerpt, not the whole field.
- [ ] A missing insight row, a missing chunk or an extra chunk counts as `ALTERED`.
- [ ] A chain or archive read failure counts as `UNAVAILABLE`: logged, with no finding.

### Finalize and the anchor retry

- [ ] Add `analysis_sha256` to `document_snapshots` (migration, nullable). As with `metadata_sha256`, it only locates the archive for the retry and no check trusts it.
- [ ] `finalize`: archive, then anchor after the metadata anchor.
- [ ] `anchor_pending_metadata` and `retry-metadata-anchors`: also anchor the archived analysis JSON. Never rebuild it from the live rows.

### Detect and report

- [ ] Add `"analysis"` to `RecordKind`, and add it to `TamperChange.kind`.
- [ ] Call `_record_findings` with the analysis check. Keep `RecordReport` counts per record, so a `NOT_ANCHORED` analysis doesn't hide a metadata `ok`.
- [ ] Add `analysis_status` and `analysis_changes` to `DocumentVerificationResponse`, next to `metadata_status` in `blockchain/service.py`.
- [ ] Have `tamper_reports._changes` list analysis changes.

### Restore (`workflow/restoration.py`)

- [ ] Add `_refuse_analysis` and `_repair_analysis`, following the metadata pair. Restore only after the archived JSON re-hashes to the anchor.
- [ ] Write back the approved text and insight, and replace the chunks, in the existing restore transaction. Set the restored chunks' `embedding_vec` to `NULL`.
- [ ] Queue `document.reembed_chunks` after commit. Until it runs, the document's chunks are missing from vector search, which beats searching tampered text.
- [ ] Add what was repaired to `RestoreResponse.repaired`, and log each change in `/history`.

### Existing documents

- [ ] Documents finalized before this ships give `NOT_ANCHORED`.
- [ ] Add an `--analysis` mode to `reanchor_documents.py`, built from the rows as they stand, as metadata was. Dry run by default, and list each document so a person can review its current insight before it is frozen.

## Acceptance criteria

Write the tests first. Run them with `TEST_DB_URL` on port 5436.

- [ ] Finalize archives and anchors the analysis record. A failed analysis archive refuses finalize.
- [ ] A failed analysis anchor leaves the document finalized, and the retry anchors the archived JSON even if the rows were edited in between.
- [ ] Each of these gives `ALTERED` naming the part on verify, in `verify-backups` and in Tamper Reports, and notifies once across repeated runs:
  - editing `labels`, `entities`, `risk_flags`, `summary` or a chunk's text
  - editing the approved text
  - deleting a chunk
  - deleting the insight row
- [ ] Changing only an embedding vector raises nothing (see Later).
- [ ] A document with no analysis anchor gives `NOT_ANCHORED`.
- [ ] One restore brings back the exact archived text, chunks and insight. The next verify is clean, and a RAG query returns the restored text after re-embedding.
- [ ] Restore refuses an archived JSON that doesn't match the anchor.
- [ ] A chain or storage outage raises no alert and records no finding.
- [ ] Reconcile skips `:analysis` IDs, and the owner watch names them.

Rerun the attack on the real stack. Then add it to `03-tampering-attacks-and-database-recovery.md`, update the row and the accepted limitations in `../tamper-coverage.md`, and drop the "regenerate insights" part of its whole-record recovery steps.

## Later

- An edited embedding vector can still skew retrieval without changing any text. To cover it, re-embed and compare within a tolerance during the check, or re-embed finalized documents on a schedule.
- The `Documents · OCR review` tag in `app/main.py` still says "After finalize". Review now happens while the document is SIGNED.

## Comments
