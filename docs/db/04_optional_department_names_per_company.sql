-- HRMS v8 (optional): let two companies both have a department called, say, "Engineering".
-- Today core.departments has UNIQUE(name) and UNIQUE(code) across ALL companies, so the second
-- company that adds "Engineering" (or code ENG) gets "Department already exists".
-- This swaps those two rules for "unique within one company". No rows are changed.
-- Run as postgres. It stops without changing anything if a company already has duplicates.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM core.departments GROUP BY organization_id, lower(name) HAVING count(*) > 1)
       OR EXISTS (SELECT 1 FROM core.departments GROUP BY organization_id, upper(code) HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'A company already has two departments with the same name or code; fix those first.';
    END IF;
END $$;
ALTER TABLE core.departments DROP CONSTRAINT IF EXISTS departments_name_key;
ALTER TABLE core.departments DROP CONSTRAINT IF EXISTS departments_code_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_departments_org_name ON core.departments (organization_id, lower(name));
CREATE UNIQUE INDEX IF NOT EXISTS uq_departments_org_code ON core.departments (organization_id, upper(code));
COMMIT;
