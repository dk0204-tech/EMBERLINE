import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ModelCard } from '@/components/hub/ModelCard';
import { ModelDetailPanel } from '@/components/hub/ModelDetailPanel';
import {
  buildDiscoverParams,
  compatibilityTone,
  formatCount,
  formatDate,
  formatParameters,
  loadSavedModels,
  modelPagePath,
  saveSavedModels,
  toggleSavedModel,
  SAVED_HUB_KEY,
  type HubDetailResponse,
  type HubModel,
  type ModelStatus,
  type SavedHubModel,
} from '@/lib/hub';

class MemoryStorage implements Storage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  clear() {
    this.data.clear();
  }
  getItem(key: string) {
    return this.data.get(key) ?? null;
  }
  key(index: number) {
    return [...this.data.keys()][index] ?? null;
  }
  removeItem(key: string) {
    this.data.delete(key);
  }
  setItem(key: string, value: string) {
    this.data.set(key, value);
  }
}

function model(overrides: Partial<HubModel> = {}): HubModel {
  return {
    id: 'meta-llama/Llama-3.1-8B-Instruct',
    author: 'meta-llama',
    task: 'text-generation',
    library: 'transformers',
    licence: 'llama3.1',
    gated: false,
    downloads: 1250000,
    likes: 4300,
    trending_score: 120,
    created_at: '2024-07-23T00:00:00.000Z',
    last_modified: '2025-01-10T00:00:00.000Z',
    parameters: 8030261248,
    revision: '0e9e39f249a16976918f6564b8830bc894c89659',
    tags: ['text-generation', 'license:llama3.1'],
    repository_url: 'https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct',
    providers: [],
    provider_count: 0,
    hosted_available: false,
    hosted_ready: false,
    local_candidate: false,
    licence_supported: true,
    compatibility: 'DISCOVERABLE',
    description: 'A small model card summary.',
    config: { architectures: ['LlamaForCausalLM'] },
    files: ['config.json', 'model.safetensors'],
    file_count: 2,
    ...overrides,
  };
}

const detail: HubDetailResponse = {
  model: model({
    compatibility: 'HOSTED READY',
    hosted_available: true,
    hosted_ready: true,
    provider_count: 1,
    providers: [
      {
        name: 'together',
        status: 'live',
        provider_model_id: 'meta-llama/Llama-3.1-8B-Instruct',
        task: 'text-generation',
        context_length: 131072,
        max_completion_tokens: 4096,
        pricing: { input: 0.2, output: 0.6 },
        supported_parameters: ['temperature', 'top_p', 'max_tokens'],
        supports_tools: true,
        is_free: false,
      },
    ],
  }),
  repository_url: 'https://huggingface.co/meta-llama/Llama-3.1-8B-Instruct',
  executable: false,
  activation: {
    executable: false,
    mode: 'allowlist_required',
    model_id: null,
    message: 'Available from a hosted provider. An operator must add it to HF_HOSTED_ALLOWED_MODELS.',
  },
  cached: false,
};

describe('hub helpers', () => {
  it('formats counts without inventing values', () => {
    expect(formatCount(null)).toBe('Unknown');
    expect(formatCount(999)).toBe('999');
    expect(formatCount(1500)).toBe('1.5k');
    expect(formatCount(1250000)).toBe('1.3M');
    expect(formatCount(4300000000)).toBe('4.3B');
    expect(formatParameters(null)).toBeNull();
    expect(formatParameters(8030261248)).toBe('8B');
  });

  it('formats valid dates only', () => {
    expect(formatDate('2025-01-10T00:00:00.000Z')).toBe('2025-01-10');
    expect(formatDate(null)).toBeNull();
    expect(formatDate('not-a-date')).toBeNull();
  });

  it('builds only active discovery parameters', () => {
    expect(buildDiscoverParams({})).toEqual({ limit: '20' });
    expect(
      buildDiscoverParams({
        q: '  llama ',
        task: 'text-generation',
        provider: 'all',
        library: 'transformers',
        licence: 'apache-2.0',
        sort: 'likes',
        limit: 99,
        cursor: 'abc',
        minParameters: 1_000_000_000,
        maxParameters: 4_000_000_000,
      }),
    ).toEqual({
      q: 'llama',
      task: 'text-generation',
      provider: 'all',
      library: 'transformers',
      license: 'apache-2.0',
      sort: 'likes',
      limit: '50',
      cursor: 'abc',
      min_parameters: '1000000000',
      max_parameters: '4000000000',
    });
  });

  it('encodes repository ids in detail paths', () => {
    expect(modelPagePath('meta-llama/Llama-3.1-8B')).toBe(
      '/api/v1/models/discover/meta-llama/Llama-3.1-8B',
    );
    expect(modelPagePath('a/b c')).toBe('/api/v1/models/discover/a/b%20c');
  });

  it('maps every compatibility label to a tone', () => {
    for (const label of [
      'HOSTED READY',
      'LOCAL CANDIDATE',
      'DISCOVERABLE',
      'UNSUPPORTED',
      'GATED',
      'UNKNOWN',
    ]) {
      expect(compatibilityTone(label)).not.toBe('');
    }
  });
});

