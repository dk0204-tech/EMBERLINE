export const brand = {
  name: 'Emberline',
  shortName: 'Emberline',
  tagline: 'Intelligence, in warm light.',
  description:
    'A cinematic AI workspace for conversation, visual understanding, document intelligence and image creation.',
  productName: 'Emberline Studio',
  email: 'hello@emberline.example',
  social: '@emberline',
} as const;

export const productLinks = [
  { label: 'Workspace', href: '/chat' },
  { label: 'Image Studio', href: '/images' },
  { label: 'Settings', href: '/settings' },
] as const;
