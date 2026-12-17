'use client';

import { useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import {
  AudioLines,
  Boxes,
  Brain,
  ChevronLeft,
  ChevronRight,
  FileText,
  FlaskConical,
  FolderKanban,
  Gauge,
  Home,
  Image as ImageIcon,
  Library,
  LogOut,
  Menu,
  MessageSquarePlus,
  Search,
  Settings,
  UserRound,
  Workflow,
  X,
} from 'lucide-react';
import { BrandMark } from '@/components/shared/BrandMark';
import { useAuth } from '@/hooks/useAuth';
import { phase11Api } from '@/lib/phase11-api';
import { initials } from '@/lib/phase11-format';
import type { SearchResultItem } from '@/lib/phase11';

interface NavItem {
  key: string;
  label: string;
  href: string;
  icon: typeof Home;
  guest?: boolean;
}

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: 'Workspace',
    items: [
      { key: 'home', label: 'Home', href: '/home', icon: Home },
      { key: 'chat', label: 'Chat', href: '/chat', icon: MessageSquarePlus },
      { key: 'projects', label: 'Projects', href: '/projects', icon: FolderKanban },
      { key: 'library', label: 'Knowledge Library', href: '/library', icon: Library },
      { key: 'memory', label: 'Memory', href: '/memory', icon: Brain },
    ],
  },
  {
    label: 'Studio',
    items: [
      { key: 'prompts', label: 'Prompt Studio', href: '/prompts', icon: FileText },
      { key: 'workflows', label: 'Workflow Studio', href: '/workflows', icon: Workflow },
      { key: 'images', label: 'Image Studio', href: '/images', icon: ImageIcon },
      { key: 'audio', label: 'Audio', href: '/audio', icon: AudioLines },
    ],
  },
  {
    label: 'Models',
    items: [
      { key: 'models', label: 'Model Hub', href: '/models', icon: Boxes },
      { key: 'forge', label: 'Model Forge', href: '/forge', icon: FlaskConical },
      { key: 'evaluations', label: 'Evaluations', href: '/forge?tab=evaluations', icon: Gauge },
    ],
  },
  {
    label: 'Account',
    items: [
      { key: 'account', label: 'Account', href: '/account', icon: UserRound },
      { key: 'settings', label: 'Settings', href: '/settings', icon: Settings },
    ],
  },
];

function resultHref(result: SearchResultItem): string {
  if (result.type === 'project') return `/projects/${result.id}`;
  if (result.type === 'prompt') return `/prompts?prompt=${result.id}`;
  if (result.type === 'document') return '/library';
  const conversation = result as SearchResultItem & { project_id?: string | null };
  return conversation.project_id ? `/chat?project=${conversation.project_id}` : '/chat';
}

