import { NextResponse, type NextRequest } from 'next/server';
import { createServerSupabase } from '@/lib/supabase/server';

/** Server-side sign-out: clears Supabase cookies through @supabase/ssr. POST only. */
export async function POST(request: NextRequest) {
  const supabase = await createServerSupabase();
  if (supabase) {
    try {
      await supabase.auth.signOut();
    } catch {
      /* the redirect still clears the local browser session as far as possible */
    }
  }
  return NextResponse.redirect(new URL('/sign-in?signed_out=1', request.url), { status: 303 });
}
