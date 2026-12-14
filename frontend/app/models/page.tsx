import type { Metadata } from 'next';
import { ModelHub } from '@/components/hub/ModelHub';

export const metadata: Metadata = { title: 'Model Hub' };

export default function ModelsPage() {
  return <ModelHub />;
}
