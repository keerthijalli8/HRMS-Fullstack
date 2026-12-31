import { describe, it, expect } from 'vitest';
import { formatLoginError } from './loginErrors.js';

describe('BUG-10-09: formatLoginError', () => {
  it('maps invalid credentials and 401 to anti-enumerating friendly message', () => {
    expect(formatLoginError({ status: 401, code: 'INVALID_CREDENTIALS', message: 'Invalid credentials.' })).toBe(
      'Invalid email or password. Please try again.'
    );
    expect(formatLoginError({ status: 401, code: 'HTTP_401', message: 'Bad auth' })).toBe(
      'Invalid email or password. Please try again.'
    );
  });

  it('maps inactive, terminated, locked, and verification codes', () => {
    expect(formatLoginError({ status: 403, code: 'ACCOUNT_INACTIVE' })).toMatch(/inactive/i);
    expect(formatLoginError({ status: 403, code: 'TERMINATED' })).toMatch(/no longer active/i);
    expect(formatLoginError({ status: 403, code: 'ACCOUNT_LOCKED' })).toMatch(/locked/i);
    expect(formatLoginError({ status: 403, code: 'EMAIL_NOT_VERIFIED' })).toMatch(/verify your email/i);
  });

  it('maps 429, 5xx, network failure, and unexpected errors safely without leaking internals', () => {
    expect(formatLoginError({ status: 429 })).toMatch(/too many login attempts/i);
    expect(formatLoginError({ status: 500, message: 'psycopg2 OperationalError: secret=abc' })).toBe(
      'Something went wrong on our side. Please try again later.'
    );
    expect(formatLoginError({ message: 'Failed to fetch' })).toBe(
      'Unable to connect. Check your internet connection and try again.'
    );
    expect(formatLoginError({ status: 400, message: 'Traceback SQL stack' })).toBe(
      'Login failed. Please try again.'
    );
  });
});
