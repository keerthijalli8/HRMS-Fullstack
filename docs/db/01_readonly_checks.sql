-- HRMS v8: read-only checks for the existing hrms_db. Nothing here changes data or structure.
-- Run in pgAdmin (Query Tool) connected to hrms_db and send the results back.

-- 1. Row-level security: every table below has RLS enabled and forced. The ERD export did not include
--    the policies. If a table shows 0 policies, the app login will see no rows in it.
SELECT n.nspname AS schema, c.relname AS table_name,
       c.relrowsecurity AS rls_enabled, c.relforcerowsecurity AS rls_forced,
       (SELECT count(*) FROM pg_policies p WHERE p.schemaname = n.nspname AND p.tablename = c.relname) AS policies
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind = 'r'
  AND n.nspname IN ('core','workforce','payroll','operations','talent','it_assets','platform')
ORDER BY policies, schema, table_name;

-- 2. The functions the backend calls for signed tenant context and login lookup.
SELECT n.nspname, p.proname
FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'security' ORDER BY 2;

-- 3. The composite unique index that workforce.wfh_requests' foreign key needs (an ERD export leaves indexes out).
SELECT indexname, indexdef FROM pg_indexes
WHERE schemaname = 'core' AND tablename = 'employees';

-- 4. Rights of the login the backend will use. Replace hrms_app with that login's name.
SELECT table_schema, table_name,
       has_table_privilege('hrms_app', format('%I.%I', table_schema, table_name), 'SELECT,INSERT,UPDATE,DELETE') AS crud_ok
FROM information_schema.tables
WHERE table_schema IN ('core','workforce','payroll','operations','talent','it_assets','platform')
ORDER BY crud_ok, 1, 2;

-- 5. Demo and test accounts that should not exist in a live database.
SELECT id, email, role FROM core.users
WHERE email ILIKE '%@company.in' OR email ILIKE 'lokeshkumarduba%' ORDER BY email;
