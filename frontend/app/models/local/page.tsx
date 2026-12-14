import type { Metadata } from 'next';
import { LocalModels } from '@/components/local/LocalModels';

export const metadata: Metadata = { title: 'Local Models' };

export default function LocalModelsPage() {
  return <LocalModels />;
}
