-- HRMS v11: run once, as postgres, before starting the v11 backend against an existing database.
-- No employee, leave, attendance or payroll row is changed.

-- 1. Earlier versions copied sign-in tokens and personal records from each browser into the
--    company's shared settings, where every signed-in person of that company received them.
--    Delete those copies. v11 never writes them again.
BEGIN;
DELETE FROM operations.dashboard_state
 WHERE store_key LIKE '%hrms_refresh_jwt'
    OR store_key LIKE '%hrms_face_jwt';
COMMIT;
-- Then change JWT_SECRET in backend/.env. That ends every old session, including any copied token.

-- 2. Shift codes (GEN, MOR, ...) only need to be unique inside one company. Today they are unique
--    across all companies, so the second company cannot get the standard shifts.
BEGIN;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM workforce.shifts GROUP BY tenant_id, code HAVING count(*) > 1) THEN
        RAISE EXCEPTION 'A company already has two shifts with the same code; fix those first.';
    END IF;
END $$;
ALTER TABLE workforce.shifts DROP CONSTRAINT IF EXISTS shifts_code_key;
CREATE UNIQUE INDEX IF NOT EXISTS uq_shifts_tenant_code ON workforce.shifts (tenant_id, code);
COMMIT;
