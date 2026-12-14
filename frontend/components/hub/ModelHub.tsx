'use client';

import Link from 'next/link';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  Search,
  Sparkles,
  X,
} from 'lucide-react';
import { api } from '@/lib/api';
import { brand } from '@/lib/brand';
import { BrandMark } from '@/components/shared/BrandMark';
import {
  HUB_LIBRARIES,
  HUB_LICENCES,
  HUB_PARAMETER_RANGES,
  HUB_PROVIDERS,
  HUB_SORTS,
  HUB_TASKS,
  loadSavedModels,
  saveSavedModels,
  toggleSavedModel,
  type HubCardItem,
  type HubDetailResponse,
  type HubModel,
  type HubSearchResponse,
  type SavedHubModel,
} from '@/lib/hub';
import { ModelCard, ModelCardSkeleton } from './ModelCard';
import { ModelDetailPanel } from './ModelDetailPanel';

const PAGE_SIZE = 20;
const RAIL_SIZE = 4;

interface Filters {
  task: string;
  provider: string;
  library: string;
  licence: string;
  size: string;
  sort: string;
}

const EMPTY_FILTERS: Filters = {
  task: '',
  provider: '',
  library: '',
  licence: '',
  size: '',
  sort: 'downloads',
};

interface RailState {
  trending: HubModel[];
  popular: HubModel[];
  updated: HubModel[];
  featured: HubModel[];
}

function FilterSelect({
  label,
  value,
  onChange,
  options,
  placeholder,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: readonly { value: string; label: string }[];
  placeholder: string;
}) {
  return (
    <label className="hub-filter">
      <span>{label}</span>
      <select value={value} onChange={(event) => onChange(event.target.value)} className="input">
        <option value="">{placeholder}</option>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </label>
  );
}

function Rail({
  title,
  caption,
  items,
  loading,
  savedIds,
  onSave,
  onOpen,
}: {
  title: string;
  caption: string;
  items: HubModel[];
  loading: boolean;
  savedIds: Set<string>;
  onSave: (model: HubModel) => void;
  onOpen: (modelId: string) => void;
}) {
  return (
    <section className="hub-rail" aria-label={title}>
      <div className="hub-rail-head">
        <div>
          <h2>{title}</h2>
          <p>{caption}</p>
        </div>
      </div>
      <div className="hub-grid">
        {loading
          ? Array.from({ length: RAIL_SIZE }, (_, index) => <ModelCardSkeleton key={index} />)
          : items.map((model) => (
              <ModelCard
                key={model.id}
                model={model}
                saved={savedIds.has(model.id)}
                onSave={() => onSave(model)}
                onOpen={() => onOpen(model.id)}
              />
            ))}
      </div>
    </section>
  );
}

