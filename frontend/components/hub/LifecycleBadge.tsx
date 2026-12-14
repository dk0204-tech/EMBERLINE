export type LifecycleState =
  | 'DISCOVERED'
  | 'HOSTED_READY'
  | 'LOCAL_CANDIDATE'
  | 'CONFIGURATION_REQUIRED'
  | 'CONFIGURED_UNVERIFIED'
  | 'MODEL_VERIFIED'
  | 'INFERENCE_VERIFIED'
  | 'UNAVAILABLE';

const TONES: Record<string, string> = {
  DISCOVERED: 'discoverable',
  HOSTED_READY: 'ready',
  LOCAL_CANDIDATE: 'local',
  CONFIGURATION_REQUIRED: 'gated',
  CONFIGURED_UNVERIFIED: 'unknown',
  MODEL_VERIFIED: 'ready',
  INFERENCE_VERIFIED: 'verified',
  UNAVAILABLE: 'unsupported',
};

export function LifecycleBadge({
  state,
  label,
}: {
  state: string;
  label?: string;
}) {
  return (
    <span className="hub-badge" data-tone={TONES[state] ?? 'unknown'}>
      {label ?? state.replace(/_/g, ' ')}
    </span>
  );
}