describe('saved model store', () => {
  it('round-trips and toggles saved models in device storage', () => {
    const storage = new MemoryStorage();
    expect(loadSavedModels(storage)).toEqual([]);

    const item = model();
    const saved = toggleSavedModel([], item);
    expect(saved).toHaveLength(1);
    expect(saved[0].id).toBe(item.id);
    saveSavedModels(saved, storage);
    expect(JSON.parse(storage.getItem(SAVED_HUB_KEY) || '[]')).toHaveLength(1);

    const removed = toggleSavedModel(loadSavedModels(storage), item);
    expect(removed).toEqual([]);
  });

  it('survives malformed storage and keeps a bounded list', () => {
    const storage = new MemoryStorage();
    storage.setItem(SAVED_HUB_KEY, '{not json');
    expect(loadSavedModels(storage)).toEqual([]);

    const many = Array.from({ length: 70 }, (_, index) =>
      model({ id: `author/model-${index}`, author: 'author' }),
    ).reduce<SavedHubModel[]>((items, item) => toggleSavedModel(items, item), []);
    expect(many).toHaveLength(60);
  });
});

describe('ModelCard', () => {
  it('shows real metadata, classification and an honest hosted state', () => {
    render(
      <ModelCard model={model()} saved={false} onSave={() => undefined} onOpen={() => undefined} />,
    );
    expect(screen.getByText('Llama-3.1-8B-Instruct')).toBeInTheDocument();
    expect(screen.getByText('meta-llama/Llama-3.1-8B-Instruct')).toBeInTheDocument();
    expect(screen.getByText('DISCOVERABLE')).toBeInTheDocument();
    expect(screen.getByText('1.3M')).toBeInTheDocument();
    expect(screen.getByText('No hosted provider')).toBeInTheDocument();
    expect(screen.getByText('llama3.1')).toBeInTheDocument();
  });

  it('shows an execution state on a card without claiming inference', () => {
    render(
      <ModelCard
        model={model({
          execution: {
            state: 'MODEL_VERIFIED',
            label: 'Model verified',
            executable: true,
            inference_verified: false,
          },
        })}
        saved={false}
        onSave={() => undefined}
        onOpen={() => undefined}
      />,
    );
    expect(screen.getByText('Model verified')).toBeInTheDocument();
    expect(screen.getByText('Selectable in chat')).toBeInTheDocument();
    expect(screen.queryByText('Inference verified')).not.toBeInTheDocument();
  });

  it('does not invent unknown values and exposes save and details actions', () => {
    const onSave = vi.fn();
    const onOpen = vi.fn();
    render(
      <ModelCard
        model={model({ licence: null, downloads: null, likes: null, task: null, parameters: null })}
        saved
        onSave={onSave}
        onOpen={onOpen}
      />,
    );
    expect(screen.getAllByText('Unknown').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Task unknown')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /remove .* from saved models/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Details' }));
    expect(onSave).toHaveBeenCalledOnce();
    expect(onOpen).toHaveBeenCalledOnce();
  });
});

