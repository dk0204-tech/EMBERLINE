import { API_BASE_URL, ApiError, apiRequest } from './api';
import type { ApiErrorBody, DocumentIngestResult, DocumentSearchResult } from './types';
import type {
  BaseModelInfo,
  DashboardResponse,
  DocumentCollection,
  ForgeArtifact,
  ForgeDataset,
  ForgeEvaluation,
  ForgeExperiment,
  ForgeOverview,
  MemoryEntry,
  ProfileResponse,
  ProjectDetail,
  ProjectSummary,
  PromptDetail,
  PromptVersion,
  SavedPrompt,
  SearchResponse,
  Workflow,
  WorkflowRun,
  WorkflowStep,
} from './phase11';

function jsonHeaders() {
  return { 'Content-Type': 'application/json' };
}

export const phase11Api = {
  profile: (token: string) => apiRequest<ProfileResponse>('/api/v1/profile', { token }),
  updateProfile: (
    token: string,
    payload: {
      display_name?: string | null;
      onboarding_completed?: boolean;
      workspace_name?: string | null;
      preferences?: {
        theme?: 'dark' | 'light';
        default_response_mode?: 'fast' | 'balanced' | 'deep';
        default_model?: string | null;
        memory_enabled?: boolean;
      };
    },
  ) =>
    apiRequest<ProfileResponse>('/api/v1/profile', {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  dashboard: (token: string) => apiRequest<DashboardResponse>('/api/v1/dashboard', { token }),
  renameWorkspace: (token: string, name: string) =>
    apiRequest<{ id: string; name: string }>('/api/v1/workspace', {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify({ name }),
      token,
    }),

  // ------------------------------------------------------------ projects
  projects: (token: string, includeArchived = false) =>
    apiRequest<{ projects: ProjectSummary[] }>(
      `/api/v1/projects${includeArchived ? '?include_archived=true' : ''}`,
      { token },
    ),
  project: (id: string, token: string) =>
    apiRequest<ProjectDetail>(`/api/v1/projects/${encodeURIComponent(id)}`, { token }),
  createProject: (
    token: string,
    payload: {
      name: string;
      description?: string;
      icon?: string;
      instructions?: string;
      preferred_model?: string | null;
    },
  ) =>
    apiRequest<ProjectSummary>('/api/v1/projects', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  updateProject: (
    id: string,
    token: string,
    payload: {
      name?: string;
      description?: string;
      icon?: string;
      instructions?: string;
      preferred_model?: string | null;
      archived?: boolean;
    },
  ) =>
    apiRequest<ProjectSummary>(`/api/v1/projects/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  deleteProject: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/projects/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  attachProjectCollections: (id: string, token: string, collectionIds: string[]) =>
    apiRequest<ProjectDetail>(`/api/v1/projects/${encodeURIComponent(id)}/collections`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ collection_ids: collectionIds }),
      token,
    }),
  detachProjectCollection: (id: string, collectionId: string, token: string) =>
    apiRequest<ProjectDetail>(
      `/api/v1/projects/${encodeURIComponent(id)}/collections/${encodeURIComponent(collectionId)}`,
      { method: 'DELETE', token },
    ),
  projectKnowledge: (id: string, token: string) =>
    apiRequest<import('./phase11').ProjectKnowledgeOverview>(
      `/api/v1/projects/${encodeURIComponent(id)}/knowledge`,
      { token },
    ),
  attachProjectDocuments: (id: string, token: string, documentIds: string[]) =>
    apiRequest<ProjectDetail>(`/api/v1/projects/${encodeURIComponent(id)}/documents`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ document_ids: documentIds }),
      token,
    }),
  detachProjectDocument: (id: string, documentId: string, token: string) =>
    apiRequest<ProjectDetail>(
      `/api/v1/projects/${encodeURIComponent(id)}/documents/${encodeURIComponent(documentId)}`,
      { method: 'DELETE', token },
    ),

  // ------------------------------------------------------------ prompts
  prompts: (
    token: string,
    params: { q?: string; category?: string; favorite?: boolean; limit?: number; offset?: number } = {},
  ) => {
    const query = new URLSearchParams();
    if (params.q?.trim()) query.set('q', params.q.trim());
    if (params.category?.trim()) query.set('category', params.category.trim());
    if (params.favorite !== undefined) query.set('favorite', String(params.favorite));
    if (params.limit !== undefined) query.set('limit', String(params.limit));
    if (params.offset !== undefined) query.set('offset', String(params.offset));
    const qs = query.toString();
    return apiRequest<{ prompts: SavedPrompt[]; total: number }>(
      `/api/v1/prompts${qs ? `?${qs}` : ''}`,
      { token },
    );
  },
  prompt: (id: string, token: string) =>
    apiRequest<PromptDetail>(`/api/v1/prompts/${encodeURIComponent(id)}`, { token }),
  createPrompt: (
    token: string,
    payload: {
      title: string;
      description?: string;
      body: string;
      category?: string;
      tags?: string[];
      favorite?: boolean;
    },
  ) =>
    apiRequest<SavedPrompt>('/api/v1/prompts', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  updatePrompt: (
    id: string,
    token: string,
    payload: Partial<{
      title: string;
      description: string;
      body: string;
      category: string;
      tags: string[];
      favorite: boolean;
    }>,
  ) =>
    apiRequest<SavedPrompt>(`/api/v1/prompts/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  deletePrompt: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/prompts/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  duplicatePrompt: (id: string, token: string, title?: string) =>
    apiRequest<SavedPrompt>(`/api/v1/prompts/${encodeURIComponent(id)}/duplicate`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ title: title ?? null }),
      token,
    }),
  renderPrompt: (id: string, values: Record<string, string>, token: string) =>
    apiRequest<{
      rendered?: string;
      used_variables?: string[];
      missing_variables?: string[];
      unknown_variables?: string[];
    }>(
      `/api/v1/prompts/${encodeURIComponent(id)}/render`,
      {
        method: 'POST',
        headers: jsonHeaders(),
        body: JSON.stringify({ values }),
        token,
      },
    ),
  promptVersions: (id: string, token: string) =>
    apiRequest<{ versions: PromptVersion[] }>(
      `/api/v1/prompts/${encodeURIComponent(id)}/versions`,
      { token },
    ),
  restorePromptVersion: (id: string, version: number, token: string) =>
    apiRequest<SavedPrompt>(
      `/api/v1/prompts/${encodeURIComponent(id)}/restore/${version}`,
      { method: 'POST', token },
    ),

  // ------------------------------------------------------------ workflows
  workflows: (token: string) => apiRequest<{ workflows: Workflow[] }>('/api/v1/workflows', { token }),
  workflow: (id: string, token: string) =>
    apiRequest<Workflow>(`/api/v1/workflows/${encodeURIComponent(id)}`, { token }),
  createWorkflow: (
    token: string,
    payload: { name: string; description?: string; steps: WorkflowStep[] },
  ) =>
    apiRequest<Workflow>('/api/v1/workflows', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  updateWorkflow: (
    id: string,
    token: string,
    payload: { name?: string; description?: string; steps?: WorkflowStep[] },
  ) =>
    apiRequest<Workflow>(`/api/v1/workflows/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  deleteWorkflow: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/workflows/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  startWorkflowRun: (id: string, token: string, input: string) =>
    apiRequest<WorkflowRun>(`/api/v1/workflows/${encodeURIComponent(id)}/runs`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ input }),
      token,
    }),
  workflowRuns: (id: string, token: string) =>
    apiRequest<{ runs: WorkflowRun[] }>(`/api/v1/workflows/${encodeURIComponent(id)}/runs`, {
      token,
    }),
  workflowRun: (runId: string, token: string) =>
    apiRequest<WorkflowRun>(`/api/v1/workflow-runs/${encodeURIComponent(runId)}`, { token }),
  cancelWorkflowRun: (runId: string, token: string) =>
    apiRequest<WorkflowRun>(`/api/v1/workflow-runs/${encodeURIComponent(runId)}/cancel`, {
      method: 'POST',
      token,
    }),
  retryWorkflowRun: (runId: string, token: string) =>
    apiRequest<WorkflowRun>(`/api/v1/workflow-runs/${encodeURIComponent(runId)}/retry`, {
      method: 'POST',
      token,
    }),
  deleteWorkflowRun: (runId: string, token: string) =>
    apiRequest<void>(`/api/v1/workflow-runs/${encodeURIComponent(runId)}`, {
      method: 'DELETE',
      token,
    }),

  // ------------------------------------------------------------ memory
  memory: (token: string, params: { scope?: 'global' | 'project'; projectId?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.scope) query.set('scope', params.scope);
    if (params.projectId) query.set('project_id', params.projectId);
    const qs = query.toString();
    return apiRequest<{ memory_enabled: boolean; entries: MemoryEntry[] }>(
      `/api/v1/memory${qs ? `?${qs}` : ''}`,
      { token },
    );
  },
  createMemory: (
    token: string,
    payload: { content: string; scope: 'global' | 'project'; project_id?: string | null; source?: string },
  ) =>
    apiRequest<MemoryEntry>('/api/v1/memory', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  updateMemory: (id: string, token: string, content: string) =>
    apiRequest<MemoryEntry>(`/api/v1/memory/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify({ content }),
      token,
    }),
  deleteMemory: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/memory/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  clearMemory: (token: string, scope: 'all' | 'global' | 'project' = 'all', projectId?: string) => {
    const query = new URLSearchParams({ scope });
    if (projectId) query.set('project_id', projectId);
    return apiRequest<{ deleted: number }>(`/api/v1/memory?${query.toString()}`, {
      method: 'DELETE',
      token,
    });
  },

  // ------------------------------------------------------------ search
  search: (q: string, token: string, limit = 20, offset = 0) =>
    apiRequest<SearchResponse>(
      `/api/v1/search?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
      { token },
    ),

  // ------------------------------------------------------------ forge
  forgeBaseModels: () =>
    apiRequest<{
      models: BaseModelInfo[];
      curated_identities: string[];
      candidate_identity_example: string;
      browser_compatibility_note: string;
      verified_at: string;
    }>('/api/v1/forge/base-models'),
  forgeOverview: (token: string) =>
    apiRequest<ForgeOverview>('/api/v1/forge/overview', { token }),
  datasets: (token: string) =>
    apiRequest<{ datasets: ForgeDataset[] }>('/api/v1/forge/datasets', { token }),
  dataset: (id: string, token: string) =>
    apiRequest<ForgeDataset>(`/api/v1/forge/datasets/${encodeURIComponent(id)}`, { token }),
  validateDataset: (
    token: string,
    payload: { entries: Record<string, unknown>[]; license?: string | null; source?: string | null },
  ) =>
    apiRequest<Record<string, unknown>>('/api/v1/forge/datasets/validate', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  createDataset: (
    token: string,
    payload: {
      name: string;
      description?: string;
      source: string;
      license: string;
      license_url?: string | null;
      license_confirmed: boolean;
      task_category?: string;
      language?: string;
      entries: Record<string, unknown>[];
      redact_pii?: boolean;
    },
  ) =>
    apiRequest<ForgeDataset>('/api/v1/forge/datasets', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  addDatasetVersion: (
    id: string,
    token: string,
    payload: {
      entries: Record<string, unknown>[];
      source?: string;
      license?: string;
      license_url?: string | null;
      license_confirmed?: boolean;
      redact_pii?: boolean;
    },
  ) =>
    apiRequest<ForgeDataset>(`/api/v1/forge/datasets/${encodeURIComponent(id)}/versions`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  deleteDataset: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/forge/datasets/${encodeURIComponent(id)}`, {
      method: 'DELETE',
      token,
    }),
  exportDataset: async (id: string, token: string): Promise<Blob> => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/api/v1/forge/datasets/${encodeURIComponent(id)}/export`, {
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch {
      throw new ApiError('The API server is not reachable.', 'network_error');
    }
    if (!response.ok) {
      throw new ApiError('The dataset export failed.', 'export_failed', response.status);
    }
    return response.blob();
  },
  experiments: (token: string) =>
    apiRequest<{ experiments: ForgeExperiment[] }>('/api/v1/forge/experiments', { token }),
  registerExperiment: (token: string, payload: Record<string, unknown>) =>
    apiRequest<ForgeExperiment>('/api/v1/forge/experiments', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  evaluations: (token: string) =>
    apiRequest<{ evaluations: ForgeEvaluation[] }>('/api/v1/forge/evaluations', { token }),
  registerEvaluation: (token: string, payload: Record<string, unknown>) =>
    apiRequest<ForgeEvaluation>('/api/v1/forge/evaluations', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  artifacts: (token: string) =>
    apiRequest<{ artifacts: ForgeArtifact[] }>('/api/v1/forge/artifacts', { token }),
  registerArtifact: (token: string, payload: Record<string, unknown>) =>
    apiRequest<ForgeArtifact>('/api/v1/forge/artifacts', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  promoteArtifact: (id: string, token: string, payload: { approved_by: string; confirm: boolean; note?: string }) =>
    apiRequest<ForgeArtifact>(`/api/v1/forge/artifacts/${encodeURIComponent(id)}/promote`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),
  rollbackArtifact: (id: string, token: string, payload: { approved_by: string; reason: string }) =>
    apiRequest<ForgeArtifact>(`/api/v1/forge/artifacts/${encodeURIComponent(id)}/rollback`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(payload),
      token,
    }),

  // ------------------------------------------------------------ documents (library)
  documents: (token: string) =>
    apiRequest<{ documents: import('./types').DocumentSummary[] }>('/api/v1/documents', { token }),
  ingestDocument: (file: File, token: string): Promise<DocumentIngestResult> => {
    const form = new FormData();
    form.append('file', file);
    return apiRequest<DocumentIngestResult>('/api/v1/documents/ingest', {
      method: 'POST',
      body: form,
      token,
    });
  },
  deleteDocument: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/documents/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  reindexDocument: (id: string, token: string) =>
    apiRequest<{ document_id: string; chunk_count: number; model_id: string; dimensions: number }>(
      `/api/v1/documents/${encodeURIComponent(id)}/reindex`,
      { method: 'POST', token },
    ),
  documentPages: (id: string, token: string) =>
    apiRequest<import('./types').DocumentPagesResult>(
      `/api/v1/documents/${encodeURIComponent(id)}/pages`,
      { token },
    ),

  // ------------------------------------------------------------ collections
  collections: (token: string) =>
    apiRequest<{ collections: DocumentCollection[] }>('/api/v1/collections', { token }),
  createCollection: (token: string, name: string) =>
    apiRequest<DocumentCollection>('/api/v1/collections', {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ name }),
      token,
    }),
  renameCollection: (id: string, token: string, name: string) =>
    apiRequest<DocumentCollection>(`/api/v1/collections/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: jsonHeaders(),
      body: JSON.stringify({ name }),
      token,
    }),
  deleteCollection: (id: string, token: string) =>
    apiRequest<void>(`/api/v1/collections/${encodeURIComponent(id)}`, { method: 'DELETE', token }),
  addCollectionDocuments: (id: string, token: string, documentIds: string[]) =>
    apiRequest<DocumentCollection>(`/api/v1/collections/${encodeURIComponent(id)}/documents`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify({ document_ids: documentIds }),
      token,
    }),
  removeCollectionDocuments: (id: string, token: string, documentIds: string[]) =>
    apiRequest<DocumentCollection>(`/api/v1/collections/${encodeURIComponent(id)}/documents`, {
      method: 'DELETE',
      headers: jsonHeaders(),
      body: JSON.stringify({ document_ids: documentIds }),
      token,
    }),
  searchCollection: (
    id: string,
    token: string,
    query: string,
    mode: 'lexical' | 'semantic' | 'hybrid' = 'lexical',
    topK?: number,
  ) =>
    apiRequest<DocumentSearchResult>(`/api/v1/collections/${encodeURIComponent(id)}/search`, {
      method: 'POST',
      headers: jsonHeaders(),
      body: JSON.stringify(topK ? { query, mode, top_k: topK } : { query, mode }),
      token,
    }),
  exportAccount: async (token: string): Promise<Blob> => {
    let response: Response;
    try {
      response = await fetch(`${API_BASE_URL}/api/v1/account/export`, {
        headers: { Authorization: `Bearer ${token}` },
      });
    } catch {
      throw new ApiError('The API server is not reachable.', 'network_error');
    }
    if (!response.ok) {
      throw new ApiError('The account export failed.', 'export_failed', response.status);
    }
    return response.blob();
  },
  deleteAccount: (token: string) =>
    apiRequest<{ status: string; attempts?: number; error?: string | null }>('/api/v1/account', {
      method: 'DELETE',
      token,
    }),
};

export type { ApiErrorBody };
