-- =====================================================================================
-- HRMS v8: Super Admin add-on for row-level security (one file, additive, safe to re-run)
-- Run once in hrms_db as postgres (or the owner of the tables), for example in pgAdmin's
-- Query Tool with "Execute script" (F5). It prints what it finds and what it did.
--
-- Why: your live rules only show rows whose organization_id equals
-- security.current_organization_id(), and that function returns NULL for an account with
-- no organization. The platform Super Admin has no organization, so today it cannot read
-- its own employee row (sign-in fails), cannot create a company's first admin, and nobody
-- can create or activate a license (platform.company_licenses is SELECT-only).
--
-- What it adds (nothing is dropped or changed):
--   * security.verified_context_user_id(): the same signed-context check your functions
--     use (HMAC-SHA256 of "user_id|10-digit time" with security.tenant_context_secret,
--     60-second window, core.hmac from pgcrypto).
--   * security.current_super_admin_id(): the employee id only when that verified user is
--     SUPER_ADMIN in BOTH core.users and core.employees, active and not locked. The role
--     always comes from the database, never from anything the browser sends.
--   * one extra policy per table in the list in step 2, for the Super Admin only. Your
--     tenant policies stay as they are; PostgreSQL ORs policies, so company users see
--     exactly what they saw before.
-- Not included on purpose: payroll, attendance, leave, performance, documents and other
-- company-internal data. The Super Admin manages companies, admins, licenses and billing.
--
-- To undo: DROP POLICY each rls_<table>_super_admin, then DROP FUNCTION
-- security.current_super_admin_id(), security.verified_context_user_id().
-- =====================================================================================

-- STEP 1 (read only): the Super Admin account(s) as they are today, before any change.
SELECT 'before' AS step, u.id AS user_id, u.email, u.role AS users_role, e.id AS employee_id,
       e.role AS employees_role, e.organization_id, e.is_active, u.is_locked
FROM core.users u JOIN core.employees e ON e.id = u.employee_id
WHERE upper(replace(u.role, ' ', '_')) LIKE '%SUPER%' OR upper(replace(e.role, ' ', '_')) LIKE '%SUPER%'
ORDER BY u.email;

-- STEP 2: the add-on (one transaction).
BEGIN;

CREATE OR REPLACE FUNCTION security.verified_context_user_id()
 RETURNS text
 LANGUAGE plpgsql
 STABLE
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'core', 'security'
AS $function$
DECLARE
    v_user_id TEXT := NULLIF(current_setting('app.user_id', TRUE), '');
    v_ts_text TEXT := NULLIF(current_setting('app.context_ts', TRUE), '');
    v_sig_text TEXT := NULLIF(current_setting('app.context_sig', TRUE), '');
    v_secret BYTEA;
BEGIN
    IF v_user_id IS NULL OR v_ts_text IS NULL OR v_sig_text IS NULL THEN
        RETURN NULL;
    END IF;
    IF v_ts_text !~ '^[0-9]{10}$' OR v_sig_text !~* '^[0-9a-f]{64}$' THEN
        RETURN NULL;
    END IF;
    IF abs(extract(epoch FROM clock_timestamp())::BIGINT - v_ts_text::BIGINT) > 60 THEN
        RETURN NULL;
    END IF;
    SELECT secret INTO v_secret FROM security.tenant_context_secret WHERE id = 1;
    IF v_secret IS NULL THEN
        RETURN NULL;
    END IF;
    IF core.hmac(convert_to(v_user_id || '|' || v_ts_text, 'UTF8'), v_secret, 'sha256')
       IS DISTINCT FROM decode(v_sig_text, 'hex') THEN
        RETURN NULL;
    END IF;
    RETURN v_user_id;
END;
$function$;

CREATE OR REPLACE FUNCTION security.current_super_admin_id()
 RETURNS text
 LANGUAGE sql
 STABLE
 SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'core', 'security'
AS $function$
    SELECT e.id
    FROM core.users u
    JOIN core.employees e ON e.id = u.employee_id
    WHERE u.id = security.verified_context_user_id()
      AND u.is_locked = 0
      AND e.is_active = 1
      AND upper(replace(trim(u.role), ' ', '_')) = 'SUPER_ADMIN'
      AND upper(replace(trim(e.role), ' ', '_')) = 'SUPER_ADMIN'
