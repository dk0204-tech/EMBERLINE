import type { Metadata } from 'next';
import { ProtectedPage } from '@/components/workspace/ProtectedPage';
import { OnboardingFlow } from '@/components/workspace/OnboardingFlow';

export const metadata: Metadata = { title: 'Onboarding' };

export default function OnboardingPage() {
  return (
    <ProtectedPage path="/onboarding">
      <OnboardingFlow />
    </ProtectedPage>
  );
}
