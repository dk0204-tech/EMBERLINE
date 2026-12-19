import type { DocumentSummary } from './types';

export interface WorkspaceInfo {
  id: string;
  name: string;
}

export interface ProfilePreferences {
  theme: 'dark' | 'light';
  default_response_mode: 'fast' | 'balanced' | 'deep';
  default_model: string | null;
  memory_enabled: boolean;
}

export interface ProfileResponse {
  profile: {
    id: string;
    email: string | null;
    display_name: string | null;
    onboarding_completed: boolean;
    created_at: string | null;
  };
  workspace: WorkspaceInfo;
  preferences: ProfilePreferences;
}

export interface DashboardResponse {
  name: string;
  workspace: WorkspaceInfo;
  profile: { display_name: string | null; onboarding_completed: boolean };
  preferences: ProfilePreferences;
  recent_conversations: {
    id: string;
    title: string;
    model: string | null;
    project_id: string | null;
    updated_at: string | null;
  }[];
  recent_projects: ProjectSummary[];
  recent_documents: Pick<DocumentSummary, 'id' | 'filename' | 'mime' | 'page_count' | 'created_at'>[];
  favorite_prompts: { id: string; title: string; category: string; updated_at: string | null }[];
  usage: {
    chat_requests: number;
    generated_images: number;
    transcriptions: number;
    recent_models: { provider: string; model: string; uses: number; last_used: string | null }[];
  };
  counts: {
    conversations: number;
    projects: number;
    documents: number;
    prompts: number;
    memories: number;
  };
  forge: {
    counts: { datasets: number; experiments: number; evaluations: number; artifacts: number };
    latest_experiment: { run_id: string; name: string; status: string; base_model: string } | null;
    latest_artifact: { identity: string; version: string; release_state: string } | null;
    training_environment: string;
  };
}

export interface ProjectSummary {
  id: string;
  name: string;
  description: string;
  icon: string;
  preferred_model: string | null;
  archived: boolean;
  created_at: string | null;
  updated_at: string | null;
  conversation_count: number;
  document_count: number;
}

export interface ProjectCollectionSummary {
  id: string;
  name: string;
  document_count: number;
}

export interface ProjectKnowledgeOverview {
  project_id: string;
  collections: ProjectCollectionSummary[];
  total_collections: number;
  total_documents: number;
  indexed_documents: number;
  awaiting_indexing: number;
  failed_indexing: number;
  retrieval: {
    available: boolean;
    lexical_available: boolean;
    semantic_available: boolean;
    hybrid_available: boolean;
    default_method: string;
    embedding_model: string | null;
  };
}

export interface ProjectDetail extends ProjectSummary {
  instructions: string;
  documents: DocumentSummary[];
  collections?: ProjectCollectionSummary[];
  conversations: {
    id: string;
    title: string;
    model: string | null;
    project_id: string | null;
    updated_at: string | null;
    created_at: string | null;
  }[];
  memory: MemoryEntry[];
}

export interface SavedPrompt {
  id: string;
  title: string;
  description: string;
  body: string;
  category: string;
  tags: string[];
  favorite: boolean;
  variables: string[];
  current_version: number;
  created_at: string | null;
  updated_at: string | null;
}

export interface PromptVersion {
  version: number;
  title: string;
  body: string;
  created_at: string | null;
}

export interface PromptDetail extends SavedPrompt {
  versions: PromptVersion[];
}

export interface WorkflowStep {
  id?: string;
  position?: number;
  title: string;
  instruction: string;
  model: string | null;
  input_from: number | null;
}

export interface Workflow {
  id: string;
  name: string;
  description: string;
  steps: WorkflowStep[];
  created_at: string | null;
  updated_at: string | null;
}

export interface WorkflowRunStep {
  id: string;
  position: number;
  title: string;
  instruction: string;
  model: string | null;
  resolved_model: string | null;
  status: string;
  input: string;
  output: string | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface WorkflowRun {
  id: string;
  workflow_id: string;
  status: string;
  input: string;
  output: string | null;
  error: string | null;
  cancel_requested: boolean;
  attempt?: number;
  retryable?: boolean;
  steps: WorkflowRunStep[];
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}

export interface MemoryEntry {
  id: string;
  scope: 'global' | 'project';
  project_id: string | null;
  content: string;
  source: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface SearchResultItem {
  type: 'conversation' | 'project' | 'prompt' | 'document';
  id: string;
  title: string;
  snippet: string;
  updated_at: string | null;
  project_id?: string | null;
}

export interface SearchResponse {
  query: string;
  results: SearchResultItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentCollection {
  id: string;
  name: string;
  document_ids: string[];
}

export interface BaseModelInfo {
  id: string;
  label: string;
  revision: string;
  license: string;
  license_url: string;
  parameters: string;
  context_length: number;
  architecture: string;
  tokenizer: string;
  chat_template: boolean;
  unsloth_supported: boolean;
  recommended: boolean;
  role: string;
  notes: string;
}

export interface ForgeDataset {
  id: string;
  name: string;
  description: string;
  source: string;
  license: string;
  license_url: string | null;
  task_category: string;
  language: string;
  version: number;
  status: string;
  content_hash: string;
  row_count: number;
  quality_report: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
  entries?: { messages?: { role: string; content: string }[] }[];
  preview_truncated?: boolean;
}

export interface ForgeExperiment {
  id: string;
  run_id: string;
  name: string;
  base_model: string;
  base_revision: string;
  dataset_id: string | null;
  dataset_version: number | null;
  dataset_hash: string | null;
  config: Record<string, unknown>;
  library_versions: Record<string, unknown>;
  hardware: Record<string, unknown>;
  status: string;
  loss_history: unknown[] | null;
  validation_metrics: Record<string, unknown> | null;
  checkpoint_paths: string[] | null;
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
}

export interface ForgeEvaluation {
  id: string;
  experiment_id: string | null;
  name: string;
  base_model: string;
  candidate_model: string;
  dataset_version: string | null;
  status: string;
  results: Record<string, unknown>;
  category_results: Record<string, unknown>;
  regression_flags: string[];
  promotion_eligible: boolean;
  created_at: string | null;
  completed_at: string | null;
}

export interface ForgeArtifact {
  id: string;
  experiment_id: string | null;
  evaluation_id: string | null;
  identity: string;
  kind: string;
  version: string;
  base_model: string;
  base_revision: string;
  artifact_uri: string;
  checksum_sha256: string;
  license: string;
  license_verified: boolean;
  lineage: Record<string, unknown>;
  model_card: string;
  validation_state: string;
  release_state: string;
  runtime_compatible: boolean;
  browser_compatible: boolean;
  runtime_verified?: boolean;
  runtime_verification_note?: string;
  inference_format: string;
  promoted_by: string | null;
  release_history: { action: string; by?: string; at?: string; note?: string; reason?: string }[];
  created_at: string | null;
  updated_at: string | null;
  promotion_gate_missing?: string[];
  promotion_ready?: boolean;
}

export interface ForgeOverview {
  counts: {
    datasets: number;
    experiments: number;
    evaluations: number;
    artifacts: number;
    base_models: number;
    promotion_ready: number;
  };
  latest_experiment: ForgeExperiment | null;
  latest_evaluation: ForgeEvaluation | null;
  promotion_ready_identities: string[];
  training_environment: {
    production_api_runs_training: boolean;
    external_gpu_required: boolean;
    message: string;
  };
  browser_compatibility_note: string;
  curated_identities_unchanged: string[];
}
