import type { Metadata } from 'next';
import { AudioWorkspace } from '@/components/audio/AudioWorkspace';

export const metadata: Metadata = { title: 'Audio' };

export default function AudioPage() {
  return <AudioWorkspace />;
}
