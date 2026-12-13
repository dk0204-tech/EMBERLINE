import type { Metadata } from 'next';
import { ImageStudio } from '@/components/image-studio/ImageStudio';

export const metadata: Metadata = { title: 'Image Studio' };

export default function ImagesPage() {
  return <ImageStudio />;
}
