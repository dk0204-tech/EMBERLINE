'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowDownToLine,
  CheckCircle2,
  Database,
  FlaskConical,
  Gauge,
  Rocket,
  ShieldAlert,
  Trash2,
  Undo2,
} from 'lucide-react';
import { useAuth } from '@/hooks/useAuth';
import { phase11Api } from '@/lib/phase11-api';
import { errorMessage, formatDate, formatDateTime, shortHash, titleCase } from '@/lib/phase11-format';
import type {
  BaseModelInfo,
  ForgeArtifact,
  ForgeDataset,
  ForgeEvaluation,
  ForgeExperiment,
  ForgeOverview,
} from '@/lib/phase11';

const TABS = [
  { key: 'overview', label: 'Forge Overview' },
  { key: 'base-models', label: 'Base Models' },
  { key: 'datasets', label: 'Datasets' },
  { key: 'experiments', label: 'Training Experiments' },
  { key: 'evaluations', label: 'Evaluation Lab' },
  { key: 'registry', label: 'Model Registry' },
  { key: 'releases', label: 'Releases' },
] as const;

type TabKey = (typeof TABS)[number]['key'];

function isTab(value: string | undefined): value is TabKey {
  return TABS.some((tab) => tab.key === value);
}

function parseJsonField(text: string, label: string, fallback: Record<string, unknown> = {}) {
  if (!text.trim()) return fallback;
  try {
    const parsed = JSON.parse(text);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      throw new Error('not an object');
    }
    return parsed as Record<string, unknown>;
  } catch {
    throw new Error(`${label} must be a valid JSON object.`);
  }
}

function parseEntries(text: string): Record<string, unknown>[] {
  const entries: Record<string, unknown>[] = [];
  const lines = text.split(/\r?\n/);
  lines.forEach((raw, index) => {
    const line = raw.trim();
    if (!line) return;
    try {
      const parsed = JSON.parse(line);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        throw new Error('not an object');
      }
      entries.push(parsed as Record<string, unknown>);
    } catch {
      throw new Error(`Line ${index + 1} is not valid JSONL conversation data.`);
    }
  });
  if (entries.length === 0) throw new Error('Add at least one JSONL line.');
  return entries;
}

function formatNumber(value: unknown): string {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value.toFixed(3).replace(/\.?0+$/, '');
  }
  return '—';
}


const EMPTY_DATASET = {
  name: '',
  description: '',
  source: '',
  license: 'apache-2.0',
  license_url: '',
  license_confirmed: false,
  task_category: 'general',
  language: 'en',
  redact_pii: false,
  entriesText: '',
};

const EMPTY_EXPERIMENT = {
  run_id: '',
  name: '',
  baseModelId: 'Qwen/Qwen3-4B-Instruct-2507',
  datasetId: '',
  status: 'planned',
  configText: JSON.stringify(
    {
      method: 'qlora_sft',
      max_seq_length: 2048,
      load_in_4bit: true,
      lora: { r: 16, alpha: 32 },
      training: { epochs: 1, batch_size: 1, gradient_accumulation_steps: 8, learning_rate: 0.0002, seed: 42 },
    },
    null,
    2,
  ),
  hardwareText: '',
  librariesText: '',
  validationText: '',
  error: '',
};

const EMPTY_EVALUATION = {
  name: '',
  experimentId: '',
  baseModel: 'Qwen/Qwen3-4B-Instruct-2507',
  candidateModel: 'emberline:dk_delta-sft-candidate',
  datasetVersion: '',
  status: 'completed',
  categoryText: '',
  resultsText: '',
  flags: '',
};

const EMPTY_ARTIFACT = {
  experimentId: '',
  evaluationId: '',
  identity: 'emberline:dk_delta-sft-candidate',
  kind: 'adapter',
  version: '0.1.0',
  baseModelId: 'Qwen/Qwen3-4B-Instruct-2507',
  artifactUri: '',
  checksum: '',
  license: 'apache-2.0',
  licenseVerified: false,
  validationState: 'unvalidated',
  inferenceFormat: 'adapter',
  runtimeCompatible: false,
  browserCompatible: false,
  modelCard: '',
};

