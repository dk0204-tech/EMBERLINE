import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { AppShell } from '@/components/workspace/AppShell';
import { PromptStudio } from '@/components/prompts/PromptStudio';

export const metadata: Metadata = { title: 'Prompt Studio' };

export default async function PromptsPage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const raw = Array.isArray(params.prompt) ? params.prompt[0] : params.prompt;
  const initialPromptId = raw && /^[A-Za-z0-9_-]{1,64}$/.test(raw) ? raw : undefined;
  return (
    <ProtectedPage path="/prompts">
      <AppShell active="prompts" title="Prompt Studio" subtitle="Reusable prompts, variables and versions">
        <PromptStudio initialPromptId={initialPromptId} />
      </AppShell>
    </ProtectedPage>
  );
}
