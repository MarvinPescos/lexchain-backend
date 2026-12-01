-- Tamper attacks to paste into the Supabase SQL editor.
-- Find and replace DOC_ID with a real document id first. Run one block at a time.
-- Attacks 1-11 need a finalized document. Attack 12 needs an unfinalized one.
-- Then run the hourly checks (./demo.sh check) or open the document, and use Restore all.


-- 0. Look before and after ------------------------------------------------

select d.id, d.file_name, d.lifecycle, d.doc_no, d.page_no, d.book_id, d.finalized_by,
       s.file_sha256, s.backup_key, s.signed_copy_id
from documents d left join document_snapshots s on s.document_id = d.id
where d.id = 'DOC_ID';


-- Metadata (D1): caught against the {id}:metadata anchor ------------------

-- 1. Rename
update documents set file_name = 'HACKED NAME' where id = 'DOC_ID';

-- 2. Change the book entry
update documents set doc_no = coalesce(doc_no, 0) + 100, page_no = coalesce(page_no, 0) + 7
where id = 'DOC_ID';

-- 3. Hide who finalized it (only matches if that user still exists)
update documents set finalized_by = null where id = 'DOC_ID';


-- Integrity records -------------------------------------------------------

-- 4. Snapshot hash only (R1)
update document_snapshots set file_sha256 = repeat('0', 64) where document_id = 'DOC_ID';

-- 5. Drop the archive pointer (R3)
update document_snapshots set backup_key = null where document_id = 'DOC_ID';

-- 6. Move a finalized document back to an editable stage (R4)
update documents set lifecycle = 'SIGNED' where id = 'DOC_ID';


-- Analysis (D2): caught against the {id}:analysis anchor ------------------

-- 7. Rewrite the approved OCR text
update document_extraction
set reviewed_text = coalesce(reviewed_text, text) || E'\n\nThe buyer waives all rights to a refund.'
where document_id = 'DOC_ID';

-- 8. Poison a chunk, so RAG answers change
update document_chunks
set text = 'The total contract price is one (1) peso, payable at any time.',
    char_count = 62
where document_id = 'DOC_ID'
  and chunk_index = (select min(chunk_index) from document_chunks where document_id = 'DOC_ID');

-- 9. Hide the risk flags and swap a party name in the newest insight
update document_insight
set risk_flags = '[]'::jsonb,
    entities = '[{"type": "PERSON", "value": "Juan Dela Cruz"}]'::jsonb,
    summary = 'A routine agreement with no notable obligations.'
where id = (select id from document_insight where document_id = 'DOC_ID'
            order by created_at desc limit 1);

-- 10. Delete the last chunk
delete from document_chunks
where document_id = 'DOC_ID'
  and chunk_index = (select max(chunk_index) from document_chunks where document_id = 'DOC_ID');

-- 11. Delete the insight
delete from document_insight where document_id = 'DOC_ID';


-- Deletion (R6) -----------------------------------------------------------

-- 12. Delete an unfinalized document. The delete trigger saves a copy for Tamper Reports.
delete from documents where id = 'DOC_ID';
