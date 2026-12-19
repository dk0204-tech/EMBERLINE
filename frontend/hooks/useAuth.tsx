'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { Provider, User } from '@supabase/supabase-js';
import { getSupabase, supabaseConfigured } from '@/lib/supabase';
import { friendlyAuthError } from '@/lib/auth/errors';

export interface SignUpOptions {
  emailRedirectTo?: string;
  displayName?: string;
}

interface AuthResult {
  error?: string;
  message?: string;
  session?: boolean;
}

interface AuthContextValue {
  user: User | null;
  token: string | null;
  ready: boolean;
  enabled: boolean;
  signIn: (email: string, password: string) => Promise<AuthResult>;
  signUp: (email: string, password: string, options?: SignUpOptions) => Promise<AuthResult>;
  signInWithOAuth: (provider: Provider, redirectTo?: string) => Promise<AuthResult>;
  sendPasswordReset: (email: string, redirectTo?: string) => Promise<AuthResult>;
  updatePassword: (password: string) => Promise<AuthResult>;
  resendVerification: (email: string, emailRedirectTo?: string) => Promise<AuthResult>;
  refreshSession: () => Promise<boolean>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [ready, setReady] = useState(!supabaseConfigured());
  const enabled = supabaseConfigured();

  useEffect(() => {
    const supabase = getSupabase();
    if (!supabase) return;
    let active = true;
    supabase.auth
      .getSession()
      .then(({ data }) => {
        if (!active) return;
        setUser(data.session?.user ?? null);
        setToken(data.session?.access_token ?? null);
        setReady(true);
      })
      .catch(() => {
        if (active) setReady(true);
      });
    const { data } = supabase.auth.onAuthStateChange((_event, session) => {
      setUser(session?.user ?? null);
      setToken(session?.access_token ?? null);
      setReady(true);
    });
    return () => {
      active = false;
      data.subscription.unsubscribe();
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string): Promise<AuthResult> => {
    const supabase = getSupabase();
    if (!supabase) return { error: 'Authentication is not configured.' };
    try {
      const { error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
      return error ? { error: friendlyAuthError(error) } : {};
    } catch (error) {
      return { error: friendlyAuthError(error as Error) };
    }
  }, []);

  const signUp = useCallback(
    async (email: string, password: string, options?: SignUpOptions): Promise<AuthResult> => {
      const supabase = getSupabase();
      if (!supabase) return { error: 'Authentication is not configured.' };
      try {
        const { data, error } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            emailRedirectTo: options?.emailRedirectTo,
            data: options?.displayName ? { display_name: options.displayName } : undefined,
          },
        });
        if (error) return { error: friendlyAuthError(error) };
        if (!data.session) {
          return {
            message: 'Check your email to confirm the account, then sign in.',
            session: false,
          };
        }
        return { session: true };
      } catch (error) {
        return { error: friendlyAuthError(error as Error) };
      }
    },
    [],
  );

  const signInWithOAuth = useCallback(
    async (provider: Provider, redirectTo?: string): Promise<AuthResult> => {
      const supabase = getSupabase();
      if (!supabase) return { error: 'Authentication is not configured.' };
      try {
        const { error } = await supabase.auth.signInWithOAuth({
          provider,
          options: { redirectTo },
        });
        return error ? { error: friendlyAuthError(error) } : {};
      } catch (error) {
        return { error: friendlyAuthError(error as Error) };
      }
    },
    [],
  );

  const sendPasswordReset = useCallback(
    async (email: string, redirectTo?: string): Promise<AuthResult> => {
      const supabase = getSupabase();
      if (!supabase) return { error: 'Authentication is not configured.' };
      try {
        const { error } = await supabase.auth.resetPasswordForEmail(email.trim(), {
          redirectTo,
        });
        if (error) return { error: friendlyAuthError(error) };
        return {
          message: 'If an account exists for that email, a password reset link is on its way.',
        };
      } catch (error) {
        return { error: friendlyAuthError(error as Error) };
      }
    },
    [],
  );

  const updatePassword = useCallback(async (password: string): Promise<AuthResult> => {
    const supabase = getSupabase();
    if (!supabase) return { error: 'Authentication is not configured.' };
    try {
      const { error } = await supabase.auth.updateUser({ password });
      return error ? { error: friendlyAuthError(error) } : { message: 'Your password was updated.' };
    } catch (error) {
      return { error: friendlyAuthError(error as Error) };
    }
  }, []);

  const resendVerification = useCallback(
    async (email: string, emailRedirectTo?: string): Promise<AuthResult> => {
      const supabase = getSupabase();
      if (!supabase) return { error: 'Authentication is not configured.' };
      try {
        const { error } = await supabase.auth.resend({
          type: 'signup',
          email: email.trim(),
          options: { emailRedirectTo },
        });
        if (error) return { error: friendlyAuthError(error) };
        return { message: 'A new confirmation email was sent. Check your inbox.' };
      } catch (error) {
        return { error: friendlyAuthError(error as Error) };
      }
    },
    [],
  );

  const refreshSession = useCallback(async (): Promise<boolean> => {
    const supabase = getSupabase();
    if (!supabase) return false;
    try {
      const { data, error } = await supabase.auth.refreshSession();
      if (error || !data.session) return false;
      setUser(data.session.user);
      setToken(data.session.access_token);
      return true;
    } catch {
      return false;
    }
  }, []);

  const signOut = useCallback(async () => {
    try {
      await getSupabase()?.auth.signOut();
    } catch {
      /* local session state is cleared by the auth listener when possible */
    }
    setUser(null);
    setToken(null);
  }, []);

  const value = useMemo(
    () => ({
      user,
      token,
      ready,
      enabled,
      signIn,
      signUp,
      signInWithOAuth,
      sendPasswordReset,
      updatePassword,
      resendVerification,
      refreshSession,
      signOut,
    }),
    [
      user,
      token,
      ready,
      enabled,
      signIn,
      signUp,
      signInWithOAuth,
      sendPasswordReset,
      updatePassword,
      resendVerification,
      refreshSession,
      signOut,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used inside AuthProvider');
  return context;
}
