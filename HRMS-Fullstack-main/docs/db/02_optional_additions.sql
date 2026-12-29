-- HRMS v8: optional additions only. No table is dropped or altered and no row is changed.
-- The backend creates these itself on start when its login has DDL rights; run this file only if it does not.
-- Every statement is safe to run more than once.

-- Stops two active suspensions for the same employee from overlapping.
CREATE EXTENSION IF NOT EXISTS btree_gist;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'excl_no_overlapping_active_suspension') THEN
        ALTER TABLE core.employee_restrictions
        ADD CONSTRAINT excl_no_overlapping_active_suspension
        EXCLUDE USING gist (employee_id WITH =, daterange(start_date, end_date, '[]') WITH &&)
        WHERE (status = 'ACTIVE' AND type = 'SUSPENSION');
    END IF;
END $$;

-- Only one pending access request per action.
CREATE UNIQUE INDEX IF NOT EXISTS idx_access_pending_request
    ON operations.employee_access_requests (action_id, request_type)
    WHERE approval_status = 'PENDING';
