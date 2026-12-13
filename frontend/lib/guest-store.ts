import type { ChatMessage, ConversationSummary, GeneratedImage } from './types';

export const GUEST_CONVERSATIONS_KEY = 'emberline.guest.conversations.v1';
export const GUEST_IMAGES_KEY = 'emberline.guest.images.v1';
export const SETTINGS_KEY = 'emberline.settings.v1';

export interface GuestConversation extends ConversationSummary {
  messages: ChatMessage[];
}

function storageOf(storage?: Storage): Storage | null {
  if (storage) return storage;
  if (typeof window === 'undefined') return null;
  return window.localStorage;
}

export function loadConversations(storage?: Storage): GuestConversation[] {
  const store = storageOf(storage);
  if (!store) return [];
  try {
    const parsed = JSON.parse(store.getItem(GUEST_CONVERSATIONS_KEY) || '[]') as GuestConversation[];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((item) => item && typeof item.id === 'string' && Array.isArray(item.messages));
  } catch {
    return [];
  }
}

export function saveConversations(items: GuestConversation[], storage?: Storage): void {
  const store = storageOf(storage);
  if (!store) return;
  try {
    store.setItem(GUEST_CONVERSATIONS_KEY, JSON.stringify(items.slice(0, 50)));
  } catch {
    /* storage can be full or blocked; the app keeps working in memory */
  }
}

export function upsertConversation(
  items: GuestConversation[],
  conversation: GuestConversation,
): GuestConversation[] {
  const rest = items.filter((item) => item.id !== conversation.id);
  return [conversation, ...rest].slice(0, 50);
}

export function removeConversation(items: GuestConversation[], id: string): GuestConversation[] {
  return items.filter((item) => item.id !== id);
}

export function renameConversation(items: GuestConversation[], id: string, title: string): GuestConversation[] {
  return items.map((item) => (item.id === id ? { ...item, title: title.trim().slice(0, 160) } : item));
}

export function loadGuestImages(storage?: Storage): GeneratedImage[] {
  const store = storageOf(storage);
  if (!store) return [];
  try {
    const parsed = JSON.parse(store.getItem(GUEST_IMAGES_KEY) || '[]') as GeneratedImage[];
    return Array.isArray(parsed) ? parsed.slice(0, 12) : [];
  } catch {
    return [];
  }
}

export function saveGuestImages(images: GeneratedImage[], storage?: Storage): void {
  const store = storageOf(storage);
  if (!store) return;
  try {
    store.setItem(GUEST_IMAGES_KEY, JSON.stringify(images.slice(0, 12)));
  } catch {
    /* keep only the newest image when storage is tight */
    try {
      store.setItem(GUEST_IMAGES_KEY, JSON.stringify(images.slice(0, 1)));
    } catch {
      /* ignore */
    }
  }
}

const DB_NAME = 'emberline-guest';
const DB_VERSION = 1;
const IMAGE_STORE = 'images';

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  return new Promise((resolve) => {
    const request = indexedDB.open(DB_NAME, DB_VERSION);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(IMAGE_STORE)) {
        db.createObjectStore(IMAGE_STORE, { keyPath: 'id' });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
}

function transaction<T>(db: IDBDatabase, mode: IDBTransactionMode, run: (store: IDBObjectStore) => IDBRequest<T>): Promise<T | null> {
  return new Promise((resolve) => {
    const tx = db.transaction(IMAGE_STORE, mode);
    const request = run(tx.objectStore(IMAGE_STORE));
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
    tx.onabort = () => resolve(null);
  });
}

function base64ToBlob(base64: string, mime: string): Blob | null {
  try {
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    return new Blob([bytes], { type: mime || 'image/jpeg' });
  } catch {
    return null;
  }
}

/** Load guest images from IndexedDB, migrating any legacy localStorage payload. */
export async function loadGuestImagesAsync(): Promise<GeneratedImage[]> {
  const db = await openDb();
  if (!db) return loadGuestImages();
  const rows = (await transaction<GuestImageRow[]>(db, 'readonly', (store) => store.getAll())) ?? [];
  db.close();
  if (rows.length === 0) {
    const legacy = loadGuestImages();
    if (legacy.length) {
      await saveGuestImagesAsync(legacy);
      try {
        window.localStorage.removeItem(GUEST_IMAGES_KEY);
      } catch {
        /* ignore */
      }
      return legacy;
    }
  }
  return rows
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
    .slice(0, 12)
    .map((row) => ({
      ...row.image,
      image_base64: null,
      image_url: row.blob ? URL.createObjectURL(row.blob) : row.image.image_url,
    }));
}

interface GuestImageRow {
  id: string;
  created_at: string;
  image: GeneratedImage;
  blob: Blob | null;
}

/** Store guest images as blobs in IndexedDB. Returns false when the quota is full. */
export async function saveGuestImagesAsync(images: GeneratedImage[]): Promise<boolean> {
  const db = await openDb();
  if (!db) {
    saveGuestImages(images);
    return true;
  }
  const rows: GuestImageRow[] = images.slice(0, 12).map((image) => {
    const blob = image.image_base64 ? base64ToBlob(image.image_base64, image.mime) : null;
    return {
      id: image.id,
      created_at: image.created_at,
      image: { ...image, image_base64: null, image_url: null },
      blob,
    };
  });
  const clear = await transaction<undefined>(db, 'readwrite', (store) => store.clear());
  if (clear === null) {
    db.close();
    return false;
  }
  for (const row of rows) {
    const result = await transaction<IDBValidKey>(db, 'readwrite', (store) => store.put(row));
    if (result === null) {
      db.close();
      return false;
    }
  }
  db.close();
  return true;
}

export async function deleteGuestImageAsync(id: string): Promise<void> {
  const db = await openDb();
  if (!db) return;
  await transaction<undefined>(db, 'readwrite', (store) => store.delete(id));
  db.close();
}

export function deriveTitle(text: string): string {
  const clean = text.replace(/\s+/g, ' ').trim();
  if (!clean) return 'Image conversation';
  return clean.length > 56 ? `${clean.slice(0, 56)}...` : clean;
}

export function newId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID();
  return `id-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