function SearchBox({ token }: { token: string | null }) {
  const router = useRouter();
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<SearchResultItem[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const wrapperRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!token || query.trim().length < 2) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      setResults([]);
      setError(null);
      return;
    }
    const handle = window.setTimeout(() => {
      setLoading(true);
      phase11Api
        .search(query, token, 8, 0)
        .then((data) => {
          setResults(data.results);
          setError(null);
          setOpen(true);
        })
        .catch(() => {
          setResults([]);
          setError('Search is unavailable right now.');
        })
        .finally(() => setLoading(false));
    }, 320);
    return () => window.clearTimeout(handle);
  }, [query, token]);

  useEffect(() => {
    const onPointerDown = (event: MouseEvent) => {
      if (!wrapperRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, []);

  return (
    <div className="ws-search" ref={wrapperRef}>
      <Search size={14} aria-hidden="true" />
      <input
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        onFocus={() => query.trim().length >= 2 && setOpen(true)}
        onKeyDown={(event) => {
          if (event.key === 'Escape') setOpen(false);
          if (event.key === 'Enter' && query.trim()) {
            setOpen(false);
            router.push('/library');
          }
        }}
        placeholder="Search workspace"
        aria-label="Search conversations, projects, prompts and documents"
      />
      {open && query.trim().length >= 2 ? (
        <div className="ws-search-pop" role="listbox" aria-label="Search results">
          {loading ? <p className="px-2 py-2 text-[0.7rem] text-[var(--muted)]">Searching…</p> : null}
          {!loading && error ? <p className="px-2 py-2 text-[0.7rem] text-[#f0b4a6]">{error}</p> : null}
          {!loading && !error && results.length === 0 ? (
            <p className="px-2 py-2 text-[0.7rem] text-[var(--muted)]">No owned results match this search.</p>
          ) : null}
          {results.map((result) => (
            <button
              key={`${result.type}-${result.id}`}
              type="button"
              role="option"
              aria-selected={false}
              onClick={() => {
                setOpen(false);
                router.push(resultHref(result));
              }}
            >
              <strong>
                <span className="ws-badge" style={{ marginRight: '0.4rem' }}>{result.type}</span>
                {result.title}
              </strong>
              {result.snippet ? <span>{result.snippet}</span> : null}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function AppShell({
  active,
  title,
  subtitle,
  actions,
  children,
  bare = false,
}: {
  active: string;
  title: string;
  subtitle?: string;
  actions?: ReactNode;
  children: ReactNode;
  bare?: boolean;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const { user, token, ready, enabled, refreshSession, signOut } = useAuth();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileName, setProfileName] = useState<string | null>(null);
  const [sessionBusy, setSessionBusy] = useState(false);

  useEffect(() => {
    if (!token) return;
    let mounted = true;
    phase11Api
      .profile(token)
      .then((data) => {
        if (mounted) setProfileName(data.profile.display_name);
      })
      .catch(() => undefined);
    return () => {
      mounted = false;
    };
  }, [token]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
    setMobileOpen(false);
  }, [pathname]);

  const displayName = profileName || user?.email?.split('@')[0] || 'Account';
  const email = user?.email || '';

  const navGroups = useMemo(() => NAV_GROUPS, []);

  const handleSignOut = async () => {
    await signOut();
    router.replace('/sign-in?signed_out=1');
    router.refresh();
  };

  const retrySession = async () => {
    setSessionBusy(true);
    await refreshSession();
    setSessionBusy(false);
    router.refresh();
  };

  const content =
    enabled && ready && !user ? (
      <div className="ws-content">
        <div className="ws-card" style={{ maxWidth: '560px', margin: '3rem auto' }}>
          <span className="ws-eyebrow">Session</span>
          <h2 style={{ fontSize: '1.3rem' }}>Your session needs attention</h2>
          <p className="ws-muted" style={{ marginTop: '0.5rem' }}>
            The server verified your session, but the browser could not restore it. Refresh the
            session or sign in again. No private data is loaded until a valid session exists.
          </p>
          <div className="ws-row" style={{ marginTop: '1rem' }}>
            <button type="button" className="ws-btn primary" onClick={() => void retrySession()} disabled={sessionBusy}>
              {sessionBusy ? 'Refreshing…' : 'Refresh session'}
            </button>
            <Link
              href={`/sign-in?next=${encodeURIComponent(pathname || '/home')}`}
              className="ws-btn"
              style={{ textDecoration: 'none' }}
            >
              Sign in again
            </Link>
          </div>
        </div>
      </div>
    ) : (
      children
    );

  if (bare) {
    return <div className="ws-shell">{content}</div>;
  }

  return (
    <div className="ws-shell">
      {mobileOpen ? (
        <div className="ws-overlay" onClick={() => setMobileOpen(false)} aria-hidden="true" />
      ) : null}
      <aside
        className={`ws-sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}
        aria-label="Workspace navigation"
      >
        <div className="ws-side-head">
          <Link href="/home" className="brand-link" aria-label="Emberline home">
            <BrandMark size={24} />
            <span>Emberline</span>
          </Link>
          <button
            type="button"
            className="icon-btn ws-collapse-btn"
            onClick={() => setCollapsed((value) => !value)}
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
          </button>
          <button
            type="button"
            className="icon-btn ws-mobile-only"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation"
          >
            <X size={16} />
          </button>
        </div>

        <nav className="ws-nav">
          {navGroups.map((group) => (
            <div key={group.label} style={{ display: 'contents' }}>
              <span className="ws-nav-label">{group.label}</span>
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive = active === item.key;
                return (
                  <Link
                    key={item.key}
                    href={item.href}
                    className={isActive ? 'active' : ''}
                    aria-current={isActive ? 'page' : undefined}
                    title={item.label}
                  >
                    <Icon size={15} />
                    <span className="ws-nav-item-label">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="ws-side-foot">
          <div className="ws-user">
            <span className="ws-avatar" aria-hidden="true">
              {initials(profileName || email)}
            </span>
            <div className="ws-user-meta">
              <strong title={displayName}>{displayName}</strong>
              <span title={email}>{email || 'Signed in'}</span>
            </div>
            <button
              type="button"
              className="icon-btn"
              onClick={() => void handleSignOut()}
              aria-label="Sign out"
              title="Sign out"
            >
              <LogOut size={14} />
            </button>
          </div>
        </div>
      </aside>

      <div className="ws-main">
        <header className="ws-topbar">
          <button
            type="button"
            className="icon-btn ws-mobile-only"
            onClick={() => setMobileOpen(true)}
            aria-label="Open navigation"
          >
            <Menu size={17} />
          </button>
          <div className="ws-topbar-title">
            <strong>{title}</strong>
            {subtitle ? <span>{subtitle}</span> : null}
          </div>
          <SearchBox token={token} />
          {actions ? <div className="ws-row">{actions}</div> : null}
        </header>
        {content}
      </div>
    </div>
  );
}
