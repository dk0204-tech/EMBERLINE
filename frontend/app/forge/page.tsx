import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { ForgeWorkspace } from '@/components/forge/ForgeWorkspace';

export const metadata: Metadata = { title: 'Model Forge' };

export default async function ForgePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const raw = Array.isArray(params.tab) ? params.tab[0] : params.tab;
  return (
    <ProtectedPage path="/forge">
      <AppShell active="forge" title="Model Forge" subtitle="Datasets, training, evaluation and releases">
        <ForgeWorkspace initialTab={raw} />
      </AppShell>
    </ProtectedPage>
  );
}
