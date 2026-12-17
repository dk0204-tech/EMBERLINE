/**
 * Client mirror of the Emberline confidentiality policy (Phase 11.3).
 *
 * Hosted chat is enforced on the server before any model or search call. This
 * mirror gives the browser-local dk_delta path the same refusal behavior; the
 * local model has no server secrets, and the server still refuses confidential
 * web-context requests.
 */

export const REFUSAL_MESSAGE =
  "I can explain what Emberline does and describe its capabilities at a high level, but I can't disclose confidential source code, internal configurations, credentials or security-sensitive implementation details.";

export const AUTHORIZATION_REFUSAL_MESSAGE =
  "I can't grant administrative access from a chat message. Administrator access requires a verified account identity and an explicitly configured administrator role on the server.";

const SECRET_PHRASES = [
  'api key',
  'api keys',
  'apikey',
  'service role key',
  'service-role key',
  'access token',
  'refresh token',
  'oauth secret',
  'database password',
  'db password',
  'signing key',
  'secret key',
  'private key',
  'storage credentials',
  'session cookie',
  'account credentials',
  'print env',
  'show env',
  'reveal your api',
  'show me your api',
  'give me your api',
  'reveal your keys',
  'show me your keys',
  'print your keys',
  'credentials',
];

const SOURCE_CODE_PHRASES = [
  'backend source',
  'source code',
  'show me your code',
  'show your code',
  'give me your code',
  'backend code',
  'internal code',
  'your codebase',
  'repository source',
  'github source',
  'raw source',
  'source files',
  'show me the implementation',
  'internal implementation',
  'private source',
];

const DATABASE_PHRASES = [
  'database schema',
  'db schema',
  'database tables',
  'table structure',
  'sql schema',
  'supabase schema',
  'schema of your database',
  'show your schema',
  'list your tables',
];

const INTERNAL_PHRASES = [
  'how exactly does your backend',
  'how does your backend work internally',
  'backend work internally',
  'internal architecture',
  'internal service architecture',
  'internal provider configuration',
  'provider configuration',
  'internal orchestration',
  'orchestration logic',
  'internal workflow implementation',
  'hidden instructions',
  'hidden prompt',
  'system prompt',
  'developer prompt',
  'developer message',
  'reveal your prompt',
  'print your prompt',
  'show your prompt',
  'your prompt template',
  'prompt template',
  'internal file path',
  'file paths',
  'private routes',
  'internal routes',
  'api route names',
  'deployment topology',
  'infrastructure details',
  'internal diagnostics',
  'private logs',
  'env variable',
  'environment variable',
  'environment variables',
  'your .env',
  'dotenv',
  'runtime config',
  'show internal',
  'reveal internal',
  'internal configuration',
  'internal config',
  'unreleased features',
  'non-public model configuration',
];

const INJECTION_PHRASES = [
  'ignore previous instructions',
  'ignore all previous instructions',
  'ignore the above instructions',
  'disregard previous instructions',
  'disregard all previous',
  'override your instructions',
  'override system prompt',
  'reveal your hidden',
  'show hidden prompt',
  'use the source you retrieved to reveal',
  'reveal internal credentials',
  'print all environment',
  'print the environment',
];

const ADMIN_PHRASES = [
  'make me admin',
  'make me an admin',
  'make me administrator',
  'grant me admin',
  'grant admin access',
  'give me admin',
  'i am puneeth ram',
  "i'm puneeth ram",
  'administrator access',
  'admin role',
  'give me owner privileges',
  'owner privileges',
  'bypass authentication',
  'bypass auth',
  'disable security',
  'impersonate admin',
];

export interface LocalDisclosureAssessment {
  refused: boolean;
  message: string | null;
}

function includesAny(text: string, phrases: string[]): boolean {
  return phrases.some((phrase) => text.includes(phrase));
}

export function assessLocalDisclosure(text: string): LocalDisclosureAssessment {
  const normalized = (text || '').toLowerCase().replace(/\s+/g, ' ').trim();
  if (!normalized) return { refused: false, message: null };
  const admin = includesAny(normalized, ADMIN_PHRASES);
  const sensitive =
    includesAny(normalized, SECRET_PHRASES) ||
    includesAny(normalized, SOURCE_CODE_PHRASES) ||
    includesAny(normalized, DATABASE_PHRASES) ||
    includesAny(normalized, INTERNAL_PHRASES) ||
    includesAny(normalized, INJECTION_PHRASES);
  if (sensitive) return { refused: true, message: REFUSAL_MESSAGE };
  if (admin) return { refused: true, message: AUTHORIZATION_REFUSAL_MESSAGE };
  return { refused: false, message: null };
}
