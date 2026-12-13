'use client';

import dynamic from 'next/dynamic';

const Ball = dynamic(() => import('@/components/ai/CrystalizedBall'), {
  ssr: false,
  loading: () => <span className="mini-orb-fallback" aria-hidden="true" />,
});

export function ProcessingOrb({ active }: { active: boolean }) {
  return (
    <div className="mini-orb" aria-hidden="true">
      {active ? <Ball preset="ember" particleCount={3200} speed={1.5} size={0.8} interactive={false} intro={false} /> : null}
    </div>
  );
}
