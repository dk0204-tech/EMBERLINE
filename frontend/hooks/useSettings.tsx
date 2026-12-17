'use client';

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { BallPreset } from '@/components/ai/CrystalizedBall';
import { SETTINGS_KEY } from '@/lib/guest-store';
import type {
  ResponseLength,
  ResponseMode,
  WebSearchDepth,
  WebSearchFreshness,
  WebSearchMode,
} from '@/lib/types';

export type QualityChoice = 'auto' | 'high' | 'balanced' | 'low';
export type ThemeMode = 'dark' | 'light';

export type OrchestrationExecutionPreference =
  | 'balanced'
  | 'local-only'
  | 'hosted'
  | 'privacy-first';
export type OrchestrationCostPreference =
  | 'lowest'
  | 'fastest'
  | 'local-only'
  | 'hosted preferred'
  | 'balanced'
  | 'manual';

export type AudioExecutionPreference = 'balanced' | 'hosted' | 'local-only' | 'privacy-first';
export type AudioCostPreference = 'balanced' | 'lowest' | 'fastest';

export interface AppSettings {
  preset: BallPreset;
  quality: QualityChoice;
  reducedMotion: boolean;
  theme: ThemeMode;
  allowFallback: boolean;
  /** Phase 7 orchestration. Recommendation-only on by default. */
  orchestrationRecommendationOnly: boolean;
  /** Opt-in only. Defaults off; enabling never switches local → hosted. */
  orchestrationAutomaticSelection: boolean;
  orchestrationExecutionPreference: OrchestrationExecutionPreference;
  orchestrationCostPreference: OrchestrationCostPreference;
  orchestrationDefaultTask: string; // TaskId, kept stringly to avoid a lib cycle in this hook
  /** Manual selection always wins when true (the default). */
  orchestrationManualOverride: boolean;
  /** Phase 9 audio. Transcripts are not stored by default. */
  audioAutoSendTranscript: boolean;
  audioRetainTranscripts: boolean;
  audioDefaultTranscriptionModel: string;
  audioDefaultSpeechModel: string;
  audioDefaultVoice: string;
  audioExecutionPreference: AudioExecutionPreference;
  audioCostPreference: AudioCostPreference;
  /** Phase 10.4 generation controls. Manual selection always wins. */
  responseMode: ResponseMode;
  responseLength: ResponseLength;
  /** Phase 11.3 live web search. Automatic mode is opt-in. */
  webSearchMode: WebSearchMode;
  webSearchEnabled: boolean;
  webSearchFreshness: WebSearchFreshness;
  webSearchDepth: WebSearchDepth;
  webSearchStartDate: string;
  webSearchEndDate: string;
}

const DEFAULTS: AppSettings = {
  preset: 'ember',
  quality: 'auto',
  reducedMotion: false,
  theme: 'dark',
  allowFallback: false,
  orchestrationRecommendationOnly: true,
  orchestrationAutomaticSelection: false,
  orchestrationExecutionPreference: 'balanced',
  orchestrationCostPreference: 'balanced',
  orchestrationDefaultTask: 'general',
  orchestrationManualOverride: true,
  audioAutoSendTranscript: false,
  audioRetainTranscripts: false,
  audioDefaultTranscriptionModel: '',
  audioDefaultSpeechModel: '',
  audioDefaultVoice: '',
  audioExecutionPreference: 'balanced',
  audioCostPreference: 'balanced',
  responseMode: 'balanced',
  responseLength: 'standard',
  webSearchMode: 'manual',
  webSearchEnabled: false,
  webSearchFreshness: 'any',
  webSearchDepth: 'standard',
  webSearchStartDate: '',
  webSearchEndDate: '',
};

interface SettingsContextValue {
  settings: AppSettings;
  update: (patch: Partial<AppSettings>) => void;
  reducedMotion: boolean;
  particleBudget: number;
}

const SettingsContext = createContext<SettingsContextValue | null>(null);

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [settings, setSettings] = useState<AppSettings>(DEFAULTS);
  const [systemReduced, setSystemReduced] = useState(false);
  const [viewport, setViewport] = useState({ width: 1440, dpr: 1 });

  useEffect(() => {
    try {
      const raw = window.localStorage.getItem(SETTINGS_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<AppSettings>;
        // eslint-disable-next-line react-hooks/set-state-in-effect -- storage is read after mount to avoid an SSR hydration mismatch
        setSettings((current) => ({ ...current, ...parsed }));
      }
    } catch {
      /* ignore malformed settings */
    }
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    setSystemReduced(media.matches);
    const listener = (event: MediaQueryListEvent) => setSystemReduced(event.matches);
    media.addEventListener('change', listener);
    const onResize = () =>
      setViewport({ width: window.innerWidth, dpr: window.devicePixelRatio || 1 });
    onResize();
    window.addEventListener('resize', onResize);
    return () => {
      media.removeEventListener('change', listener);
      window.removeEventListener('resize', onResize);
    };
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = settings.theme;
    document.documentElement.style.colorScheme = settings.theme;
    try {
      window.localStorage.setItem(SETTINGS_KEY, JSON.stringify(settings));
    } catch {
      /* ignore */
    }
  }, [settings]);

  const update = useCallback((patch: Partial<AppSettings>) => {
    setSettings((current) => ({ ...current, ...patch }));
  }, []);

  const reducedMotion = settings.reducedMotion || systemReduced;

  const particleBudget = useMemo(() => {
    if (settings.quality === 'low') return 4500;
    if (settings.quality === 'high') return 15000;
    if (settings.quality === 'balanced') return 9000;
    if (viewport.width < 768) return 6000;
    return viewport.dpr > 2 ? 10000 : 14000;
  }, [settings.quality, viewport]);

  const value = useMemo(
    () => ({ settings, update, reducedMotion, particleBudget }),
    [settings, update, reducedMotion, particleBudget],
  );

  return <SettingsContext.Provider value={value}>{children}</SettingsContext.Provider>;
}

export function useSettings(): SettingsContextValue {
  const context = useContext(SettingsContext);
  if (!context) throw new Error('useSettings must be used inside SettingsProvider');
  return context;
}