export function ModelHub() {
  const [saved, setSaved] = useState<SavedHubModel[]>([]);
  const [savedOnly, setSavedOnly] = useState(false);
  const [savedReady, setSavedReady] = useState(false);

  const [query, setQuery] = useState('');
  const [debounced, setDebounced] = useState('');
  const [filters, setFilters] = useState<Filters>(EMPTY_FILTERS);

  const [results, setResults] = useState<HubSearchResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [cursors, setCursors] = useState<(string | null)[]>([null]);
  const [page, setPage] = useState(1);
  const [reloadKey, setReloadKey] = useState(0);

  const [rails, setRails] = useState<RailState | null>(null);
  const [railsLoading, setRailsLoading] = useState(true);
  const [railsError, setRailsError] = useState<string | null>(null);
  const [railsKey, setRailsKey] = useState(0);

  const [detailId, setDetailId] = useState<string | null>(null);
  const [detail, setDetail] = useState<HubDetailResponse | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailRetry, setDetailRetry] = useState(0);

  const resultsRef = useRef<HTMLElement>(null);

  const savedIds = useMemo(() => new Set(saved.map((item) => item.id)), [saved]);
  const hasFilters = Boolean(
    debounced ||
      filters.task ||
      filters.provider ||
      filters.library ||
      filters.licence ||
      filters.size ||
      filters.sort !== 'downloads',
  );
  const activeFilterCount = [
    filters.task,
    filters.provider,
    filters.library,
    filters.licence,
    filters.size,
    filters.sort !== 'downloads' ? filters.sort : '',
  ].filter(Boolean).length;

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read device-local saved models after mount
    setSaved(loadSavedModels());
    setSavedReady(true);
  }, []);

  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(query.trim()), 350);
    return () => window.clearTimeout(timer);
  }, [query]);

  // A new search or filter always starts from the first page.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- reset pagination when the query changes
    setCursors([null]);
    setPage(1);
  }, [
    debounced,
    filters.task,
    filters.provider,
    filters.library,
    filters.licence,
    filters.size,
    filters.sort,
  ]);

  const cursor = cursors[page - 1] ?? null;

  useEffect(() => {
    if (savedOnly) return;
    let active = true;
    const sizeRange = HUB_PARAMETER_RANGES.find((range) => range.value === filters.size);
    // eslint-disable-next-line react-hooks/set-state-in-effect -- request lifecycle state
    setLoading(true);
    setError(null);
    api
      .discoverModels({
        q: debounced || undefined,
        task: filters.task || undefined,
        provider: filters.provider || undefined,
        library: filters.library || undefined,
        licence: filters.licence || undefined,
        minParameters: sizeRange?.min,
        maxParameters: sizeRange?.max,
        sort: filters.sort,
        limit: PAGE_SIZE,
        cursor,
      })
      .then((data) => {
        if (active) setResults(data);
      })
      .catch((caught: unknown) => {
        if (!active) return;
        setResults(null);
        setError((caught as Error).message || 'The model search failed.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    savedOnly,
    debounced,
    filters.task,
    filters.provider,
    filters.library,
    filters.licence,
    filters.size,
    filters.sort,
    cursor,
    reloadKey,
  ]);

  useEffect(() => {
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- discovery rails load once
    setRailsLoading(true);
    setRailsError(null);
    Promise.all([
      api.discoverModels({ sort: 'trending', limit: RAIL_SIZE }),
      api.discoverModels({ sort: 'downloads', limit: RAIL_SIZE }),
      api.discoverModels({ sort: 'last_modified', limit: RAIL_SIZE }),
      api.discoverModels({ provider: 'all', sort: 'likes', limit: RAIL_SIZE }),
    ])
      .then(([trending, popular, updated, featured]) => {
        if (!active) return;
        setRails({
          trending: trending.items,
          popular: popular.items,
          updated: updated.items,
          featured: featured.items,
        });
      })
      .catch((caught: unknown) => {
        if (active) setRailsError((caught as Error).message || 'Could not load featured models.');
      })
      .finally(() => {
        if (active) setRailsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [railsKey]);

  useEffect(() => {
    if (!detailId) return;
    let active = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- detail request lifecycle
    setDetail(null);
    setDetailLoading(true);
    setDetailError(null);
    api
      .discoverModel(detailId)
      .then((data) => {
        if (active) setDetail(data);
      })
      .catch((caught: unknown) => {
        if (active) setDetailError((caught as Error).message || 'Could not load this model.');
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [detailId, detailRetry]);

  const toggleSaved = useCallback((model: HubCardItem) => {
    setSaved((current) => {
      const next = toggleSavedModel(current, model);
      saveSavedModels(next);
      return next;
    });
  }, []);

  const changeFilter = (key: keyof Filters, value: string) => {
    setFilters((current) => ({ ...current, [key]: value }));
  };

  const clearFilters = () => {
    setQuery('');
    setDebounced('');
    setFilters(EMPTY_FILTERS);
    setSavedOnly(false);
    setCursors([null]);
    setPage(1);
  };

  const nextPage = () => {
    if (!results?.next_cursor) return;
    setCursors((current) => [...current.slice(0, page), results.next_cursor]);
    setPage((current) => current + 1);
    resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const previousPage = () => {
    if (page <= 1) return;
    setPage((current) => current - 1);
    resultsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const savedResults = useMemo(() => {
    const needle = debounced.toLowerCase();
    return saved.filter(
      (item) =>
        !needle ||
        item.id.toLowerCase().includes(needle) ||
        item.author.toLowerCase().includes(needle) ||
        (item.task ?? '').includes(needle),
    );
  }, [saved, debounced]);

  const detailModel = detail?.model ?? null;

  return (
    <div className="min-h-[100dvh]">
      <header className="app-topbar sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-[var(--hairline-soft)] px-4 py-3 backdrop-blur-md md:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <Link href="/" className="icon-btn" aria-label="Back to landing page">
            <ArrowLeft size={15} />
          </Link>
          <BrandMark size={24} />
          <span className="font-display text-sm uppercase tracking-[0.2em]">{brand.name}</span>
          <span className="hidden text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)] sm:inline">
            Model Hub
          </span>
        </div>
        <nav className="flex items-center gap-1 text-xs text-[var(--muted)]">
          <Link href="/models/local" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem]">
            Local models
          </Link>
          <Link href="/chat" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem] max-[460px]:!hidden">
            Workspace
          </Link>
          <Link href="/images" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem] max-[460px]:!hidden">
            Image Studio
          </Link>
          <Link href="/settings" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem]">
            Settings
          </Link>
        </nav>
      </header>

      <main className="hub-page">
        <section className="hub-hero" aria-labelledby="hub-title">
          <p className="eyebrow">Hugging Face · Model Hub</p>
          <h1 id="hub-title" className="display hub-title">
            Find the right model.
            <br />
            <em>Know what runs.</em>
          </h1>
          <p className="hub-hero-copy">
            Search public Hugging Face repositories, inspect their metadata and save the ones worth a
            closer look. Discovery is separate from execution: only models enabled on this server can
            run in chat.
          </p>

          <form
            className="hub-search"
            role="search"
            onSubmit={(event) => {
              event.preventDefault();
              setDebounced(query.trim());
            }}
          >
            <Search size={18} className="hub-search-icon" aria-hidden="true" />
            <label htmlFor="hub-search-input" className="sr-only">
              Search Hugging Face models
            </label>
            <input
              id="hub-search-input"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Search by model name, author or keyword"
              autoComplete="off"
            />
            {query ? (
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  setQuery('');
                  setDebounced('');
                }}
                aria-label="Clear search"
              >
                <X size={14} />
              </button>
            ) : null}
          </form>

          <div className="hub-filters">
            <FilterSelect
              label="Task"
              value={filters.task}
              onChange={(value) => changeFilter('task', value)}
              placeholder="Any task"
              options={HUB_TASKS}
            />
            <FilterSelect
              label="Provider"
              value={filters.provider}
              onChange={(value) => changeFilter('provider', value)}
              placeholder="Any provider"
              options={HUB_PROVIDERS.map((value) => ({
                value,
                label: value === 'all' ? 'Any hosted provider' : value,
              }))}
            />
            <FilterSelect
              label="Library"
              value={filters.library}
              onChange={(value) => changeFilter('library', value)}
              placeholder="Any library"
              options={HUB_LIBRARIES.map((value) => ({ value, label: value }))}
            />
            <FilterSelect
              label="Licence"
              value={filters.licence}
              onChange={(value) => changeFilter('licence', value)}
              placeholder="Any licence"
              options={HUB_LICENCES.map((value) => ({ value, label: value }))}
            />
            <FilterSelect
              label="Size"
              value={filters.size}
              onChange={(value) => changeFilter('size', value)}
              placeholder="Any size"
              options={HUB_PARAMETER_RANGES.filter((range) => range.value).map((range) => ({
                value: range.value,
                label: range.label,
              }))}
            />
            <label className="hub-filter">
              <span>Sort</span>
              <select
                value={filters.sort}
                onChange={(event) => changeFilter('sort', event.target.value)}
                className="input"
              >
                {HUB_SORTS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>

            <div className="hub-filter-actions">
              <button
                type="button"
                className="chip"
                data-active={savedOnly}
                onClick={() => setSavedOnly((value) => !value)}
                aria-pressed={savedOnly}
              >
                <Bookmark size={12} />
                Saved ({saved.length})
              </button>
              {hasFilters || savedOnly ? (
                <button type="button" className="chip" onClick={clearFilters}>
                  Clear filters
                  {activeFilterCount ? ` (${activeFilterCount})` : ''}
                </button>
              ) : null}
            </div>
          </div>

          <p className="hub-hint">
            Public metadata only. No model weights are downloaded, and a listed model is not
            automatically executable.
          </p>
        </section>

        {savedOnly ? (
          <section className="hub-results" aria-labelledby="hub-saved-title">
            <div className="hub-results-head">
              <div>
                <h2 id="hub-saved-title">Saved models</h2>
                <p>Stored in this browser. Saving never enables inference.</p>
              </div>
              <span className="hub-count">{savedResults.length} saved</span>
            </div>
            {!savedReady ? (
              <div className="hub-grid">
                {Array.from({ length: 3 }, (_, index) => (
                  <ModelCardSkeleton key={index} />
                ))}
              </div>
            ) : savedResults.length === 0 ? (
              <div className="hub-empty">
                <Bookmark size={22} />
                <h3>No saved models yet</h3>
                <p>
                  {saved.length
                    ? 'No saved model matches this search.'
                    : 'Save a model while browsing and it will appear here.'}
                </p>
                <button type="button" className="btn-ghost !py-2 !text-[0.72rem]" onClick={clearFilters}>
                  Browse the Hub
                </button>
              </div>
            ) : (
              <div className="hub-grid">
                {savedResults.map((model) => (
                  <ModelCard
                    key={model.id}
                    model={model}
                    saved
                    onSave={() => toggleSaved(model)}
                    onOpen={() => setDetailId(model.id)}
                  />
                ))}
              </div>
            )}
          </section>
        ) : (
          <>
            {!hasFilters ? (
              <div className="hub-rails">
                <Rail
                  title="Trending now"
                  caption="Repositories gaining attention across the Hub."
                  items={rails?.trending ?? []}
                  loading={railsLoading}
                  savedIds={savedIds}
                  onSave={toggleSaved}
                  onOpen={setDetailId}
                />
                <Rail
                  title="Most downloaded"
                  caption="The models the community reaches for most."
                  items={rails?.popular ?? []}
                  loading={railsLoading}
                  savedIds={savedIds}
                  onSave={toggleSaved}
                  onOpen={setDetailId}
                />
                <Rail
                  title="Recently updated"
                  caption="Fresh commits from authors and organisations."
                  items={rails?.updated ?? []}
                  loading={railsLoading}
                  savedIds={savedIds}
                  onSave={toggleSaved}
                  onOpen={setDetailId}
                />
                <Rail
                  title="Featured hosted models"
                  caption="Served by at least one Inference Provider."
                  items={rails?.featured ?? []}
                  loading={railsLoading}
                  savedIds={savedIds}
                  onSave={toggleSaved}
                  onOpen={setDetailId}
                />
                {railsError ? (
                  <div className="hub-error">
                    <p>{railsError}</p>
                    <button
                      type="button"
                      className="btn-ghost !py-1.5 !text-[0.7rem]"
                      onClick={() => setRailsKey((value) => value + 1)}
                    >
                      <RefreshCw size={13} />
                      Retry featured models
                    </button>
                  </div>
                ) : null}
              </div>
            ) : null}

            <section className="hub-results" ref={resultsRef} aria-labelledby="hub-results-title">
              <div className="hub-results-head">
                <div>
                  <h2 id="hub-results-title">{hasFilters ? 'Search results' : 'All models'}</h2>
                  <p>
                    {hasFilters
                      ? `Matches for ${[debounced && `“${debounced}”`, ...Object.entries(filters).filter(([, value]) => value && value !== 'downloads').map(([, value]) => value)].filter(Boolean).join(' · ')}`
                      : 'Browse every public repository. Use the filters to narrow the list.'}
                  </p>
                </div>
                <span className="hub-count">
                  {loading ? 'Searching…' : `${results?.items.length ?? 0} on this page`}
                  {results?.cached && !loading ? ' · cached' : ''}
                </span>
              </div>

              {error ? (
                <div className="hub-error" role="alert">
                  <p>{error}</p>
                  <button
                    type="button"
                    className="btn-ghost !py-1.5 !text-[0.7rem]"
                    onClick={() => setReloadKey((value) => value + 1)}
                  >
                    <RefreshCw size={13} />
                    Try again
                  </button>
                </div>
              ) : loading ? (
                <div className="hub-grid" aria-live="polite" aria-busy="true">
                  {Array.from({ length: 6 }, (_, index) => (
                    <ModelCardSkeleton key={index} />
                  ))}
                </div>
              ) : results && results.items.length > 0 ? (
                <>
                  <div className="hub-grid">
                    {results.items.map((model) => (
                      <ModelCard
                        key={model.id}
                        model={model}
                        saved={savedIds.has(model.id)}
                        onSave={() => toggleSaved(model)}
                        onOpen={() => setDetailId(model.id)}
                      />
                    ))}
                  </div>
                  <div className="hub-pager">
                    <button
                      type="button"
                      className="btn-ghost !py-2 !text-[0.7rem]"
                      onClick={previousPage}
                      disabled={page <= 1}
                    >
                      <ChevronLeft size={14} />
                      Previous
                    </button>
                    <span>Page {page}</span>
                    <button
                      type="button"
                      className="btn-ghost !py-2 !text-[0.7rem]"
                      onClick={nextPage}
                      disabled={!results.next_cursor}
                    >
                      Next
                      <ChevronRight size={14} />
                    </button>
                  </div>
                </>
              ) : (
                <div className="hub-empty">
                  <Sparkles size={22} />
                  <h3>No models found</h3>
                  <p>Try a shorter search, or remove one of the filters.</p>
                  <button type="button" className="btn-ghost !py-2 !text-[0.72rem]" onClick={clearFilters}>
                    Clear filters
                  </button>
                </div>
              )}
            </section>
          </>
        )}
      </main>

      {detailId ? (
        <ModelDetailPanel
          detail={detail}
          loading={detailLoading}
          error={detailError}
          saved={savedIds.has(detailId)}
          onSave={() => {
            const model: HubCardItem = detailModel ?? {
              id: detailId,
              author: detailId.split('/')[0] ?? detailId,
              task: null,
              licence: null,
              downloads: null,
              likes: null,
              compatibility: 'UNKNOWN',
              repository_url: `https://huggingface.co/${detailId}`,
            };
            toggleSaved(model);
          }}
          onRetry={() => setDetailRetry((value) => value + 1)}
          onRefreshStatus={() => {
            void api.models(true).catch(() => undefined).finally(() => {
              setDetailRetry((value) => value + 1);
            });
          }}
          onClose={() => {
            setDetailId(null);
            setDetail(null);
          }}
        />
      ) : null}
    </div>
  );
}
