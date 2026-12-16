/** Friendly, non-disclosing authentication error messages. */

export interface AuthErrorLike {
  message?: string;
  code?: string;
  status?: number;
  name?: string;
}

export function friendlyAuthError(input: AuthErrorLike | string | null | undefined): string {
  const error: AuthErrorLike =
    typeof input === 'string' ? { message: input } : input ?? {};
  const message = (error.message || '').toLowerCase();
  const code = (error.code || '').toLowerCase();
  const status = error.status ?? 0;

  if (
    error.name === 'AuthRetryableFetchError' ||
    message.includes('failed to fetch') ||
    message.includes('network') ||
    message.includes('fetch failed')
  ) {
    return 'Cannot reach the authentication service. Check your connection and try again.';
  }
  if (code.includes('invalid_credentials') || message.includes('invalid login credentials')) {
    return 'Email or password is incorrect.';
  }
  if (code.includes('email_not_confirmed') || message.includes('email not confirmed')) {
    return 'Verify your email address before signing in. Check your inbox for the confirmation link.';
  }
  if (
    code.includes('user_already_exists') ||
    code.includes('email_exists') ||
    message.includes('already registered') ||
    message.includes('already been registered')
  ) {
    return 'An account with this email may already exist. Try signing in or reset your password.';
  }
  if (code.includes('weak_password') || message.includes('password should be')) {
    return 'Choose a stronger password with at least 8 characters.';
  }
  if (
    code.includes('over_email_send_rate_limit') ||
    code.includes('over_request_rate_limit') ||
    status === 429 ||
    message.includes('rate limit') ||
    message.includes('too many')
  ) {
    return 'Too many attempts. Wait a minute and try again.';
  }
  if (code.includes('otp_expired') || message.includes('expired') || message.includes('invalid token')) {
    return 'This link is invalid or has expired. Request a new one and try again.';
  }
  if (code.includes('same_password') || message.includes('should be different')) {
    return 'Choose a new password that is different from the current one.';
  }
  if (message.includes('signups not allowed') || message.includes('signup is disabled')) {
    return 'New account creation is disabled on this deployment.';
  }
  if (message.includes('auth session missing') || message.includes('session')) {
    return 'Your session has expired. Sign in again to continue.';
  }
  return 'We could not complete that request. Try again in a moment.';
}

export function validateEmail(value: string): string | null {
  const email = value.trim();
  if (!email) return 'Enter your email address.';
  if (email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return 'Enter a valid email address.';
  }
  return null;
}

export function validatePassword(value: string, requireStrength = false): string | null {
  if (!value) return 'Enter your password.';
  if (requireStrength) {
    if (value.length < 8) return 'Use at least 8 characters.';
    if (value.length > 128) return 'Use 128 characters or fewer.';
    if (!/[A-Za-z]/.test(value) || !/\d/.test(value)) {
      return 'Use at least one letter and one number.';
    }
  }
  return null;
}