const readinessStatus: ModelStatus = {
  state: 'CONFIGURATION_REQUIRED',
  label: 'Configuration required',
  reasons: ['The model is not enabled in HF_HOSTED_ALLOWED_MODELS on this server.'],
  readiness: {
    discovery_confirmed: true,
    provider_mapping_confirmed: true,
    provider_connectivity_confirmed: null,
    model_id_confirmed: false,
    hosted_execution_configured: false,
    inference_tested: false,
  },
  timestamps: {
    provider_mapping_checked_at: '2026-12-14T10:00:00Z',
    provider_connectivity_checked_at: null,
    model_verified_at: null,
    inference_verified_at: null,
  },
  last_inference_attempt: null,
};

describe('ModelDetailPanel', () => {
  it('shows a loading state while metadata is fetched', () => {
    render(
      <ModelDetailPanel
        detail={null}
        loading
        error={null}
        saved={false}
        onSave={() => undefined}
        onRetry={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(screen.getByText(/reading metadata from the hugging face hub/i)).toBeInTheDocument();
  });

  it('shows a retryable error state', () => {
    const onRetry = vi.fn();
    render(
      <ModelDetailPanel
        detail={null}
        loading={false}
        error="Hugging Face did not respond in time."
        saved={false}
        onSave={() => undefined}
        onRetry={onRetry}
        onClose={() => undefined}
      />,
    );
    expect(screen.getByRole('alert')).toHaveTextContent('Hugging Face did not respond in time.');
    fireEvent.click(screen.getByRole('button', { name: /try again/i }));
    expect(onRetry).toHaveBeenCalledOnce();
  });

  it('shows readiness checks and a copyable configuration snippet', () => {
    const configured: HubDetailResponse = {
      ...detail,
      executable: false,
      status: readinessStatus,
      activation: {
        ...detail.activation,
        mode: 'allowlist_required',
        configuration: {
          allowlist_entry: 'meta-llama/Llama-3.1-8B-Instruct',
          optional_pinned_entry: 'meta-llama/Llama-3.1-8B-Instruct@together',
          env: 'HF_HOSTED_ENABLED=true\nHF_HOSTED_ALLOWED_MODELS=meta-llama/Llama-3.1-8B-Instruct',
          note: 'Restart the service after the change.',
        },
      },
    };
    render(
      <ModelDetailPanel
        detail={configured}
        loading={false}
        error={null}
        saved={false}
        onSave={() => undefined}
        onRetry={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(screen.getByText('Configuration required')).toBeInTheDocument();
    expect(screen.getByText('Execution readiness')).toBeInTheDocument();
    expect(screen.getByText('Provider mapping confirmed')).toBeInTheDocument();
    expect(screen.getByText('Hosted execution configured')).toBeInTheDocument();
    expect(screen.getByText('Not checked')).toBeInTheDocument();
    expect(screen.getByText(/HF_HOSTED_ALLOWED_MODELS=meta-llama/)).toBeInTheDocument();
    expect(screen.getByText('Copy snippet')).toBeInTheDocument();
    expect(screen.getByText(/No token is included/)).toBeInTheDocument();
  });

  it('renders provider metadata, activation state and classification', () => {
    render(
      <ModelDetailPanel
        detail={detail}
        loading={false}
        error={null}
        saved
        onSave={() => undefined}
        onRetry={() => undefined}
        onClose={() => undefined}
      />,
    );
    expect(screen.getAllByText('HOSTED READY').length).toBeGreaterThan(0);
    expect(screen.getByText('together')).toBeInTheDocument();
    expect(screen.getByText(/131k context/)).toBeInTheDocument();
    expect(screen.getByText(/input \$0.2 \/ output \$0.6/)).toBeInTheDocument();
    expect(screen.getByText(/HF_HOSTED_ALLOWED_MODELS/)).toBeInTheDocument();
    expect(screen.getByText('LlamaForCausalLM')).toBeInTheDocument();
    expect(screen.getByText('model.safetensors')).toBeInTheDocument();
    expect(screen.getByText(/does not prove that inference works/i)).toBeInTheDocument();
  });
});
