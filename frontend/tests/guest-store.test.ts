import { beforeEach, describe, expect, it } from 'vitest';
import {
  GUEST_CONVERSATIONS_KEY,
  deriveTitle,
  loadConversations,
  loadGuestImages,
  renameConversation,
  removeConversation,
  saveConversations,
  saveGuestImages,
  upsertConversation,
  type GuestConversation,
} from '@/lib/guest-store';
import type { GeneratedImage } from '@/lib/types';

class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  clear() {
    this.data.clear();
  }
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  key(index: number) {
    return [...this.data.keys()][index] ?? null;
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
}

let storage: MemoryStorage;

const message = {
  id: 'm1',
  role: 'user' as const,
  content: 'Hello',
  createdAt: 1,
};

function conversation(id: string, title = 'Thread'): GuestConversation {
  return {
    id,
    title,
    updatedAt: new Date().toISOString(),
    messages: [message],
    remote: false,
  };
}

describe('guest conversation store', () => {
  beforeEach(() => {
    storage = new MemoryStorage();
  });

  it('starts empty', () => {
    expect(loadConversations(storage)).toEqual([]);
  });

  it('saves and loads conversations newest first', () => {
    saveConversations([conversation('a'), conversation('b')], storage);
    expect(loadConversations(storage).map((item) => item.id)).toEqual(['a', 'b']);
    expect(JSON.parse(storage.getItem(GUEST_CONVERSATIONS_KEY) || '[]')).toHaveLength(2);
  });

  it('upserts without duplicates', () => {
    const next = upsertConversation([conversation('a'), conversation('b')], conversation('a', 'Updated'));
    expect(next).toHaveLength(2);
    expect(next[0].title).toBe('Updated');
  });

  it('renames and removes', () => {
    const items = [conversation('a')];
    expect(renameConversation(items, 'a', '  New title  ')[0].title).toBe('New title');
    expect(removeConversation(items, 'a')).toEqual([]);
  });

  it('survives malformed storage', () => {
    storage.setItem(GUEST_CONVERSATIONS_KEY, '{not json');
    expect(loadConversations(storage)).toEqual([]);
    storage.setItem(GUEST_CONVERSATIONS_KEY, JSON.stringify([{ id: 1 }]));
    expect(loadConversations(storage)).toEqual([]);
  });

  it('derives a short title', () => {
    expect(deriveTitle('  hello   world ')).toBe('hello world');
    expect(deriveTitle('x'.repeat(100)).length).toBe(59);
    expect(deriveTitle('')).toBe('Image conversation');
  });
});

describe('guest image gallery', () => {
  beforeEach(() => {
    storage = new MemoryStorage();
  });

  it('keeps at most twelve images', () => {
    const images: GeneratedImage[] = Array.from({ length: 14 }, (_, index) => ({
      id: String(index),
      prompt: 'orb',
      image_base64: 'aGVsbG8=',
      mime: 'image/jpeg',
      width: 1024,
      height: 1024,
      model: 'flux',
      created_at: new Date().toISOString(),
    }));
    saveGuestImages(images, storage);
    expect(loadGuestImages(storage)).toHaveLength(12);
  });
});
