import { compatibilityTone } from '@/lib/hub';

export function CompatibilityBadge({ label }: { label: string }) {
  return (
    <span className="hub-badge" data-tone={compatibilityTone(label)}>
      {label}
    </span>
  );
}
