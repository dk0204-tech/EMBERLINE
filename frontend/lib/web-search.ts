import type {
  WebSearchDepth,
  WebSearchFreshness,
  WebSearchMode,
} from './types';

export const WEB_SEARCH_MODE_LABELS: Record<WebSearchMode, string> = {
  off: 'Off',
  manual: 'Manual',
  automatic: 'Automatic',
};

export const WEB_SEARCH_FRESHNESS_LABELS: Record<WebSearchFreshness, string> = {
  any: 'Any time',
  day: 'Last 24 hours',
  week: 'Last 7 days',
  month: 'Last 30 days',
  year: 'Last year',
  custom: 'Custom range',
};

export const WEB_SEARCH_DEPTH_LABELS: Record<WebSearchDepth, string> = {
  quick: 'Quick',
  standard: 'Standard',
  deep: 'Deep',
};

export const RESEARCH_STAGE_LABELS: Record<string, string> = {
  understanding_request: 'Understanding request',
  searching_web: 'Searching the web',
  selecting_sources: 'Selecting sources',
  reading_pages: 'Reading relevant pages',
  preparing_context: 'Preparing research context',
  generating_answer: 'Generating answer',
  completed: 'Completed',
};

export function researchStageLabel(stage: string | undefined | null): string {
  if (!stage) return '';
  return RESEARCH_STAGE_LABELS[stage] ?? stage;
}

export function webSearchStatusLabel(status: string | undefined | null): string {
  switch (status) {
    case 'ok':
      return 'Answered with retrieved web sources';
    case 'no_results':
      return 'No web results found';
    case 'not_configured':
      return 'Web search is not configured';
    case 'disabled':
      return 'Web search is disabled';
    case 'quota_exhausted':
      return 'Web search quota exhausted';
    case 'rate_limited':
      return 'Web search rate limited';
    case 'auth_failed':
      return 'Web search key rejected';
    case 'timeout':
      return 'Web search timed out';
    case 'unavailable':
      return 'Web search unavailable';
    case 'context_too_large':
      return 'Web context did not fit the model budget';
    case 'cancelled':
      return 'Web research cancelled';
    case 'refused':
      return 'Confidential request refused';
    case 'not_needed':
      return 'Web search not needed';
    case 'off':
      return 'Web search off';
    case 'pending':
      return 'Researching';
    default:
      return status ? `Web search: ${status}` : '';
  }
}

export function formatWebDate(value: string | null | undefined): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toISOString().slice(0, 10);
}

export function webSearchControlStatus(input: {
  available: boolean;
  configured: boolean;
  enabled: boolean;
  mode: WebSearchMode;
}): string {
  if (!input.configured) return 'Web search is not configured on the server.';
  if (!input.available) return 'Web search is disabled on the server.';
  if (input.mode === 'off') return 'Web search is off.';
  if (input.mode === 'automatic') {
    return 'Automatic web search is on (opt-in). It searches only when current information is needed.';
  }
  return input.enabled
    ? 'Web search is on for this request.'
    : 'Web search is off. Turn it on to search the web for this request.';
}
