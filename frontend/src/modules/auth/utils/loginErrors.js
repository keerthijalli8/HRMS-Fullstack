/**
 * Map authentication API errors to safe, user-friendly, anti-enumerating messages.
 * Never exposes raw server tracebacks, SQL details, JWT metadata, or secrets.
 */
export function formatLoginError(err) {
  const code = String(err?.code || err?.data?.code || '').trim().toUpperCase();
  const status = Number(err?.status || 0);
  const rawMessage = String(err?.message || '');

  if (code === 'INVALID_CREDENTIALS' || (status === 401 && !code) || code === 'HTTP_401') {
    return 'Invalid email or password. Please try again.';
  }
  if (code === 'ACCOUNT_INACTIVE') {
    return 'Your account is inactive. Contact your HR/Admin team.';
  }
  if (code === 'TERMINATED' || code === 'ACCOUNT_TERMINATED') {
    return 'Your account is no longer active. Contact HR/Admin if you believe this is incorrect.';
  }
  if (code === 'ACCOUNT_LOCKED') {
    return 'Your account is locked. Contact your HR/Admin team.';
  }
  if (code === 'EMAIL_NOT_VERIFIED' || code === 'EMAIL_VERIFICATION_REQUIRED') {
    return 'Please verify your email before signing in.';
  }
  if (status === 429 || code === 'RATE_LIMITED') {
    return 'Too many login attempts. Please wait before trying again.';
  }
  if (status >= 500) {
    return 'Something went wrong on our side. Please try again later.';
  }
  if (!status && /failed to fetch|network|offline|unreachable/i.test(rawMessage)) {
    return 'Unable to connect. Check your internet connection and try again.';
  }
  return 'Login failed. Please try again.';
}
