export const brand = {
  name: 'Emberline',
  shortName: 'Emberline',
  creator: 'Puneeth Ram',
  owner: 'Puneeth Ram',
  tagline: 'Intelligence, without boundaries.',
  brandLine: 'Intelligence, without boundaries.',
  description:
    'An independent multimodal AI workspace that brings together multiple AI models, intelligent orchestration, web research, documents, audio, image generation and model-development tools.',
  productName: 'Emberline Studio',
  email: 'hello@emberline.example',
  social: '@emberline',
} as const;

export const productLinks = [
  { label: 'Workspace', href: '/chat' },
  { label: 'Image Studio', href: '/images' },
  { label: 'Settings', href: '/settings' },
] as const;

/** Exact deterministic answer for creator/owner questions (mirror of the server). */
export const CREATOR_ANSWER = 'I was created by Puneeth Ram.';

const CREATOR_PATTERNS = new Set([
  'who created you',
  'who made you',
  'who built you',
  'who developed you',
  'who is your creator',
  'who is your owner',
  'who created emberline',
  'who made emberline',
  'who built emberline',
  'who developed emberline',
  'who founded emberline',
  'who owns emberline',
  'who is behind emberline',
  'who is behind you',
  'who is behind me',
  'who is the creator of emberline',
  'who is the developer of emberline',
  'who is the founder of emberline',
  'who is the owner of emberline',
  'who is the developer behind emberline',
  'who is the founder of this product',
  'who created this product',
  'who made this product',
  'who built this product',
  'who developed this product',
  'who founded this product',
  'who owns this product',
  'who is the creator of this product',
  'who is the developer of this product',
  'who is the owner of this product',
  'who is behind this product',
  'who is your founder',
  'who created me',
  'who made me',
  'who built me',
]);

const CREATOR_QUESTION_RES = [
  /^who (?:created|made|built|developed|founded|owns) (?:emberline|this product|this app|this platform|you|me)$/,
  /^who is (?:the )?(?:creator|developer|founder|owner|maker) (?:of|behind) (?:emberline|this product|this app|this platform|you|me)$/,
  /^who is (?:your|emberline'?s) (?:creator|developer|founder|owner|maker)$/,
  /^who is behind (?:emberline|this product|this app|this platform|you|me)$/,
];

function normalizeCreatorQuestion(text: string): string {
  return (text || '').toLowerCase().trim().replace(/[.!,?]+$/, '').replace(/\s+/g, ' ');
}

/** True only for questions about who created Emberline, never third-party provenance. */
export function isCreatorQuestion(text: string): boolean {
  const normalized = normalizeCreatorQuestion(text);
  if (!normalized) return false;
  if (CREATOR_PATTERNS.has(normalized)) return true;
  return CREATOR_QUESTION_RES.some((pattern) => pattern.test(normalized));
}

export function deterministicCreatorAnswer(text: string): string | null {
  return isCreatorQuestion(text) ? CREATOR_ANSWER : null;
}