export function ForgeWorkspace({ initialTab }: { initialTab?: string }) {
  const { token, ready } = useAuth();
  const [tab, setTab] = useState<TabKey>(isTab(initialTab) ? initialTab : 'overview');
  const [overview, setOverview] = useState<ForgeOverview | null>(null);
  const [baseModels, setBaseModels] = useState<BaseModelInfo[]>([]);
  const [curatedIdentities, setCuratedIdentities] = useState<string[]>([]);
  const [candidateExample, setCandidateExample] = useState('emberline:dk_delta-sft-candidate');
  const [browserNote, setBrowserNote] = useState('');
  const [verifiedAt, setVerifiedAt] = useState('');
  const [datasets, setDatasets] = useState<ForgeDataset[]>([]);
  const [experiments, setExperiments] = useState<ForgeExperiment[]>([]);
  const [evaluations, setEvaluations] = useState<ForgeEvaluation[]>([]);
  const [artifacts, setArtifacts] = useState<ForgeArtifact[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Dataset workspace
  const [datasetForm, setDatasetForm] = useState(EMPTY_DATASET);
  const [validationReport, setValidationReport] = useState<Record<string, unknown> | null>(null);
  const [datasetBusy, setDatasetBusy] = useState(false);
  const [selectedDataset, setSelectedDataset] = useState<ForgeDataset | null>(null);
  const [versionText, setVersionText] = useState('');
  const [versionConfirmed, setVersionConfirmed] = useState(false);
  const [versionRedact, setVersionRedact] = useState(false);

  // Experiment workspace
  const [experimentForm, setExperimentForm] = useState(EMPTY_EXPERIMENT);
  const [experimentBusy, setExperimentBusy] = useState(false);

  // Evaluation Lab
  const [evaluationForm, setEvaluationForm] = useState(EMPTY_EVALUATION);
  const [evaluationBusy, setEvaluationBusy] = useState(false);

  // Registry and releases
  const [artifactForm, setArtifactForm] = useState(EMPTY_ARTIFACT);
  const [artifactBusy, setArtifactBusy] = useState(false);
  const [promoteTarget, setPromoteTarget] = useState<ForgeArtifact | null>(null);
  const [promoteBy, setPromoteBy] = useState('');
  const [promoteConfirm, setPromoteConfirm] = useState(false);
  const [promoteNote, setPromoteNote] = useState('');
  const [rollbackTarget, setRollbackTarget] = useState<ForgeArtifact | null>(null);
  const [rollbackBy, setRollbackBy] = useState('');
  const [rollbackReason, setRollbackReason] = useState('');
  const [actionBusy, setActionBusy] = useState(false);

  const baseModelsPublic = useCallback(async () => {
    try {
      const data = await phase11Api.forgeBaseModels();
      setBaseModels(data.models);
      setCuratedIdentities(data.curated_identities);
      setCandidateExample(data.candidate_identity_example);
      setBrowserNote(data.browser_compatibility_note);
      setVerifiedAt(data.verified_at);
    } catch {
      /* reported when private data also fails */
    }
  }, []);

  const loadAll = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    try {
      const [overviewData, datasetData, experimentData, evaluationData, artifactData] = await Promise.all([
        phase11Api.forgeOverview(token),
        phase11Api.datasets(token),
        phase11Api.experiments(token),
        phase11Api.evaluations(token),
        phase11Api.artifacts(token),
      ]);
      setOverview(overviewData);
      setDatasets(datasetData.datasets);
      setExperiments(experimentData.experiments);
      setEvaluations(evaluationData.evaluations);
      setArtifacts(artifactData.artifacts);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
    void baseModelsPublic();
  }, [baseModelsPublic]);

  useEffect(() => {
    if (!token) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- state sync after session or navigation change
      if (ready) setLoading(false);
      return;
    }
    void loadAll();
  }, [loadAll, token, ready]);

  const trainingModels = useMemo(
    () => baseModels.filter((model) => model.role !== 'inference_export'),
    [baseModels],
  );

  const modelById = (id: string) => baseModels.find((model) => model.id === id) || null;

  const selectedDatasetForForm = datasets.find((item) => item.id === experimentForm.datasetId) || null;

  // ------------------------------------------------------------ datasets
  const validateDataset = async () => {
    if (!token || datasetBusy) return;
    setError(null);
    setNotice(null);
    try {
      const entries = parseEntries(datasetForm.entriesText);
      setDatasetBusy(true);
      const report = await phase11Api.validateDataset(token, {
        entries,
        license: datasetForm.license || null,
        source: datasetForm.source || null,
      });
      setValidationReport(report);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDatasetBusy(false);
    }
  };

  const createDataset = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || datasetBusy) return;
    setError(null);
    setNotice(null);
    try {
      const entries = parseEntries(datasetForm.entriesText);
      setDatasetBusy(true);
      const created = await phase11Api.createDataset(token, {
        name: datasetForm.name.trim(),
        description: datasetForm.description.trim(),
        source: datasetForm.source.trim(),
        license: datasetForm.license.trim(),
        license_url: datasetForm.license_url.trim() || null,
        license_confirmed: datasetForm.license_confirmed,
        task_category: datasetForm.task_category.trim() || 'general',
        language: datasetForm.language.trim() || 'en',
        entries,
        redact_pii: datasetForm.redact_pii,
      });
      setNotice(`Dataset “${created.name}” saved as v${created.version} with hash ${shortHash(created.content_hash)}.`);
      setDatasetForm(EMPTY_DATASET);
      setValidationReport(null);
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDatasetBusy(false);
    }
  };

  const inspectDataset = async (dataset: ForgeDataset) => {
    if (!token) return;
    try {
      const detail = await phase11Api.dataset(dataset.id, token);
      setSelectedDataset(detail);
      setVersionText('');
      setVersionConfirmed(false);
      setVersionRedact(false);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const addVersion = async (dataset: ForgeDataset) => {
    if (!token || datasetBusy) return;
    setError(null);
    setNotice(null);
    try {
      const entries = parseEntries(versionText);
      setDatasetBusy(true);
      await phase11Api.addDatasetVersion(dataset.id, token, {
        entries,
        license_confirmed: versionConfirmed,
        redact_pii: versionRedact,
      });
      setNotice(`New dataset version created for “${dataset.name}”.`);
      setSelectedDataset(null);
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setDatasetBusy(false);
    }
  };

  const exportDataset = async (dataset: ForgeDataset) => {
    if (!token) return;
    try {
      const blob = await phase11Api.exportDataset(dataset.id, token);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `${dataset.name.replace(/[^A-Za-z0-9._-]+/g, '-')}-v${dataset.version}.jsonl`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const deleteDataset = async (dataset: ForgeDataset) => {
    if (!token) return;
    if (!window.confirm(`Delete dataset “${dataset.name}” (v${dataset.version}) and its stored entries? Linked experiments keep their recorded hash.`)) {
      return;
    }
    try {
      await phase11Api.deleteDataset(dataset.id, token);
      if (selectedDataset?.id === dataset.id) setSelectedDataset(null);
      setNotice('Dataset deleted.');
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  // ------------------------------------------------------------ experiments
  const registerExperiment = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || experimentBusy) return;
    setError(null);
    setNotice(null);
    try {
      const model = modelById(experimentForm.baseModelId);
      if (!model) throw new Error('Choose a verified base model.');
      const config = parseJsonField(experimentForm.configText, 'Training configuration');
      const hardware = parseJsonField(experimentForm.hardwareText, 'Hardware information');
      const libraries = parseJsonField(experimentForm.librariesText, 'Library versions');
      const validation = parseJsonField(experimentForm.validationText, 'Validation metrics');
      setExperimentBusy(true);
      const created = await phase11Api.registerExperiment(token, {
        run_id: experimentForm.run_id.trim(),
        name: experimentForm.name.trim(),
        base_model: model.id,
        base_revision: model.revision,
        dataset_id: experimentForm.datasetId || null,
        dataset_version: selectedDatasetForForm?.version ?? null,
        dataset_hash: selectedDatasetForForm?.content_hash ?? null,
        config,
        hardware,
        library_versions: libraries,
        status: experimentForm.status,
        validation_metrics: Object.keys(validation).length > 0 ? validation : null,
        error: experimentForm.error.trim() || null,
      });
      setNotice(`Experiment “${created.name}” registered with run id ${created.run_id}.`);
      setExperimentForm({ ...EMPTY_EXPERIMENT, run_id: '', name: '', error: '' });
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setExperimentBusy(false);
    }
  };

  // ------------------------------------------------------------ evaluations
  const registerEvaluation = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || evaluationBusy) return;
    setError(null);
    setNotice(null);
    try {
      const categoryResults = parseJsonField(evaluationForm.categoryText, 'Category results');
      const results = parseJsonField(evaluationForm.resultsText, 'Results');
      const flags = evaluationForm.flags
        .split(',')
        .map((flag) => flag.trim())
        .filter(Boolean);
      setEvaluationBusy(true);
      const created = await phase11Api.registerEvaluation(token, {
        experiment_id: evaluationForm.experimentId || null,
        name: evaluationForm.name.trim(),
        base_model: evaluationForm.baseModel.trim(),
        candidate_model: evaluationForm.candidateModel.trim(),
        dataset_version: evaluationForm.datasetVersion.trim() || null,
        status: evaluationForm.status,
        category_results: categoryResults,
        results,
        regression_flags: flags,
      });
      setNotice(
        `Evaluation “${created.name}” recorded. Promotion eligibility: ${created.promotion_eligible ? 'eligible' : 'not yet eligible'}.`,
      );
      setEvaluationForm(EMPTY_EVALUATION);
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setEvaluationBusy(false);
    }
  };

  // ------------------------------------------------------------ artifacts
  const fillModelCard = () => {
    const experiment = experiments.find((item) => item.id === artifactForm.experimentId) || null;
    const evaluation = evaluations.find((item) => item.id === artifactForm.evaluationId) || null;
    const model = modelById(artifactForm.baseModelId);
    const dataset = experiment?.dataset_id
      ? datasets.find((item) => item.id === experiment.dataset_id) || null
      : null;
    const card = `# Model Card — ${artifactForm.identity}

## Identity
- Candidate identity: ${artifactForm.identity}
- Version: ${artifactForm.version}
- Kind: ${artifactForm.kind}
- Inference format: ${artifactForm.inferenceFormat}

## Base Model
- Base model: ${artifactForm.baseModelId}
- Revision: ${model?.revision || 'unverified'}

## License
- License: ${artifactForm.license}
- Verified: ${artifactForm.licenseVerified}
- Base license: ${model?.license || 'unverified'}

## Training Method
- Method: ${String((experiment?.config as { method?: string } | undefined)?.method || 'qlora_sft')}
- LoRA/QLoRA fine-tuning only; this is not foundation-model pretraining.
- Run ID: ${experiment?.run_id || 'not linked'}
- Training configuration: ${JSON.stringify(experiment?.config || {}, null, 2)}

## Dataset Provenance
- Dataset: ${dataset?.name || 'not linked'} (v${dataset?.version ?? experiment?.dataset_version ?? 'unknown'})
- Source: ${dataset?.source || 'recorded in experiment manifest'}
- License: ${dataset?.license || 'not linked'}
- Dataset hash: ${experiment?.dataset_hash || 'not recorded'}

## Hardware
- ${JSON.stringify(experiment?.hardware || {}, null, 2)}

## Evaluation
- Evaluation: ${evaluation?.name || 'not linked'}
- Status: ${evaluation?.status || 'not evaluated'}
- Results: ${JSON.stringify(evaluation?.results || {}, null, 2)}
- Regression flags: ${(evaluation?.regression_flags || []).join(', ') || 'none recorded'}

## Intended Use
- Internal Emberline candidate for controlled evaluation only. It does not replace dk_alpha, dk_beta, dk_gamma or dk_delta automatically.

## Known Limitations
- LoRA/QLoRA fine-tuning, not a pretrained foundation model.
- Browser inference through Transformers.js requires a verified ONNX export with compatible tokenizer, generation config and sufficient browser RAM; adapters are not directly loadable in browsers.
- Promotion requires explicit human approval plus every gate check.

## Safety Considerations
- Do not use private conversations or documents as training data without explicit authorization and licence confirmation.
- PII checks and source provenance must be reviewed before training and release.
`;
    setArtifactForm((current) => ({ ...current, modelCard: card }));
  };

  const registerArtifact = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!token || artifactBusy) return;
    setError(null);
    setNotice(null);
    try {
      const model = modelById(artifactForm.baseModelId);
      if (!model) throw new Error('Choose a verified base model.');
      const experiment = experiments.find((item) => item.id === artifactForm.experimentId) || null;
      const evaluation = evaluations.find((item) => item.id === artifactForm.evaluationId) || null;
      const lineage = {
        base_model: model.id,
        base_revision: model.revision,
        training_method: String((experiment?.config as { method?: string } | undefined)?.method || 'qlora_sft'),
        run_id: experiment?.run_id || '',
        dataset_hash: experiment?.dataset_hash || '',
      };
      setArtifactBusy(true);
      const created = await phase11Api.registerArtifact(token, {
        experiment_id: experiment?.id || null,
        evaluation_id: evaluation?.id || null,
        identity: artifactForm.identity.trim(),
        kind: artifactForm.kind,
        version: artifactForm.version.trim(),
        base_model: model.id,
        base_revision: model.revision,
        artifact_uri: artifactForm.artifactUri.trim(),
        checksum_sha256: artifactForm.checksum.trim().toLowerCase(),
        license: artifactForm.license.trim(),
        license_verified: artifactForm.licenseVerified,
        lineage,
        model_card: artifactForm.modelCard,
        validation_state: artifactForm.validationState,
        runtime_compatible: artifactForm.runtimeCompatible,
        browser_compatible: artifactForm.browserCompatible,
        inference_format: artifactForm.inferenceFormat,
      });
      setNotice(
        `Artifact ${created.identity} v${created.version} registered. ${
          created.promotion_ready ? 'All promotion gates are met.' : 'Promotion gates still open.'
        }`,
      );
      setArtifactForm(EMPTY_ARTIFACT);
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setArtifactBusy(false);
    }
  };

  const promote = async () => {
    if (!token || !promoteTarget || actionBusy) return;
    if (!promoteBy.trim()) {
      setError('Enter the approver name for the promotion record.');
      return;
    }
    if (!promoteConfirm) {
      setError('Tick the explicit human approval box before promoting.');
      return;
    }
    setActionBusy(true);
    setError(null);
    try {
      const updated = await phase11Api.promoteArtifact(promoteTarget.id, token, {
        approved_by: promoteBy.trim(),
        confirm: true,
        note: promoteNote.trim(),
      });
      setNotice(`${updated.identity} v${updated.version} promoted. This can be rolled back.`);
      setPromoteTarget(null);
      setPromoteBy('');
      setPromoteConfirm(false);
      setPromoteNote('');
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  };

  const rollback = async () => {
    if (!token || !rollbackTarget || actionBusy) return;
    if (!rollbackBy.trim() || !rollbackReason.trim()) {
      setError('Enter an approver and a rollback reason.');
      return;
    }
    setActionBusy(true);
    setError(null);
    try {
      const updated = await phase11Api.rollbackArtifact(rollbackTarget.id, token, {
        approved_by: rollbackBy.trim(),
        reason: rollbackReason.trim(),
      });
      setNotice(`${updated.identity} v${updated.version} rolled back.`);
      setRollbackTarget(null);
      setRollbackBy('');
      setRollbackReason('');
      await loadAll();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setActionBusy(false);
    }
  };

  if (loading && !overview) {
    return (
      <div className="ws-content">
        <div className="ws-card" aria-busy="true"><p className="ws-muted">Loading Model Forge…</p></div>
      </div>
    );
  }

  return (
    <div className="ws-content">
      <div className="ws-page-head">
        <div>
          <span className="ws-eyebrow">Emberline Model Forge</span>
          <h1>Model development, with lineage.</h1>
          <p>
            Dataset engineering, isolated Unsloth QLoRA training records, Evaluation Lab and a
            reversible artifact pipeline. The API never starts training or downloads weights.
          </p>
        </div>
        <div className="ws-row">
          <span className="ws-badge">Curated dk_* unchanged</span>
          <span className="ws-badge warn">External GPU required for training</span>
        </div>
      </div>

      {error ? <div className="ws-error" role="alert" style={{ marginBottom: '1rem' }}>{error}</div> : null}
      {notice ? <div className="ws-ok" role="status" style={{ marginBottom: '1rem' }}>{notice}</div> : null}
      {!token && ready ? <div className="ws-note" style={{ marginBottom: '1rem' }}>Sign in to load your Forge records.</div> : null}

      <div className="ws-tabs" role="tablist" aria-label="Model Forge sections">
        {TABS.map((item) => (
          <button
            key={item.key}
            type="button"
            role="tab"
            aria-selected={tab === item.key}
            className={`ws-tab ${tab === item.key ? 'active' : ''}`}
            onClick={() => setTab(item.key)}
          >
            {item.label}
            {item.key === 'datasets' ? <span className="count">{datasets.length}</span> : null}
            {item.key === 'experiments' ? <span className="count">{experiments.length}</span> : null}
            {item.key === 'evaluations' ? <span className="count">{evaluations.length}</span> : null}
            {item.key === 'registry' || item.key === 'releases' ? <span className="count">{artifacts.length}</span> : null}
          </button>
        ))}
      </div>

      {tab === 'overview' ? (
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <div className="ws-grid four">
            <div className="ws-card ws-kpi"><span>Datasets</span><strong>{overview?.counts.datasets ?? 0}</strong><small>Validated drafts</small></div>
            <div className="ws-card ws-kpi"><span>Experiments</span><strong>{overview?.counts.experiments ?? 0}</strong><small>External training records</small></div>
            <div className="ws-card ws-kpi"><span>Evaluations</span><strong>{overview?.counts.evaluations ?? 0}</strong><small>Base vs candidate results</small></div>
            <div className="ws-card ws-kpi"><span>Artifacts</span><strong>{overview?.counts.artifacts ?? 0}</strong><small>{overview?.counts.promotion_ready ?? 0} promotion ready</small></div>
          </div>

          <div className="ws-grid two">
            <section className="ws-card">
              <div className="ws-card-head"><h2>Training environment</h2><span className="ws-badge warn">Isolated</span></div>
              <p className="ws-muted">
                {overview?.training_environment.message ||
                  'Training is isolated from the production API and requires an external GPU host.'}
              </p>
              <dl className="ws-kv" style={{ marginTop: '0.9rem' }}>
                <dt>Production API trains</dt>
                <dd>{overview?.training_environment.production_api_runs_training ? 'Yes' : 'No'}</dd>
                <dt>External GPU required</dt>
                <dd>{overview?.training_environment.external_gpu_required ? 'Yes' : 'No'}</dd>
                <dt>Base models registered</dt>
                <dd>{overview?.counts.base_models ?? baseModels.length}</dd>
                <dt>Candidate identity example</dt>
                <dd className="ws-mono">{candidateExample}</dd>
                <dt>Curated identities kept</dt>
                <dd className="ws-mono">{(overview?.curated_identities_unchanged || curatedIdentities).join(', ')}</dd>
              </dl>
            </section>

            <section className="ws-card">
              <div className="ws-card-head"><h2>Latest activity</h2><span className="ws-badge">Real records</span></div>
              {overview?.latest_experiment ? (
                <dl className="ws-kv">
                  <dt>Latest experiment</dt>
                  <dd>{overview.latest_experiment.name} · {overview.latest_experiment.status}</dd>
                  <dt>Run ID</dt>
                  <dd className="ws-mono">{overview.latest_experiment.run_id}</dd>
                  <dt>Base model</dt>
                  <dd>{overview.latest_experiment.base_model}</dd>
                  <dt>Created</dt>
                  <dd>{formatDate(overview.latest_experiment.created_at)}</dd>
                </dl>
              ) : (
                <p className="ws-muted">No training experiments registered yet. Run the training CLI on a suitable GPU host, then register the real run here.</p>
              )}
              {overview?.latest_evaluation ? (
                <dl className="ws-kv" style={{ marginTop: '1rem' }}>
                  <dt>Latest evaluation</dt>
                  <dd>{overview.latest_evaluation.name} · {overview.latest_evaluation.status}</dd>
                  <dt>Candidate</dt>
                  <dd>{overview.latest_evaluation.candidate_model}</dd>
                  <dt>Promotion eligible</dt>
                  <dd>{overview.latest_evaluation.promotion_eligible ? 'Yes' : 'No'}</dd>
                </dl>
              ) : null}
              <div className="ws-note" style={{ marginTop: '1rem' }}>
                <strong>Browser compatibility</strong>
                <p style={{ marginTop: '0.3rem' }}>{browserNote || 'Compatibility is not verified until an ONNX export and runtime check exists.'}</p>
              </div>
            </section>
          </div>

          <section className="ws-card">
            <div className="ws-card-head"><h2>Promotion-ready candidates</h2><span className="ws-badge">{overview?.promotion_ready_identities.length ?? 0}</span></div>
            {overview?.promotion_ready_identities.length ? (
              <div className="ws-row">
                {overview.promotion_ready_identities.map((identity) => (
                  <span key={identity} className="ws-badge ok"><CheckCircle2 size={11} /> {identity}</span>
                ))}
              </div>
            ) : (
              <p className="ws-muted">No candidate meets all eight promotion gates yet.</p>
            )}
          </section>
        </div>
      ) : null}

      {tab === 'base-models' ? (
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <div className="ws-note">
            Verified {verifiedAt || '2026-12-16'}. Revisions are pinned; experiments accept only these
            base models and revisions. The ONNX conversion is an inference export, not a training
            checkpoint. The four curated identities ({curatedIdentities.join(', ')}) are unchanged.
          </div>
          <div className="ws-grid two">
            {baseModels.map((model) => (
              <article key={model.id} className="ws-card">
                <div className="ws-card-head">
                  <h2>{model.label}</h2>
                  <div className="ws-row">
                    {model.recommended ? <span className="ws-badge hot">Recommended</span> : null}
                    {model.unsloth_supported ? <span className="ws-badge ok">Unsloth</span> : null}
                    <span className="ws-badge">{titleCase(model.license)}</span>
                  </div>
                </div>
                <dl className="ws-kv">
                  <dt>Model ID</dt><dd className="ws-mono">{model.id}</dd>
                  <dt>Revision</dt><dd className="ws-mono">{model.revision || 'Not pinned (inference export only)'}</dd>
                  <dt>Parameters</dt><dd>{model.parameters}</dd>
                  <dt>Context</dt><dd>{model.context_length.toLocaleString()} tokens</dd>
                  <dt>Architecture</dt><dd>{model.architecture}</dd>
                  <dt>Tokenizer</dt><dd>{model.tokenizer}</dd>
                  <dt>Chat template</dt><dd>{model.chat_template ? 'Present' : 'Not confirmed'}</dd>
                  <dt>Role</dt><dd>{titleCase(model.role)}</dd>
                  <dt>License</dt><dd>{model.license_url ? <a href={model.license_url} target="_blank" rel="noreferrer" className="ws-link">{model.license}</a> : model.license}</dd>
                </dl>
                <p className="ws-muted" style={{ marginTop: '0.8rem' }}>{model.notes}</p>
              </article>
            ))}
          </div>
        </div>
      ) : null}

      {tab === 'datasets' ? (
        <div className="ws-grid sidebar">
          <section className="ws-card">
            <div className="ws-card-head"><h2>New dataset</h2><Database size={15} style={{ color: 'var(--copper)' }} /></div>
            <form className="ws-form-stack" onSubmit={createDataset}>
              <div className="ws-field">
                <label htmlFor="ds-name">Name</label>
                <input id="ds-name" className="ws-input" value={datasetForm.name} onChange={(event) => setDatasetForm({ ...datasetForm, name: event.target.value })} maxLength={160} required />
              </div>
              <div className="ws-field">
                <label htmlFor="ds-description">Description</label>
                <input id="ds-description" className="ws-input" value={datasetForm.description} onChange={(event) => setDatasetForm({ ...datasetForm, description: event.target.value })} maxLength={2000} />
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="ds-source">Source / provenance (required)</label>
                  <input id="ds-source" className="ws-input" value={datasetForm.source} onChange={(event) => setDatasetForm({ ...datasetForm, source: event.target.value })} placeholder="e.g. Internal authored SFT examples" maxLength={300} required />
                </div>
                <div className="ws-field">
                  <label htmlFor="ds-license">License (required)</label>
                  <input id="ds-license" className="ws-input" value={datasetForm.license} onChange={(event) => setDatasetForm({ ...datasetForm, license: event.target.value })} placeholder="apache-2.0, mit, cc-by-4.0…" maxLength={120} required />
                </div>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="ds-license-url">License URL</label>
                  <input id="ds-license-url" className="ws-input" value={datasetForm.license_url} onChange={(event) => setDatasetForm({ ...datasetForm, license_url: event.target.value })} maxLength={400} placeholder="https://…" />
                </div>
                <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                  <div className="ws-field">
                    <label htmlFor="ds-task">Task category</label>
                    <input id="ds-task" className="ws-input" value={datasetForm.task_category} onChange={(event) => setDatasetForm({ ...datasetForm, task_category: event.target.value })} maxLength={80} />
                  </div>
                  <div className="ws-field">
                    <label htmlFor="ds-lang">Language</label>
                    <input id="ds-lang" className="ws-input" value={datasetForm.language} onChange={(event) => setDatasetForm({ ...datasetForm, language: event.target.value })} maxLength={32} />
                  </div>
                </div>
              </div>
              <label className="auth-check" style={{ color: 'var(--muted)' }}>
                <input type="checkbox" checked={datasetForm.license_confirmed} onChange={(event) => setDatasetForm({ ...datasetForm, license_confirmed: event.target.checked })} />
                I confirm the source and license permit fine-tuning this dataset.
              </label>
              <label className="auth-check" style={{ color: 'var(--muted)' }}>
                <input type="checkbox" checked={datasetForm.redact_pii} onChange={(event) => setDatasetForm({ ...datasetForm, redact_pii: event.target.checked })} />
                Redact detected PII before storing (recommended)
              </label>
              <div className="ws-field">
                <label htmlFor="ds-entries">Conversations (JSONL, one object per line)</label>
                <textarea
                  id="ds-entries"
                  className="ws-textarea"
                  value={datasetForm.entriesText}
                  onChange={(event) => setDatasetForm({ ...datasetForm, entriesText: event.target.value })}
                  rows={8}
                  placeholder={'{"messages":[{"role":"system","content":"You are a precise assistant."},{"role":"user","content":"Say ready."},{"role":"assistant","content":"Ready."}]}'}
                  style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }}
                />
                <span className="hint">
                  Each line needs a messages array with system/user/assistant roles. Private
                  conversations and private documents must not be used without explicit rights.
                </span>
              </div>
              {validationReport ? (
                <div className="ws-note">
                  <strong>Validation preview</strong>
                  <pre className="ws-mono" style={{ marginTop: '0.4rem', whiteSpace: 'pre-wrap' }}>
                    {JSON.stringify(validationReport, null, 2)}
                  </pre>
                </div>
              ) : null}
              <div className="ws-row">
                <button type="button" className="ws-btn" onClick={() => void validateDataset()} disabled={datasetBusy || !datasetForm.entriesText.trim()}>
                  {datasetBusy ? 'Working…' : 'Validate only'}
                </button>
                <button type="submit" className="ws-btn primary" disabled={datasetBusy}>
                  {datasetBusy ? 'Saving…' : 'Validate and save dataset'}
                </button>
              </div>
            </form>
          </section>

          <div className="ws-grid" style={{ gap: '1rem' }}>
            <section className="ws-card">
              <div className="ws-card-head"><h2>Datasets</h2><span className="ws-badge">{datasets.length}</span></div>
              {datasets.length === 0 ? (
                <div className="ws-empty">
                  <h3>No datasets yet</h3>
                  <p>Create a dataset from licensed JSONL conversations. Each saved version records a hash, split summary, provenance and quality report.</p>
                </div>
              ) : (
                <div className="ws-list">
                  {datasets.map((dataset) => (
                    <div key={dataset.id} className="ws-list-row">
                      <div className="grow">
                        <strong>{dataset.name} <span className="ws-badge">v{dataset.version}</span></strong>
                        <p>{dataset.description || 'No description'}</p>
                        <p className="meta">
                          {dataset.row_count} rows · {dataset.license} · {dataset.task_category}/{dataset.language} · hash{' '}
                          <span className="ws-mono">{shortHash(dataset.content_hash)}</span> · {formatDate(dataset.updated_at)}
                        </p>
                        <p className="meta">Source: {dataset.source}</p>
                        <div className="ws-row" style={{ marginTop: '0.45rem' }}>
                          <button type="button" className="ws-btn sm" onClick={() => void inspectDataset(dataset)}>Inspect</button>
                          <button type="button" className="ws-btn sm" onClick={() => void exportDataset(dataset)}><ArrowDownToLine size={12} /> Export JSONL</button>
                          <button type="button" className="ws-btn sm danger" onClick={() => void deleteDataset(dataset)}><Trash2 size={12} /> Delete</button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>

            {selectedDataset ? (
              <section className="ws-card">
                <div className="ws-card-head">
                  <h2>{selectedDataset.name} · v{selectedDataset.version}</h2>
                  <button type="button" className="ws-btn sm" onClick={() => setSelectedDataset(null)}>Close</button>
                </div>
                <dl className="ws-kv">
                  <dt>Content hash</dt><dd className="ws-mono">{selectedDataset.content_hash}</dd>
                  <dt>License</dt><dd>{selectedDataset.license}{selectedDataset.license_url ? ` · ${selectedDataset.license_url}` : ''}</dd>
                  <dt>Source</dt><dd>{selectedDataset.source}</dd>
                  <dt>Rows</dt><dd>{selectedDataset.row_count}</dd>
                </dl>
                <details style={{ marginTop: '0.8rem' }}>
                  <summary className="ws-label" style={{ cursor: 'pointer' }}>Quality report</summary>
                  <pre className="ws-output ws-mono" style={{ marginTop: '0.4rem' }}>{JSON.stringify(selectedDataset.quality_report, null, 2)}</pre>
                </details>
                <details style={{ marginTop: '0.6rem' }}>
                  <summary className="ws-label" style={{ cursor: 'pointer' }}>Entry preview (first 50)</summary>
                  <div className="ws-list" style={{ marginTop: '0.4rem' }}>
                    {(selectedDataset.entries || []).map((entry, index) => (
                      <div key={index} className="ws-list-row">
                        <div className="grow">
                          <strong>Entry {index + 1}</strong>
                          {(entry.messages || []).map((message, messageIndex) => (
                            <p key={messageIndex} className="ws-mono" style={{ marginTop: '0.25rem' }}>
                              <strong style={{ color: 'var(--copper)' }}>{message.role}:</strong> {String(message.content).slice(0, 280)}
                            </p>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </details>
                <div style={{ marginTop: '1rem', borderTop: '1px solid var(--hairline-soft)', paddingTop: '0.9rem' }}>
                  <strong style={{ fontSize: '0.8rem' }}>Add a new version</strong>
                  <div className="ws-form-stack" style={{ marginTop: '0.5rem' }}>
                    <textarea
                      className="ws-textarea"
                      value={versionText}
                      onChange={(event) => setVersionText(event.target.value)}
                      rows={5}
                      placeholder="Paste the full updated JSONL dataset…"
                      style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }}
                    />
                    <label className="auth-check" style={{ color: 'var(--muted)' }}>
                      <input type="checkbox" checked={versionConfirmed} onChange={(event) => setVersionConfirmed(event.target.checked)} />
                      Source and license confirmed for this version
                    </label>
                    <label className="auth-check" style={{ color: 'var(--muted)' }}>
                      <input type="checkbox" checked={versionRedact} onChange={(event) => setVersionRedact(event.target.checked)} />
                      Redact detected PII
                    </label>
                    <button type="button" className="ws-btn primary" onClick={() => void addVersion(selectedDataset)} disabled={datasetBusy || !versionText.trim() || !versionConfirmed}>
                      {datasetBusy ? 'Saving…' : 'Create next version'}
                    </button>
                  </div>
                </div>
              </section>
            ) : null}
          </div>
        </div>
      ) : null}

      {tab === 'experiments' ? (
        <div className="ws-grid sidebar">
          <section className="ws-card">
            <div className="ws-card-head"><h2>Register a training run</h2><FlaskConical size={15} style={{ color: 'var(--copper)' }} /></div>
            <div className="ws-note" style={{ marginBottom: '0.8rem' }}>
              Register real runs executed with the training CLI on an external GPU host. The API
              never starts training and this form does not create fake progress. Only enter actual
              run IDs, statuses, logs and metrics.
            </div>
            <form className="ws-form-stack" onSubmit={registerExperiment}>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="exp-run">Run ID</label>
                  <input id="exp-run" className="ws-input" value={experimentForm.run_id} onChange={(event) => setExperimentForm({ ...experimentForm, run_id: event.target.value })} placeholder="dk_delta-sft-candidate-v0" maxLength={100} required />
                </div>
                <div className="ws-field">
                  <label htmlFor="exp-name">Name</label>
                  <input id="exp-name" className="ws-input" value={experimentForm.name} onChange={(event) => setExperimentForm({ ...experimentForm, name: event.target.value })} placeholder="Candidate v0" maxLength={160} required />
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="exp-base">Base model (verified registry)</label>
                <select id="exp-base" className="ws-select" value={experimentForm.baseModelId} onChange={(event) => setExperimentForm({ ...experimentForm, baseModelId: event.target.value })}>
                  {trainingModels.map((model) => (
                    <option key={model.id} value={model.id}>{model.label} · {model.license}</option>
                  ))}
                </select>
                <span className="hint">Pinned revision: <span className="ws-mono">{modelById(experimentForm.baseModelId)?.revision || 'unavailable'}</span></span>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="exp-dataset">Dataset (optional)</label>
                  <select id="exp-dataset" className="ws-select" value={experimentForm.datasetId} onChange={(event) => setExperimentForm({ ...experimentForm, datasetId: event.target.value })}>
                    <option value="">No linked dataset</option>
                    {datasets.map((dataset) => (
                      <option key={dataset.id} value={dataset.id}>{dataset.name} v{dataset.version}</option>
                    ))}
                  </select>
                  {selectedDatasetForForm ? <span className="hint">Hash: <span className="ws-mono">{shortHash(selectedDatasetForForm.content_hash)}</span></span> : null}
                </div>
                <div className="ws-field">
                  <label htmlFor="exp-status">Actual run status</label>
                  <select id="exp-status" className="ws-select" value={experimentForm.status} onChange={(event) => setExperimentForm({ ...experimentForm, status: event.target.value })}>
                    <option value="planned">Planned</option>
                    <option value="running">Running</option>
                    <option value="completed">Completed</option>
                    <option value="failed">Failed</option>
                    <option value="cancelled">Cancelled</option>
                  </select>
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="exp-config">Training configuration (JSON)</label>
                <textarea id="exp-config" className="ws-textarea" value={experimentForm.configText} onChange={(event) => setExperimentForm({ ...experimentForm, configText: event.target.value })} rows={8} style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
              </div>
              <details>
                <summary className="ws-label" style={{ cursor: 'pointer' }}>Hardware, library versions and validation metrics (optional JSON from the real run)</summary>
                <div className="ws-form-stack" style={{ marginTop: '0.6rem' }}>
                  <div className="ws-field">
                    <label htmlFor="exp-hardware">Hardware JSON</label>
                    <textarea id="exp-hardware" className="ws-textarea" value={experimentForm.hardwareText} onChange={(event) => setExperimentForm({ ...experimentForm, hardwareText: event.target.value })} rows={3} placeholder='{"gpu":"…","vram_gb":…}' style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                  </div>
                  <div className="ws-field">
                    <label htmlFor="exp-libraries">Library versions JSON</label>
                    <textarea id="exp-libraries" className="ws-textarea" value={experimentForm.librariesText} onChange={(event) => setExperimentForm({ ...experimentForm, librariesText: event.target.value })} rows={3} placeholder='{"unsloth":"2026.12.9","transformers":"4.57.6"}' style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                  </div>
                  <div className="ws-field">
                    <label htmlFor="exp-validation">Validation metrics JSON</label>
                    <textarea id="exp-validation" className="ws-textarea" value={experimentForm.validationText} onChange={(event) => setExperimentForm({ ...experimentForm, validationText: event.target.value })} rows={3} placeholder='{"eval_loss":…}' style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                  </div>
                </div>
              </details>
              <div className="ws-field">
                <label htmlFor="exp-error">Error information (only if the real run failed)</label>
                <input id="exp-error" className="ws-input" value={experimentForm.error} onChange={(event) => setExperimentForm({ ...experimentForm, error: event.target.value })} maxLength={2000} />
              </div>
              <button type="submit" className="ws-btn primary" disabled={experimentBusy || !token}>
                {experimentBusy ? 'Registering…' : 'Register experiment record'}
              </button>
            </form>
          </section>

          <section className="ws-card">
            <div className="ws-card-head"><h2>Registered experiments</h2><span className="ws-badge">{experiments.length}</span></div>
            {experiments.length === 0 ? (
              <div className="ws-empty">
                <h3>No experiments yet</h3>
                <p>
                  No training has run from this deployment. On a suitable GPU host, prepare a dataset
                  and run <code className="ws-mono">python training/scripts/forge.py launch-train --config training/configs/sft_qwen3_4b_qlora.json --dataset-dir training/datasets/processed/… --confirm-gpu-training</code>,
                  then register the actual run here.
                </p>
              </div>
            ) : (
              <div className="ws-grid" style={{ gap: '0.8rem' }}>
                {experiments.map((experiment) => (
                  <article key={experiment.id} className="ws-card">
                    <div className="ws-card-head">
                      <div>
                        <h3>{experiment.name}</h3>
                        <p className="ws-faint ws-mono">{experiment.run_id}</p>
                      </div>
                      <span className={`ws-badge ${experiment.status === 'completed' ? 'ok' : experiment.status === 'failed' ? 'warn' : 'hot'}`}>{experiment.status}</span>
                    </div>
                    <dl className="ws-kv">
                      <dt>Base model</dt><dd>{experiment.base_model}</dd>
                      <dt>Revision</dt><dd className="ws-mono">{experiment.base_revision}</dd>
                      <dt>Dataset hash</dt><dd className="ws-mono">{experiment.dataset_hash || 'Not linked'}</dd>
                      <dt>Created</dt><dd>{formatDateTime(experiment.created_at)}</dd>
                      <dt>Started</dt><dd>{formatDateTime(experiment.started_at)}</dd>
                      <dt>Finished</dt><dd>{formatDateTime(experiment.finished_at)}</dd>
                      {experiment.checkpoint_paths?.length ? (<><dt>Checkpoints</dt><dd className="ws-mono">{experiment.checkpoint_paths.join(', ')}</dd></>) : null}
                    </dl>
                    {experiment.error ? <div className="ws-error" style={{ marginTop: '0.6rem' }}>{experiment.error}</div> : null}
                    <details style={{ marginTop: '0.6rem' }}>
                      <summary className="ws-label" style={{ cursor: 'pointer' }}>Configuration, library versions, hardware and metrics</summary>
                      <pre className="ws-output ws-mono" style={{ marginTop: '0.4rem' }}>
                        {JSON.stringify({
                          config: experiment.config,
                          library_versions: experiment.library_versions,
                          hardware: experiment.hardware,
                          loss_history: experiment.loss_history,
                          validation_metrics: experiment.validation_metrics,
                        }, null, 2)}
                      </pre>
                    </details>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : null}

      {tab === 'evaluations' ? (
        <div className="ws-grid sidebar">
          <section className="ws-card">
            <div className="ws-card-head"><h2>Record an evaluation</h2><Gauge size={15} style={{ color: 'var(--copper)' }} /></div>
            <div className="ws-note" style={{ marginBottom: '0.8rem' }}>
              Evaluation Lab shows only real registered results. Training loss alone is not evidence
              of improvement. Category scores compare the base model and the candidate. Use the
              training CLI <code className="ws-mono">compare</code> command to produce comparison JSON
              from labelled checks; the offline benchmark structure check does not measure accuracy.
            </div>
            <form className="ws-form-stack" onSubmit={registerEvaluation}>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="eval-name">Name</label>
                  <input id="eval-name" className="ws-input" value={evaluationForm.name} onChange={(event) => setEvaluationForm({ ...evaluationForm, name: event.target.value })} placeholder="Base vs candidate v0" maxLength={160} required />
                </div>
                <div className="ws-field">
                  <label htmlFor="eval-experiment">Experiment (optional)</label>
                  <select id="eval-experiment" className="ws-select" value={evaluationForm.experimentId} onChange={(event) => setEvaluationForm({ ...evaluationForm, experimentId: event.target.value })}>
                    <option value="">No linked experiment</option>
                    {experiments.map((item) => (
                      <option key={item.id} value={item.id}>{item.name} · {item.run_id}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="eval-base">Base model</label>
                  <input id="eval-base" className="ws-input" value={evaluationForm.baseModel} onChange={(event) => setEvaluationForm({ ...evaluationForm, baseModel: event.target.value })} maxLength={200} required />
                </div>
                <div className="ws-field">
                  <label htmlFor="eval-candidate">Candidate model</label>
                  <input id="eval-candidate" className="ws-input" value={evaluationForm.candidateModel} onChange={(event) => setEvaluationForm({ ...evaluationForm, candidateModel: event.target.value })} maxLength={200} required />
                </div>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="eval-dataset">Dataset version</label>
                  <input id="eval-dataset" className="ws-input" value={evaluationForm.datasetVersion} onChange={(event) => setEvaluationForm({ ...evaluationForm, datasetVersion: event.target.value })} placeholder="e.g. dataset-v1" maxLength={64} />
                </div>
                <div className="ws-field">
                  <label htmlFor="eval-status">Evaluation status</label>
                  <select id="eval-status" className="ws-select" value={evaluationForm.status} onChange={(event) => setEvaluationForm({ ...evaluationForm, status: event.target.value })}>
                    <option value="completed">Completed (with results)</option>
                    <option value="pending">Pending</option>
                    <option value="failed">Failed</option>
                  </select>
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="eval-results">Overall results JSON</label>
                <textarea id="eval-results" className="ws-textarea" value={evaluationForm.resultsText} onChange={(event) => setEvaluationForm({ ...evaluationForm, resultsText: event.target.value })} rows={4} placeholder='{"baseline":0.84,"candidate":0.87}' style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                <span className="hint">Example keys: baseline and candidate overall scores.</span>
              </div>
              <div className="ws-field">
                <label htmlFor="eval-categories">Category-level results JSON</label>
                <textarea id="eval-categories" className="ws-textarea" value={evaluationForm.categoryText} onChange={(event) => setEvaluationForm({ ...evaluationForm, categoryText: event.target.value })} rows={6} placeholder='{"instruction_following":{"baseline":0.8,"candidate":0.9},"refusal_correctness":{"baseline":1.0,"candidate":0.6}}' style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                <span className="hint">Each category maps to baseline and candidate scores. A critical drop creates a regression flag and blocks promotion.</span>
              </div>
              <div className="ws-field">
                <label htmlFor="eval-flags">Additional regression flags (comma separated, optional)</label>
                <input id="eval-flags" className="ws-input" value={evaluationForm.flags} onChange={(event) => setEvaluationForm({ ...evaluationForm, flags: event.target.value })} placeholder="critical:refusal_regression, warning:verbose" />
              </div>
              <button type="submit" className="ws-btn primary" disabled={evaluationBusy || !token}>
                {evaluationBusy ? 'Recording…' : 'Record evaluation results'}
              </button>
            </form>
          </section>

          <section className="ws-card">
            <div className="ws-card-head"><h2>Evaluation results</h2><span className="ws-badge">{evaluations.length}</span></div>
            {evaluations.length === 0 ? (
              <div className="ws-empty">
                <h3>No evaluations registered</h3>
                <p>No benchmark leaderboard is fabricated here. Register a completed comparison to see category breakdowns, regression warnings and promotion eligibility.</p>
              </div>
            ) : (
              <div className="ws-grid" style={{ gap: '0.8rem' }}>
                {evaluations.map((evaluation) => {
                  const comparison = (evaluation.results as { comparison?: { categories?: Record<string, { baseline?: number; candidate?: number; delta?: number; regression?: string | null }>; overall?: { baseline?: number; candidate?: number; delta?: number } } }).comparison;
                  const categories = comparison?.categories || {};
                  return (
                    <article key={evaluation.id} className="ws-card">
                      <div className="ws-card-head">
                        <div>
                          <h3>{evaluation.name}</h3>
                          <p className="ws-faint">{evaluation.base_model} → {evaluation.candidate_model}</p>
                        </div>
                        <div className="ws-row">
                          <span className={`ws-badge ${evaluation.status === 'completed' ? 'ok' : evaluation.status === 'failed' ? 'warn' : ''}`}>{evaluation.status}</span>
                          <span className={`ws-badge ${evaluation.promotion_eligible ? 'ok' : 'warn'}`}>
                            {evaluation.promotion_eligible ? 'Promotion eligible' : 'Not eligible'}
                          </span>
                        </div>
                      </div>
                      <dl className="ws-kv">
                        <dt>Dataset version</dt><dd>{evaluation.dataset_version || 'Not recorded'}</dd>
                        <dt>Recorded</dt><dd>{formatDateTime(evaluation.created_at)}</dd>
                        <dt>Completed</dt><dd>{formatDateTime(evaluation.completed_at)}</dd>
                        {comparison?.overall ? (
                          <>
                            <dt>Overall</dt>
                            <dd>Baseline {formatNumber(comparison.overall.baseline)} · Candidate {formatNumber(comparison.overall.candidate)} · Delta {formatNumber(comparison.overall.delta)}</dd>
                          </>
                        ) : null}
                      </dl>
                      {evaluation.regression_flags.length > 0 ? (
                        <div className="ws-error" style={{ marginTop: '0.6rem' }}>
                          <strong>Regression warnings:</strong> {evaluation.regression_flags.join(', ')}
                        </div>
                      ) : (
                        <p className="ws-faint" style={{ marginTop: '0.5rem' }}>No regression flags recorded.</p>
                      )}
                      {Object.keys(categories).length > 0 ? (
                        <div className="ws-table-wrap" style={{ marginTop: '0.8rem' }}>
                          <table className="ws-table">
                            <thead><tr><th>Category</th><th>Baseline</th><th>Candidate</th><th>Delta</th><th>Flag</th></tr></thead>
                            <tbody>
                              {Object.entries(categories).map(([name, values]) => (
                                <tr key={name}>
                                  <td>{titleCase(name)}</td>
                                  <td>{formatNumber(values.baseline)}</td>
                                  <td>{formatNumber(values.candidate)}</td>
                                  <td>{formatNumber(values.delta)}</td>
                                  <td>{values.regression ? <span className="ws-badge warn">{values.regression}</span> : '—'}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : null}
                      <details style={{ marginTop: '0.6rem' }}>
                        <summary className="ws-label" style={{ cursor: 'pointer' }}>Raw stored results and categories</summary>
                        <pre className="ws-output ws-mono" style={{ marginTop: '0.4rem' }}>{JSON.stringify({ results: evaluation.results, category_results: evaluation.category_results }, null, 2)}</pre>
                      </details>
                    </article>
                  );
                })}
              </div>
            )}
          </section>
        </div>
      ) : null}

      {tab === 'registry' ? (
        <div className="ws-grid sidebar">
          <section className="ws-card">
            <div className="ws-card-head"><h2>Register an artifact</h2><Rocket size={15} style={{ color: 'var(--copper)' }} /></div>
            <div className="ws-note" style={{ marginBottom: '0.8rem' }}>
              Only metadata, checksums and the model card are stored in PostgreSQL. Model weights stay
              in separate artifact storage and are never committed or uploaded automatically. A
              candidate identity must start with <span className="ws-mono">emberline:</span> and cannot
              use a curated dk_* name.
            </div>
            <form className="ws-form-stack" onSubmit={registerArtifact}>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="art-experiment">Experiment</label>
                  <select id="art-experiment" className="ws-select" value={artifactForm.experimentId} onChange={(event) => setArtifactForm({ ...artifactForm, experimentId: event.target.value })}>
                    <option value="">No experiment linked</option>
                    {experiments.map((item) => (
                      <option key={item.id} value={item.id}>{item.name} · {item.run_id}</option>
                    ))}
                  </select>
                </div>
                <div className="ws-field">
                  <label htmlFor="art-evaluation">Evaluation</label>
                  <select id="art-evaluation" className="ws-select" value={artifactForm.evaluationId} onChange={(event) => setArtifactForm({ ...artifactForm, evaluationId: event.target.value })}>
                    <option value="">No evaluation linked</option>
                    {evaluations.map((item) => (
                      <option key={item.id} value={item.id}>{item.name} · {item.status}</option>
                    ))}
                  </select>
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="art-identity">Candidate identity</label>
                <input id="art-identity" className="ws-input ws-mono" value={artifactForm.identity} onChange={(event) => setArtifactForm({ ...artifactForm, identity: event.target.value })} placeholder={candidateExample} required />
              </div>
              <div className="ws-grid three" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="art-kind">Kind</label>
                  <select id="art-kind" className="ws-select" value={artifactForm.kind} onChange={(event) => setArtifactForm({ ...artifactForm, kind: event.target.value })}>
                    {['adapter', 'merged', 'quantized', 'onnx', 'gguf'].map((kind) => <option key={kind} value={kind}>{kind}</option>)}
                  </select>
                </div>
                <div className="ws-field">
                  <label htmlFor="art-format">Inference format</label>
                  <select id="art-format" className="ws-select" value={artifactForm.inferenceFormat} onChange={(event) => setArtifactForm({ ...artifactForm, inferenceFormat: event.target.value })}>
                    {['adapter', 'merged', 'onnx', 'gguf', 'unknown'].map((format) => <option key={format} value={format}>{format}</option>)}
                  </select>
                </div>
                <div className="ws-field">
                  <label htmlFor="art-version">Version</label>
                  <input id="art-version" className="ws-input" value={artifactForm.version} onChange={(event) => setArtifactForm({ ...artifactForm, version: event.target.value })} maxLength={40} required />
                </div>
              </div>
              <div className="ws-field">
                <label htmlFor="art-base">Base model (verified)</label>
                <select id="art-base" className="ws-select" value={artifactForm.baseModelId} onChange={(event) => setArtifactForm({ ...artifactForm, baseModelId: event.target.value })}>
                  {trainingModels.map((model) => (
                    <option key={model.id} value={model.id}>{model.label} · {model.license}</option>
                  ))}
                </select>
                <span className="hint">Revision: <span className="ws-mono">{modelById(artifactForm.baseModelId)?.revision || 'unavailable'}</span></span>
              </div>
              <div className="ws-field">
                <label htmlFor="art-uri">Artifact storage URI (not in PostgreSQL)</label>
                <input id="art-uri" className="ws-input" value={artifactForm.artifactUri} onChange={(event) => setArtifactForm({ ...artifactForm, artifactUri: event.target.value })} placeholder="s3://…, gs://…, https://… or local://artifacts/…" maxLength={500} required />
                <span className="hint">Metadata reference only. The backend never fetches this URI.</span>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="art-checksum">SHA-256 checksum (64 hex chars)</label>
                  <input id="art-checksum" className="ws-input ws-mono" value={artifactForm.checksum} onChange={(event) => setArtifactForm({ ...artifactForm, checksum: event.target.value })} placeholder="From the training CLI artifact manifest" maxLength={64} pattern="[0-9a-fA-F]{64}" required />
                </div>
                <div className="ws-field">
                  <label htmlFor="art-license">License</label>
                  <input id="art-license" className="ws-input" value={artifactForm.license} onChange={(event) => setArtifactForm({ ...artifactForm, license: event.target.value })} maxLength={120} required />
                </div>
              </div>
              <div className="ws-grid two" style={{ gap: '0.6rem' }}>
                <div className="ws-field">
                  <label htmlFor="art-validation">Validation state</label>
                  <select id="art-validation" className="ws-select" value={artifactForm.validationState} onChange={(event) => setArtifactForm({ ...artifactForm, validationState: event.target.value })}>
                    <option value="unvalidated">Unvalidated</option>
                    <option value="validated">Validated</option>
                    <option value="failed">Failed</option>
                  </select>
                </div>
                <div className="ws-grid two" style={{ gap: '0.5rem', alignContent: 'end' }}>
                  <label className="auth-check" style={{ color: 'var(--muted)' }}>
                    <input type="checkbox" checked={artifactForm.licenseVerified} onChange={(event) => setArtifactForm({ ...artifactForm, licenseVerified: event.target.checked })} />
                    License verified
                  </label>
                  <label className="auth-check" style={{ color: 'var(--muted)' }}>
                    <input type="checkbox" checked={artifactForm.runtimeCompatible} onChange={(event) => setArtifactForm({ ...artifactForm, runtimeCompatible: event.target.checked })} />
                    Declared runtime compatible (not runtime-verified)
                  </label>
                  <label className="auth-check" style={{ color: 'var(--muted)', gridColumn: '1 / -1' }}>
                    <input type="checkbox" checked={artifactForm.browserCompatible} onChange={(event) => setArtifactForm({ ...artifactForm, browserCompatible: event.target.checked })} />
                    Declared browser (Transformers.js ONNX) compatible (not runtime-verified)
                  </label>
                </div>
              </div>
              <div className="ws-field">
                <div className="ws-row between">
                  <label htmlFor="art-card">Model card</label>
                  <button type="button" className="ws-btn sm" onClick={fillModelCard}>Fill from linked records</button>
                </div>
                <textarea id="art-card" className="ws-textarea" value={artifactForm.modelCard} onChange={(event) => setArtifactForm({ ...artifactForm, modelCard: event.target.value })} rows={8} placeholder="Must include Identity, Base Model, License, Training Method, Evaluation and Limitations sections." style={{ fontFamily: 'ui-monospace, Menlo, Consolas, monospace', fontSize: '0.72rem' }} />
                <span className="hint">Required sections: identity, base model, license, training method, evaluation, limitations.</span>
              </div>
              <button type="submit" className="ws-btn primary" disabled={artifactBusy || !token}>
                {artifactBusy ? 'Registering…' : 'Register artifact metadata'}
              </button>
            </form>
          </section>

          <section className="ws-card">
            <div className="ws-card-head"><h2>Registered artifacts</h2><span className="ws-badge">{artifacts.length}</span></div>
            <div className="ws-note" style={{ marginBottom: '0.8rem' }}>
              Statuses stay separate: <strong>REGISTERED</strong> (metadata only), <strong>VALIDATED</strong> (validation state), <strong>EVALUATED</strong> (evaluation results), <strong>PROMOTED</strong> (metadata release only), and <strong>RUNTIME VERIFIED</strong> (not implemented and never claimed). Promotion never makes a candidate executable, never downloads weights and never replaces curated models automatically.
            </div>
            {artifacts.length === 0 ? (
              <div className="ws-empty">
                <h3>No artifacts registered</h3>
                <p>
                  Register an adapter, merged model, quantized export or ONNX export with its checksum,
                  license, lineage and model card. Promotion requires every gate and explicit human
                  approval.
                </p>
              </div>
            ) : (
              <div className="ws-grid" style={{ gap: '0.8rem' }}>
                {artifacts.map((artifact) => (
                  <article key={artifact.id} className="ws-card">
                    <div className="ws-card-head">
                      <div>
                        <h3 className="ws-mono">{artifact.identity}</h3>
                        <p className="ws-faint">v{artifact.version} · {artifact.kind} · {artifact.inference_format}</p>
                      </div>
                      <span className={`ws-badge ${artifact.release_state === 'promoted' ? 'ok' : artifact.release_state === 'rolled_back' ? 'warn' : 'hot'}`}>
                        {artifact.release_state}
                      </span>
                    </div>
                    <dl className="ws-kv">
                      <dt>Base model</dt><dd>{artifact.base_model} @ <span className="ws-mono">{artifact.base_revision}</span></dd>
                      <dt>Checksum</dt><dd className="ws-mono">{artifact.checksum_sha256}</dd>
                      <dt>Artifact URI</dt><dd className="ws-mono">{artifact.artifact_uri}</dd>
                      <dt>License</dt><dd>{artifact.license} · {artifact.license_verified ? 'verified' : 'not verified'}</dd>
                      <dt>Validation</dt><dd>{artifact.validation_state}</dd>
                      <dt>Runtime / browser</dt><dd>{artifact.runtime_compatible ? 'declared runtime compatible' : 'not runtime compatible'} · {artifact.browser_compatible ? 'declared browser compatible' : 'not browser compatible'} · {artifact.runtime_verified ? 'runtime verified' : 'not runtime-verified (metadata only)'}</dd>
                      <dt>Lineage</dt><dd className="ws-mono">{JSON.stringify(artifact.lineage)}</dd>
                    </dl>
                    {artifact.promotion_gate_missing?.length ? (
                      <div className="ws-note" style={{ marginTop: '0.6rem' }}>
                        <strong>Open promotion gates:</strong> {artifact.promotion_gate_missing.join(', ')}
                      </div>
                    ) : (
                      <div className="ws-ok" style={{ marginTop: '0.6rem' }}>All promotion gates are met. Explicit human approval is still required.</div>
                    )}
                    {artifact.release_history.length > 0 ? (
                      <div className="ws-list" style={{ marginTop: '0.6rem' }}>
                        {artifact.release_history.map((event, index) => (
                          <div key={index} className="ws-list-row">
                            <div className="grow">
                              <strong>{titleCase(event.action)} · {event.by || 'unknown'}</strong>
                              <p className="meta">{event.at || ''} {event.note ? `· ${event.note}` : ''} {event.reason ? `· ${event.reason}` : ''}</p>
                            </div>
                          </div>
                        ))}
                      </div>
                    ) : null}
                    <details style={{ marginTop: '0.6rem' }}>
                      <summary className="ws-label" style={{ cursor: 'pointer' }}>Model card</summary>
                      <pre className="ws-output ws-mono" style={{ marginTop: '0.4rem' }}>{artifact.model_card || 'No model card stored.'}</pre>
                    </details>
                    <div className="ws-row" style={{ marginTop: '0.8rem' }}>
                      <button
                        type="button"
                        className="ws-btn sm primary"
                        onClick={() => { setPromoteTarget(artifact); setPromoteBy(''); setPromoteConfirm(false); setPromoteNote(''); }}
                        disabled={!artifact.promotion_ready || artifact.release_state === 'promoted'}
                      >
                        <Rocket size={12} /> Promote…
                      </button>
                      {artifact.release_state === 'promoted' ? (
                        <button
                          type="button"
                          className="ws-btn sm danger"
                          onClick={() => { setRollbackTarget(artifact); setRollbackBy(''); setRollbackReason(''); }}
                        >
                          <Undo2 size={12} /> Roll back…
                        </button>
                      ) : null}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </section>
        </div>
      ) : null}

      {tab === 'releases' ? (
        <div className="ws-grid" style={{ gap: '1rem' }}>
          <div className="ws-note">
            Releases list promoted and rolled-back candidates only. Production curated identities
            (dk_alpha, dk_beta, dk_gamma, dk_delta) are never replaced automatically. A candidate is
            promoted only after all eight gates pass and a human explicitly approves it; rollback is
            always available for a promoted artifact. Promotion is a metadata release: it is not an
            executable deployment and does not claim RUNTIME VERIFIED status.
          </div>
          {artifacts.filter((artifact) => artifact.release_state !== 'registered').length === 0 ? (
            <div className="ws-card">
              <div className="ws-empty" style={{ border: 0 }}>
                <ShieldAlert size={22} style={{ margin: '0 auto 0.6rem', color: 'var(--copper)' }} />
                <h3>No candidate releases yet</h3>
                <p>Promote an eligible artifact from the Model Registry to see its release record here.</p>
              </div>
            </div>
          ) : (
            <div className="ws-grid two">
              {artifacts
                .filter((artifact) => artifact.release_state !== 'registered')
                .map((artifact) => (
                  <article key={artifact.id} className="ws-card">
                    <div className="ws-card-head">
                      <h2 className="ws-mono">{artifact.identity}</h2>
                      <span className={`ws-badge ${artifact.release_state === 'promoted' ? 'ok' : 'warn'}`}>{artifact.release_state}</span>
                    </div>
                    <dl className="ws-kv">
                      <dt>Version</dt><dd>{artifact.version}</dd>
                      <dt>Promoted by</dt><dd>{artifact.promoted_by || '—'}</dd>
                      <dt>Inference format</dt><dd>{artifact.inference_format}</dd>
                      <dt>Browser compatible</dt><dd>{artifact.browser_compatible ? 'Yes' : 'No (not downloaded or executed in browser)'}</dd>
                    </dl>
                    <div className="ws-list" style={{ marginTop: '0.6rem' }}>
                      {artifact.release_history.map((event, index) => (
                        <div key={index} className="ws-list-row">
                          <div className="grow">
                            <strong>{titleCase(event.action)} · {event.by || 'unknown'}</strong>
                            <p className="meta">{event.at || ''} {event.note || event.reason || ''}</p>
                          </div>
                        </div>
                      ))}
                    </div>
                    {artifact.release_state === 'promoted' ? (
                      <button
                        type="button"
                        className="ws-btn sm danger"
                        style={{ marginTop: '0.7rem' }}
                        onClick={() => { setRollbackTarget(artifact); setRollbackBy(''); setRollbackReason(''); }}
                      >
                        <Undo2 size={12} /> Roll back…
                      </button>
                    ) : null}
                  </article>
                ))}
            </div>
          )}
        </div>
      ) : null}

      {promoteTarget ? (
        <div className="ws-modal-backdrop" role="presentation" onClick={() => !actionBusy && setPromoteTarget(null)}>
          <div className="ws-modal" role="dialog" aria-modal="true" aria-labelledby="promote-title" onClick={(event) => event.stopPropagation()}>
            <div className="ws-modal-head">
              <div>
                <h2 id="promote-title">Promote {promoteTarget.identity} v{promoteTarget.version}</h2>
                <p>Promotion records a metadata release only. It does not deploy, load or runtime-verify the artifact, never replaces curated models automatically, and can be rolled back.</p>
              </div>
            </div>
            <div className="ws-form-stack">
              <div className="ws-field">
                <label htmlFor="promote-by">Approved by (human reviewer name)</label>
                <input id="promote-by" className="ws-input" value={promoteBy} onChange={(event) => setPromoteBy(event.target.value)} maxLength={200} />
              </div>
              <div className="ws-field">
                <label htmlFor="promote-note">Note</label>
                <input id="promote-note" className="ws-input" value={promoteNote} onChange={(event) => setPromoteNote(event.target.value)} maxLength={1000} />
              </div>
              <label className="auth-check" style={{ color: 'var(--muted)' }}>
                <input type="checkbox" checked={promoteConfirm} onChange={(event) => setPromoteConfirm(event.target.checked)} />
                I have reviewed the lineage, license, evaluation results and model card, and I explicitly approve this promotion.
              </label>
              <div className="ws-row between">
                <span />
                <div className="ws-row">
                  <button type="button" className="ws-btn" onClick={() => setPromoteTarget(null)} disabled={actionBusy}>Cancel</button>
                  <button type="button" className="ws-btn primary" onClick={() => void promote()} disabled={actionBusy || !promoteConfirm || !promoteBy.trim()}>
                    {actionBusy ? 'Promoting…' : 'Promote artifact'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {rollbackTarget ? (
        <div className="ws-modal-backdrop" role="presentation" onClick={() => !actionBusy && setRollbackTarget(null)}>
          <div className="ws-modal" role="dialog" aria-modal="true" aria-labelledby="rollback-title" onClick={(event) => event.stopPropagation()}>
            <div className="ws-modal-head">
              <div>
                <h2 id="rollback-title">Roll back {rollbackTarget.identity} v{rollbackTarget.version}</h2>
                <p>Rollback marks this promoted artifact as rolled back and records the reviewer and reason.</p>
              </div>
            </div>
            <div className="ws-form-stack">
              <div className="ws-field">
                <label htmlFor="rollback-by">Rolled back by</label>
                <input id="rollback-by" className="ws-input" value={rollbackBy} onChange={(event) => setRollbackBy(event.target.value)} maxLength={200} />
              </div>
              <div className="ws-field">
                <label htmlFor="rollback-reason">Reason</label>
                <textarea id="rollback-reason" className="ws-textarea" value={rollbackReason} onChange={(event) => setRollbackReason(event.target.value)} maxLength={1000} />
              </div>
              <div className="ws-row between">
                <span />
                <div className="ws-row">
                  <button type="button" className="ws-btn" onClick={() => setRollbackTarget(null)} disabled={actionBusy}>Cancel</button>
                  <button type="button" className="ws-btn danger" onClick={() => void rollback()} disabled={actionBusy || !rollbackBy.trim() || !rollbackReason.trim()}>
                    {actionBusy ? 'Rolling back…' : 'Roll back artifact'}
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
