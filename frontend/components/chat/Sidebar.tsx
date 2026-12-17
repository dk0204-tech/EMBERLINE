'use client';

import Link from 'next/link';
import { useState } from 'react';
import {
  AudioLines,
  Boxes,
  Brain,
  Check,
  FileText,
  FlaskConical,
  FolderKanban,
  Home,
  Image as ImageIcon,
  Library,
  LogIn,
  LogOut,
  MessageSquarePlus,
  Pencil,
  Search,
  Settings,
  Trash2,
  Workflow,
  X,
} from 'lucide-react';
import { brand } from '@/lib/brand';
import { BrandMark } from '@/components/shared/BrandMark';
import type { ConversationSummary } from '@/lib/types';

export function Sidebar({
  open,
  onClose,
  conversations,
  activeId,
  search,
  onSearch,
  onNew,
  onSelect,
  onRename,
  onDelete,
  onSignIn,
  onSignOut,
  userEmail,
  authEnabled,
}: {
  open: boolean;
  onClose: () => void;
  conversations: ConversationSummary[];
  activeId: string | null;
  search: string;
  onSearch: (value: string) => void;
  onNew: () => void;
  onSelect: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void> | void;
  onDelete: (conversation: ConversationSummary) => void;
  onSignIn: () => void;
  onSignOut: () => void;
  userEmail?: string | null;
  authEnabled: boolean;
}) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');

  const filtered = conversations.filter((conversation) =>
    conversation.title.toLowerCase().includes(search.trim().toLowerCase()),
  );

  return (
    <>
      {open ? <div className="overlay !z-20 md:hidden" onClick={onClose} aria-hidden="true" /> : null}
      <aside className={`sidebar ${open ? 'open' : ''}`} aria-label="Conversation sidebar">
        <div className="sidebar-head">
          <Link href={userEmail ? '/home' : '/'} className="brand-link" aria-label={`${brand.name} home`}>
            <BrandMark size={24} />
            <span>{brand.name}</span>
          </Link>
          <button type="button" className="icon-btn mobile-only" onClick={onClose} aria-label="Close sidebar">
            <X size={16} />
          </button>
        </div>

        <div className="sidebar-nav">
          <button type="button" className="btn-primary w-full !justify-start !py-2.5 !text-xs" onClick={onNew}>
            <MessageSquarePlus size={14} />
            New chat
          </button>
          <label className="relative mt-2 block">
            <span className="sr-only">Search conversations</span>
            <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--faint)]" />
            <input
              value={search}
              onChange={(event) => onSearch(event.target.value)}
              placeholder="Search conversations"
              className="input !py-2 !pl-8 !text-xs"
            />
          </label>
        </div>

        <div className="sidebar-section">Recent</div>
        <div className="conv-list">
          {filtered.length === 0 ? (
            <p className="px-3 py-2 text-[0.72rem] leading-relaxed text-[var(--faint)]">
              {conversations.length === 0
                ? 'No conversations yet. Your first thread starts here.'
                : 'No conversation matches this search.'}
            </p>
          ) : null}
          {filtered.map((conversation) => (
            <div
              key={conversation.id}
              className={`conv-item ${activeId === conversation.id ? 'active' : ''}`}
              onClick={() => onSelect(conversation.id)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' || event.key === ' ') {
                  event.preventDefault();
                  onSelect(conversation.id);
                }
              }}
              role="button"
              tabIndex={0}
              aria-current={activeId === conversation.id ? 'true' : undefined}
            >
              {editingId === conversation.id ? (
                <form
                  className="flex w-full items-center gap-1"
                  onSubmit={(event) => {
                    event.preventDefault();
                    void onRename(conversation.id, draft);
                    setEditingId(null);
                  }}
                >
                  <input
                    autoFocus
                    className="input !py-1 !text-xs"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === 'Escape') setEditingId(null);
                    }}
                    onClick={(event) => event.stopPropagation()}
                    aria-label="Conversation title"
                  />
                  <button type="submit" className="icon-btn !h-6 !w-6" aria-label="Save title">
                    <Check size={12} />
                  </button>
                </form>
              ) : (
                <>
                  <span className="conv-title">{conversation.title}</span>
                  <span className="conv-actions">
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        setEditingId(conversation.id);
                        setDraft(conversation.title);
                      }}
                      aria-label={`Rename ${conversation.title}`}
                    >
                      <Pencil size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={(event) => {
                        event.stopPropagation();
                        onDelete(conversation);
                      }}
                      aria-label={`Delete ${conversation.title}`}
                    >
                      <Trash2 size={12} />
                    </button>
                  </span>
                </>
              )}
            </div>
          ))}
        </div>

        <div className="border-t border-[var(--hairline-soft)] p-2">
          <Link href="/home" className="side-link">
            <Home size={15} />
            Home
          </Link>
          <Link href="/projects" className="side-link">
            <FolderKanban size={15} />
            Projects
          </Link>
          <Link href="/prompts" className="side-link">
            <FileText size={15} />
            Prompt Studio
          </Link>
          <Link href="/workflows" className="side-link">
            <Workflow size={15} />
            Workflow Studio
          </Link>
          <Link href="/library" className="side-link">
            <Library size={15} />
            Knowledge Library
          </Link>
          <Link href="/memory" className="side-link">
            <Brain size={15} />
            Memory
          </Link>
          <Link href="/models" className="side-link">
            <Boxes size={15} />
            Model Hub
          </Link>
          <Link href="/forge" className="side-link">
            <FlaskConical size={15} />
            Model Forge
          </Link>
          <Link href="/images" className="side-link">
            <ImageIcon size={15} />
            Image Studio
          </Link>
          <Link href="/audio" className="side-link">
            <AudioLines size={15} />
            Audio
          </Link>
          <Link href="/settings" className="side-link">
            <Settings size={15} />
            Settings
          </Link>
          {authEnabled ? (
            userEmail ? (
              <div className="mt-1 flex items-center gap-2 rounded-lg px-2 py-2">
                <BrandMark size={20} />
                <span className="min-w-0 flex-1 truncate text-[0.7rem] text-[var(--muted)]" title={userEmail}>
                  {userEmail}
                </span>
                <button type="button" className="icon-btn" onClick={onSignOut} aria-label="Sign out" title="Sign out">
                  <LogOut size={13} />
                </button>
              </div>
            ) : (
              <button type="button" className="side-link" onClick={onSignIn}>
                <LogIn size={15} />
                Sign in to sync
              </button>
            )
          ) : (
            <p className="px-3 pb-2 pt-1 text-[0.62rem] leading-relaxed text-[var(--faint)]">
              Guest mode · history stays in this browser
            </p>
          )}
        </div>
      </aside>
    </>
  );
}
