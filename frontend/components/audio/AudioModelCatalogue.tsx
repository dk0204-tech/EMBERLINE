'use client';

import Link from 'next/link';
import { AlertTriangle, Boxes, Check, ExternalLink, Lock, Mic2, Volume2 } from 'lucide-react';
import {
  formatDuration,
  type AudioModelInfo,
  type AudioRecommendation,
} from '@/lib/audio';

function ModelCard({ model }: { model: AudioModelInfo }) {
  const Icon = model.task === 'transcription' ? Mic2 : Volume2;
  return (
    <article className="audio-model-card">
      <div className="audio-model-head">
        <span className="audio-model-icon" aria-hidden="true">
          <Icon size={16} />
        </span>
        <div className="min-w-0">
          <h3>{model.label}</h3>
          <p>
            {model.provider} · {model.remote_model}
          </p>
        </div>
        <span className={`audio-status ${model.available ? 'ready' : 'unavailable'}`}>
          {model.available ? <Check size={11} /> : <Lock size={11} />}
          {model.available ? 'Ready' : 'Unavailable'}
        </span>
      </div>
      <dl className="audio-model-facts">
        <div>
          <dt>Task</dt>
          <dd>{model.task === 'transcription' ? 'Transcription' : 'Speech synthesis'}</dd>
        </div>
        <div>
          <dt>Inputs</dt>
          <dd>{model.formats.length ? model.formats.join(', ') : 'Text'}</dd>
        </div>
        <div>
          <dt>Output</dt>
          <dd>{model.output_formats.length ? model.output_formats.join(', ') : '—'}</dd>
        </div>
        <div>
          <dt>Limit</dt>
          <dd>
            {model.max_upload_mb ? `${model.max_upload_mb} MB` : ''}
            {model.max_upload_mb && model.max_duration_seconds ? ' · ' : ''}
            {model.max_duration_seconds ? formatDuration(model.max_duration_seconds * 1000) : ''}
            {model.max_text_chars ? `${model.max_text_chars.toLocaleString()} characters` : ''}
          </dd>
        </div>
        <div>
          <dt>Voices</dt>
          <dd>{model.voices.length ? `${model.voices.length} documented` : '—'}</dd>
        </div>
        <div>
          <dt>Evidence</dt>
          <dd>{model.verification.replaceAll('_', ' ')}</dd>
        </div>
      </dl>
      {!model.available && model.unavailable_reason ? (
        <p className="audio-model-reason">
          <AlertTriangle size={12} />
          {model.unavailable_reason.replaceAll('_', ' ')}
        </p>
      ) : null}
      {model.restrictions.length ? (
        <ul className="audio-restrictions">
          {model.restrictions.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      ) : null}
    </article>
  );
}

export function AudioModelCatalogue({
  models,
  recommendations,
  loading,
  error,
  configured,
  supportedFormats,
  execution,
  cost,
  onExecutionChange,
  onCostChange,
}: {
  models: AudioModelInfo[];
  recommendations: AudioRecommendation[];
  loading: boolean;
  error: string | null;
  configured: Record<string, boolean>;
  supportedFormats: string[];
  execution: string;
  cost: string;
  onExecutionChange: (value: string) => void;
  onCostChange: (value: string) => void;
}) {
  const transcription = models.filter((model) => model.task === 'transcription');
  const speech = models.filter((model) => model.task === 'speech');
  const active = Object.entries(configured).filter(([, value]) => value).map(([key]) => key);

  return (
    <div className="audio-models">
      <section className="audio-panel">
        <div className="audio-panel-head">
          <div>
            <h2>Audio model catalogue</h2>
            <p>
              Only models with a verified Emberline audio adapter appear here. Discovery never makes
              a repository executable.
            </p>
          </div>
          <Link href="/models?task=automatic-speech-recognition" className="btn-ghost">
            <Boxes size={14} />
            Audio discovery
            <ExternalLink size={12} />
          </Link>
        </div>

        <div className="audio-meta-row">
          <span>{active.length ? `Configured: ${active.join(', ')}` : 'No audio provider configured'}</span>
          <span>Accepted uploads: {supportedFormats.join(', ')}</span>
        </div>

        <div className="audio-preference-row">
          <label>
            Execution preference
            <select className="input" value={execution} onChange={(event) => onExecutionChange(event.target.value)}>
              <option value="balanced">Balanced</option>
              <option value="hosted">Hosted</option>
              <option value="local-only">Local-only</option>
              <option value="privacy-first">Privacy-first</option>
            </select>
          </label>
          <label>
            Cost preference
            <select className="input" value={cost} onChange={(event) => onCostChange(event.target.value)}>
              <option value="balanced">Balanced</option>
              <option value="lowest">Lowest cost</option>
              <option value="fastest">Fastest (no measured data)</option>
            </select>
          </label>
        </div>

        {error ? (
          <p className="audio-error" role="alert">
            {error}
          </p>
        ) : null}
        {loading ? <p className="audio-hint">Loading the audio catalogue…</p> : null}

        <h3 className="audio-group-title">Transcription</h3>
        <div className="audio-card-grid">
          {transcription.map((model) => (
            <ModelCard key={model.id} model={model} />
          ))}
          {!loading && transcription.length === 0 ? (
            <p className="audio-hint">No transcription adapters are present on this server.</p>
          ) : null}
        </div>

        <h3 className="audio-group-title">Speech synthesis</h3>
        <div className="audio-card-grid">
          {speech.map((model) => (
            <ModelCard key={model.id} model={model} />
          ))}
          {!loading && speech.length === 0 ? (
            <p className="audio-hint">No speech adapters are present on this server.</p>
          ) : null}
        </div>
      </section>

      <section className="audio-panel">
        <div className="audio-panel-head">
          <div>
            <h2>Selection evidence</h2>
            <p>
              Preferences can exclude a model, but no accuracy, quality or speed claim is made
              without a measured evaluation.
            </p>
          </div>
        </div>
        {recommendations.length === 0 ? (
          <p className="audio-hint">No recommendation evidence was returned.</p>
        ) : (
          <ul className="audio-evidence-list">
            {recommendations.map((item) => (
              <li key={`${item.task}-${item.model_id}`}>
                <div>
                  <strong>{item.model_id}</strong>
                  <span className={`audio-status ${item.available ? 'ready' : 'unavailable'}`}>
                    {item.available ? 'Eligible' : 'Excluded'}
                  </span>
                </div>
                <p>{item.reasons.join(' ')}</p>
                <p className="audio-limit">{item.limitations.join(' ')}</p>
              </li>
            ))}
          </ul>
        )}
        <div className="notice mt-4">
          Hugging Face audio repositories are discovery-only unless the operator explicitly
          allowlists one for hosted transcription. Audio ids never enter the text-chat model
          selector, and local audio workers are not shipped in this release.
        </div>
      </section>
    </div>
  );
}
