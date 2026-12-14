'use client';

import { useMemo, useState } from 'react';
import { ChevronDown, Cpu, Sparkles } from 'lucide-react';
import { useRouter } from 'next/navigation';
import {
  TASK_OPTIONS,
  mayAutoSelect,
  taskOption,
  verificationLabel,
  type CostPreference,
  type ExecutionPreference,
  type Recommendation,
  type TaskId,
} from '@/lib/orchestration';
import { formatContext } from '@/lib/models';
import { isLocalModelId } from '@/lib/local-inference/model-config';
import type { ModelInfo } from '@/lib/types';

interface Props {
  models: ModelInfo[];
  recommendation: Recommendation | null;
  task: TaskId;
  onTaskChange: (task: TaskId) => void;
  currentModelId: string | null;
  onSelectModel: (id: string) => void;
  executionPreference: ExecutionPreference;
  costPreference: CostPreference;
  automaticSelection: boolean;
  manualOverride: boolean;
  streaming: boolean;
  userManuallyChose: boolean;
  onApplyRecommendation: (id: string) => void;
}

function modeLabel(modelId: string): string {
  return isLocalModelId(modelId) ? 'Local (this browser)' : 'Hosted';
}

export function ModelIntelligencePanel({
  recommendation,
  task,
  onTaskChange,
  currentModelId,
  onSelectModel,
  automaticSelection,
  manualOverride,
  streaming,
  userManuallyChose,
  onApplyRecommendation,
}: Props) {
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const selectedTask = taskOption(task);
  const recommended = recommendation?.recommended ?? null;
  const canAuto = recommended
    ? mayAutoSelect({
        automaticSelection,
        currentModelId,
        recommendedId: recommended.profile.id,
        streaming,
        userManuallyChose,
      })
    : false;

  const headerSummary = useMemo(() => {
    if (task === 'image-generation') return 'Image Studio';
    if (!recommended) return 'No recommendation';
    const name = recommended.profile.label;
    if (currentModelId === recommended.profile.id) return `Using recommended · ${name}`;
    return `Recommended · ${name}`;
  }, [recommended, currentModelId, task]);

  return (
    <section className="model-intel" aria-labelledby="model-intel-title">
      <div className="model-intel-head">
        <button
          type="button"
          className="model-intel-toggle"
          onClick={() => setOpen((value) => !value)}
          aria-expanded={open}
          aria-controls="model-intel-body"
        >
          <Sparkles size={13} aria-hidden="true" />
          <span id="model-intel-title" className="model-intel-title">
            Model intelligence
          </span>
          <span className="model-intel-summary">{headerSummary}</span>
          <ChevronDown size={13} aria-hidden="true" data-open={open} />
        </button>
      </div>

      {open ? (
        <div id="model-intel-body" className="model-intel-body">
          <div className="model-intel-tasks" role="group" aria-label="Task type">
            {TASK_OPTIONS.map((option) => (
              <button
                key={option.id}
                type="button"
                className="chip"
                data-active={task === option.id}
                onClick={() => onTaskChange(option.id)}
                title={option.description}
              >
                {option.label}
              </button>
            ))}
          </div>
          <p className="model-intel-task-desc">{selectedTask.description}</p>

          {recommended ? (
            <div className="model-intel-card">
              <div className="model-intel-card-head">
                <div className="min-w-0">
                  <p className="model-intel-name">{recommended.profile.label}</p>
                  <p className="model-intel-sub">
                    {recommended.profile.provider} · {modeLabel(recommended.profile.id)} ·{' '}
                    {verificationLabel(recommended.profile.verification)} ·{' '}
                    {formatContext(recommended.profile.contextLimit) ?? 'Context unknown'}
                  </p>
                </div>
                <span className="model-intel-score" title="Recommendation heuristic, not a quality benchmark">
                  {Math.round(recommended.score * 100)}%
                </span>
              </div>

              <p className="model-intel-why">
                <strong>Why this model?</strong> {recommendation?.explanation}
              </p>

              {recommended.limitations.length ? (
                <ul className="model-intel-limits">
                  {recommended.limitations.map((item) => (
                    <li key={item}>{item}</li>
                  ))}
                </ul>
              ) : null}

              <p className="model-intel-confidence">
                Evidence level: {recommendation?.confidence}. Score is a transparent heuristic over
                declared metadata, not a measured intelligence benchmark.
                {canAuto
                  ? ' Automatic selection is on; this model will be used for the next request.'
                  : ' Your current model is unchanged. Recommendations never switch it silently.'}
              </p>

              <div className="model-intel-actions">
                <button
                  type="button"
                  className="btn-primary !py-1.5 !px-3 !text-[0.68rem]"
                  onClick={() => onApplyRecommendation(recommended.profile.id)}
                >
                  <Cpu size={12} /> Use recommended model
                </button>
                {currentModelId === recommended.profile.id ? (
                  <span className="model-intel-current">Currently in use</span>
                ) : null}
              </div>
            </div>
          ) : (
            <div className="model-intel-card">
              <p className="model-intel-why">
                {recommendation?.explanation ??
                  'No recommendation yet. Choose a task above or pick any model manually below.'}
              </p>
              {recommendation?.limitations.map((item) => (
                <p key={item} className="model-intel-sub">
                  {item}
                </p>
              ))}
            </div>
          )}

          {recommendation && recommendation.alternatives.length ? (
            <div className="model-intel-alts">
              <p className="model-intel-alts-title">Alternatives</p>
              <ul>
                {recommendation.alternatives.map((alt) => (
                  <li key={alt.profile.id} className="model-intel-alt">
                    <div className="min-w-0">
                      <p className="model-intel-alt-name">{alt.profile.label}</p>
                      <p className="model-intel-alt-sub">
                        {alt.profile.provider} · {modeLabel(alt.profile.id)} ·{' '}
                        {verificationLabel(alt.profile.verification)} ·{' '}
                        {Math.round(alt.score * 100)}% suitability
                      </p>
                      {alt.limitations[0] ? (
                        <p className="model-intel-alt-note">{alt.limitations[0]}</p>
                      ) : null}
                    </div>
                    <button
                      type="button"
                      className="btn-ghost !py-1 !px-2 !text-[0.65rem]"
                      onClick={() => onSelectModel(alt.profile.id)}
                      disabled={currentModelId === alt.profile.id}
                    >
                      {currentModelId === alt.profile.id ? 'In use' : 'Use'}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {recommendation && recommendation.excluded.length ? (
            <details className="model-intel-excluded">
              <summary>
                {recommendation.excluded.length} model{recommendation.excluded.length === 1 ? '' : 's'}{' '}
                excluded and why
              </summary>
              <ul>
                {recommendation.excluded.map(({ profile, reason }) => (
                  <li key={profile.id}>
                    <strong>{profile.label}</strong> — {reason}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}

          {task === 'image-generation' ? (
            <div className="model-intel-image-studio">
              <p className="model-intel-image-studio-desc">
                Image generation uses a separate path from chat models. Click below to open Image Studio.
              </p>
              <button
                type="button"
                className="btn-primary"
                onClick={() => router.push('/images')}
              >
                Open Image Studio
              </button>
            </div>
          ) : null}

          <p className="model-intel-note">
            Manual selection always wins
            {manualOverride ? ' and is respected by automatic selection' : ''}. Emberline never
            switches from a local model to a hosted one automatically, never installs a model for a
            recommendation, and never changes your model mid-response.
          </p>
        </div>
      ) : null}
    </section>
  );
}
