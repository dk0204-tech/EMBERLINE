import type { NextConfig } from 'next';
import { resolveApiOrigin } from './lib/api-base-url';

const isDev = process.env.NODE_ENV !== 'production';

function originOf(value: string | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return `${url.protocol}//${url.host}`;
  } catch {
    return null;
  }
}

// Resolve the API origin from the same rules as the client bundle so the two
// never disagree. Production defaults to the Render backend.
const apiOrigin = resolveApiOrigin(process.env);
const supabaseOrigin = originOf(process.env.NEXT_PUBLIC_SUPABASE_URL);

// The optional browser-local model downloads from the Hugging Face hub and
// loads ONNX Runtime Web from the jsDelivr CDN. Cloud requests are unchanged.
const localModelHosts = [
  'https://huggingface.co',
  'https://cdn-lfs.huggingface.co',
  'https://cdn-lfs-us-1.hf.co',
  'https://*.hf.co',
  'https://cdn.jsdelivr.net',
];

const connect = [
  "'self'",
  apiOrigin,
  supabaseOrigin,
  'http://127.0.0.1:*',
  'http://localhost:*',
  ...localModelHosts,
]
  .filter(Boolean)
  .join(' ');
const images = ["'self'", 'data:', 'blob:', supabaseOrigin, 'http://127.0.0.1:*', 'http://localhost:*']
  .filter(Boolean)
  .join(' ');

const csp = [
  "default-src 'self'",
  // Next.js injects inline bootstrap scripts and styles. No third-party scripts.
  // 'wasm-unsafe-eval' lets ONNX Runtime Web compile its WASM kernels, and
  // blob: lets it import its runtime bundle from a blob URL.
  `script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval' blob:${isDev ? " 'unsafe-eval'" : ''}`,
  "style-src 'self' 'unsafe-inline'",
  `img-src ${images}`,
  "font-src 'self' data:",
  "media-src 'self' blob:",
  "worker-src 'self' blob:",
  `connect-src ${connect}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
  ...(isDev ? [] : ['upgrade-insecure-requests']),
].join('; ');

const remotePatterns: NonNullable<NextConfig['images']>['remotePatterns'] = [];
if (supabaseOrigin) {
  const url = new URL(supabaseOrigin);
  remotePatterns.push({
    protocol: url.protocol.replace(':', '') as 'http' | 'https',
    hostname: url.hostname,
  });
}

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  images: { remotePatterns },
  async headers() {
    return [
      {
        source: '/(.*)',
        headers: [
          { key: 'Content-Security-Policy', value: csp },
          { key: 'X-Content-Type-Options', value: 'nosniff' },
          { key: 'X-Frame-Options', value: 'DENY' },
          { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
          { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
          { key: 'Cross-Origin-Opener-Policy', value: 'same-origin' },
        ],
      },
    ];
  },
};

export default nextConfig;
