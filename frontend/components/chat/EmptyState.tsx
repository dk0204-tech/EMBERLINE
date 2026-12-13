'use client';

import dynamic from 'next/dynamic';
import { brand } from '@/lib/brand';
import { useSettings } from '@/hooks/useSettings';

const CrystalizedBall = dynamic(() => import('@/components/ai/CrystalizedBall'), {
  ssr: false,
  loading: () => <div className="ball-fallback" aria-hidden="true" />,
});

const PROMPTS = [
  'Explain the difference between streaming and batch inference.',
  'Help me plan a small, free-first AI product architecture.',
  'Turn these rough notes into a clear project brief.',
  'Write a Python function that retries an API call with backoff.',
];

export function EmptyState({
  onPrompt,
  onOpenDocuments,
  modelLabel,
  providerNote,
}: {
  onPrompt: (text: string) => void;
  onOpenDocuments: () => void;
  modelLabel: string;
  providerNote?: string | null;
}) {
  const { settings, reducedMotion, particleBudget } = useSettings();

  return (
    <div className="empty-state">
      <div className="empty-orb">
        <div className="orb-glow" aria-hidden="true" />
        <CrystalizedBall
          preset={settings.preset}
          particleCount={particleBudget}
          speed={1}
          size={0.78}
          interactive
          intro
          paused={reducedMotion}
        />
      </div>
      <p className="eyebrow mb-3">{brand.name} workspace</p>
      <h1>What are we working through?</h1>
      <p>
        Ask anything, attach an image, or read a document. Answers stream from a real model and keep the
        context of this thread.
      </p>
      {providerNote ? <p className="mt-3 text-xs text-[#f0b4a6]">{providerNote}</p> : null}
      <p className="mt-3 text-[0.7rem] uppercase tracking-[0.14em] text-[var(--faint)]">
        Active model · {modelLabel}
      </p>
      <div className="prompt-grid">
        {PROMPTS.map((prompt, index) => (
          <button key={prompt} type="button" className="prompt-card" onClick={() => onPrompt(prompt)}>
            <span className="num">{String(index + 1).padStart(2, '0')}</span>
            {prompt}
          </button>
        ))}
      </div>
      <button type="button" onClick={onOpenDocuments} className="btn-ghost mt-5">
        Read a document or screenshot
      </button>
    </div>
  );
}
