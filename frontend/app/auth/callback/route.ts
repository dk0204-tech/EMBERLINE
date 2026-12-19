import { NextResponse, type NextRequest } from 'next/server';
import type { EmailOtpType } from '@supabase/supabase-js';
import { createServerSupabase } from '@/lib/supabase/server';
import { sanitizeRedirect } from '@/lib/auth/redirect';

const EMAIL_OTP_TYPES = new Set(['signup', 'invite', 'magiclink', 'recovery', 'email_change', 'email']);

/** Handles PKCE code exchange and token_hash email links from Supabase Auth. */
export async function GET(request: NextRequest) {
  const { searchParams, origin } = request.nextUrl;
  const code = searchParams.get('code');
  const tokenHash = searchParams.get('token_hash');
  const rawType = searchParams.get('type') || '';
  const providerError = searchParams.get('error');
  const providerErrorCode = searchParams.get('error_code');

  const supabase = await createServerSupabase();
  if (!supabase) {
    return NextResponse.redirect(new URL('/sign-in?error=auth_not_configured', origin));
  }
  if (providerError || providerErrorCode) {
    return NextResponse.redirect(new URL('/sign-in?error=auth_callback_failed', origin));
  }

  let verified = false;
  if (code) {
    try {
      const { error } = await supabase.auth.exchangeCodeForSession(code);
      verified = !error;
    } catch {
      verified = false;
    }
  } else if (tokenHash && rawType) {
    if (!EMAIL_OTP_TYPES.has(rawType)) {
      return NextResponse.redirect(new URL('/sign-in?error=auth_callback_failed', origin));
    }
    try {
      const { error } = await supabase.auth.verifyOtp({
        token_hash: tokenHash,
        type: rawType as EmailOtpType,
      });
      verified = !error;
    } catch {
      verified = false;
    }
  }

  if (!verified) {
    return NextResponse.redirect(new URL('/sign-in?error=auth_callback_failed', origin));
  }

  const isRecovery = rawType === 'recovery';
  const next = isRecovery ? '/reset-password' : sanitizeRedirect(searchParams.get('next'), '/home');
  return NextResponse.redirect(new URL(next, origin));
}