$function$;

REVOKE ALL ON FUNCTION security.verified_context_user_id() FROM PUBLIC;
REVOKE ALL ON FUNCTION security.current_super_admin_id() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION security.verified_context_user_id() TO hrms_app;
GRANT EXECUTE ON FUNCTION security.current_super_admin_id() TO hrms_app;

DO $$
DECLARE
    t TEXT;
    p TEXT;
BEGIN
    FOREACH t IN ARRAY ARRAY[
        'core.employees',                 -- own row at sign-in; each company's admin
        'core.users',                     -- create a company's first admin login
        'core.user_sessions',             -- the Super Admin's own sessions
        'core.user_settings',
        'core.login_audit',
        'core.audit_logs',
        'operations.audit_events',
        'operations.notifications',
        'core.notification_reads',
        'core.otp_codes',
        'core.challenge_tokens',
        'platform.company_licenses',      -- issue, activate, suspend and renew licenses
        'core.organization_subscriptions',
        'core.subscription_payments',
        'core.branches',
        'operations.support_tickets'
    ] LOOP
        IF to_regclass(t) IS NULL THEN
            RAISE NOTICE 'Skipped % (table not found)', t;
            CONTINUE;
        END IF;
        p := 'rls_' || split_part(t, '.', 2) || '_super_admin';
        IF NOT EXISTS (
            SELECT 1 FROM pg_policies
            WHERE schemaname = split_part(t, '.', 1) AND tablename = split_part(t, '.', 2) AND policyname = p
        ) THEN
            EXECUTE format(
                'CREATE POLICY %I ON %s AS PERMISSIVE FOR ALL TO hrms_app '
                'USING (security.current_super_admin_id() IS NOT NULL) '
                'WITH CHECK (security.current_super_admin_id() IS NOT NULL)',
                p, t);
        END IF;
    END LOOP;
END $$;

COMMIT;


-- STEP 3 (read only): checks.
-- 3a. The new policies (one per table in the list above).
SELECT 'policy' AS step, schemaname, tablename, policyname
FROM pg_policies WHERE policyname LIKE 'rls\_%\_super\_admin' ORDER BY 2, 3;

-- 3b. Your existing tenant policies are still there, unchanged.
SELECT 'existing policies kept' AS step, count(*) AS policies
FROM pg_policies WHERE policyname NOT LIKE 'rls\_%\_super\_admin';

-- 3c. Signs a context for each Super Admin exactly as the backend does and asks the new
--     function whether it recognises them. Nothing is written; settings are transaction-local.
DO $$
DECLARE
    r RECORD;
    v_ts TEXT;
    v_secret BYTEA;
    v_result TEXT;
BEGIN
    SELECT secret INTO v_secret FROM security.tenant_context_secret WHERE id = 1;
    IF v_secret IS NULL THEN
        RAISE NOTICE 'security.tenant_context_secret has no row with id = 1; signed context cannot work.';
        RETURN;
    END IF;
    FOR r IN
        SELECT u.id, u.email FROM core.users u JOIN core.employees e ON e.id = u.employee_id
        WHERE upper(replace(u.role, ' ', '_')) LIKE '%SUPER%' OR upper(replace(e.role, ' ', '_')) LIKE '%SUPER%'
    LOOP
        v_ts := lpad(extract(epoch FROM clock_timestamp())::BIGINT::TEXT, 10, '0');
        PERFORM set_config('app.user_id', r.id, true);
        PERFORM set_config('app.context_ts', v_ts, true);
        PERFORM set_config('app.context_sig',
            encode(core.hmac(convert_to(r.id || '|' || v_ts, 'UTF8'), v_secret, 'sha256'), 'hex'), true);
        v_result := security.current_super_admin_id();
        IF v_result IS NULL THEN
            RAISE NOTICE '% : NOT recognised. users.role and employees.role must both be SUPER_ADMIN, the account active (employees.is_active = 1) and not locked (users.is_locked = 0).', r.email;
        ELSE
            RAISE NOTICE '% : recognised as Super Admin (employee %).', r.email, v_result;
        END IF;
    END LOOP;
    PERFORM set_config('app.user_id', '', true);
END $$;
