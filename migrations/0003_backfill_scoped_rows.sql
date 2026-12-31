-- Backfill rows created before account-scoped public writes were enforced.
-- Only copies the account already assigned to the related invoice.
UPDATE followups
SET account_id = (SELECT i.account_id FROM invoices i WHERE i.id = followups.invoice_id)
WHERE account_id IS NULL
  AND EXISTS (SELECT 1 FROM invoices i WHERE i.id = followups.invoice_id AND i.account_id IS NOT NULL);

UPDATE events
SET account_id = (SELECT i.account_id FROM invoices i WHERE i.id = events.invoice_id)
WHERE account_id IS NULL
  AND EXISTS (SELECT 1 FROM invoices i WHERE i.id = events.invoice_id AND i.account_id IS NOT NULL);
