-- Postgres version of ../005_lead_statuses.sql
ALTER TABLE leads DROP CONSTRAINT leads_result_check;
ALTER TABLE leads ADD CONSTRAINT leads_result_check CHECK (result IN ('in_progress', 'interested', 'qualified', 'confirmed', 'junk'));
-- "qualified" used to mean any intent. Those leads are now "interested", unless they met the requirements and agreed to a call.
UPDATE leads SET result = 'interested' WHERE result = 'qualified'
    AND NOT (answers_json LIKE '%"agrees_to_call": true%' AND answers_json LIKE '%meets the must-haves%');
