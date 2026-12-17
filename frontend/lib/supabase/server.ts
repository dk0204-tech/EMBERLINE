import { cookies } from 'next/headers';
import { createServerClient, type CookieOptions } from '@supabase/ssr';
import type { SupabaseClient, User } from '@supabase/supabase-js';

export function serverSupabaseConfigured(): boolean {
  return Boolean(
    process.env.NEXT_PUBLIC_SUPABASE_URL && process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY,
  );
}

/**
 * Cookie-based Supabase client for Server Components, Route Handlers and
 * Server Actions. Uses only the public anon key. Never import service-role
 * credentials into this module or any browser bundle.
 */
export async function createServerSupabase(): Promise<SupabaseClient | null> {
  if (!serverSupabaseConfigured()) return null;
  const cookieStore = await cookies();
  return createServerClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL as string,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY as string,
    {
      cookies: {
        getAll() {
          return cookieStore.getAll();
        },
        setAll(cookiesToSet: { name: string; value: string; options: CookieOptions }[]) {
          try {
            cookiesToSet.forEach(({ name, value, options }) => {
              cookieStore.set(name, value, options);
            });
          } catch {
            // Called from a Server Component render: proxy.ts refreshes cookies.
          }
        },
      },
    },
  );
}

/** Verify the current session with Supabase Auth (network-verified, not cookie trust). */
export async function getServerUser(): Promise<{ user: User | null; configured: boolean }> {
  const supabase = await createServerSupabase();
  if (!supabase) return { user: null, configured: false };
  try {
    const { data, error } = await supabase.auth.getUser();
    if (error) return { user: null, configured: true };
    return { user: data.user ?? null, configured: true };
  } catch {
    return { user: null, configured: true };
  }
}
