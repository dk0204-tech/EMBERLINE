import { NextResponse, type NextRequest } from 'next/server';
import type { EmailOtpType } from '@supabase/supabase-js';
import { createServerSupabase } from '@/lib/supabase/server';
import { sanitizeRedirect } from '@/lib/auth/redirect';

const EMAIL_OTP_TYPES = new Set(['signup', 'invite', 'magiclink', 'recovery', 'email_change', 'email']);

/**
 * Explicit confirmation endpoint for Supabase email templates that send
 * token_hash and type query parameters. Never trusts an email in the query.
 */
export async function GET(request: NextRequest) {
  const { searchParams, origin } = request.nextUrl;
  const tokenHash = searchParams.get('token_hash');
  const rawType = searchParams.get('type');
  if (!tokenHash || !rawType || !EMAIL_OTP_TYPES.has(rawType)) {
    return NextResponse.redirect(new URL('/sign-in?error=auth_callback_failed', origin));
  }
  const supabase = await createServerSupabase();
  if (!supabase) {
    return NextResponse.redirect(new URL('/sign-in?error=auth_not_configured', origin));
  }
  try {
    const { error } = await supabase.auth.verifyOtp({
      token_hash: tokenHash,
      type: rawType as EmailOtpType,
    });
    if (error) {
      return NextResponse.redirect(
        new URL(rawType === 'recovery' ? '/reset-password' : '/verify-email?status=error', origin),
      );
    }
  } catch {
    return NextResponse.redirect(
      new URL(rawType === 'recovery' ? '/reset-password' : '/verify-email?status=error', origin),
    );
  }
  const next = rawType === 'recovery' ? '/reset-password' : sanitizeRedirect(searchParams.get('next'), '/home');
  return NextResponse.redirect(new URL(next, origin));
}
