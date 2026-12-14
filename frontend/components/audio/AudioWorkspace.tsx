'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useEffect, useState } from 'react';
import { ArrowLeft, AudioLines, Boxes, Mic2, SlidersHorizontal, Volume2 } from 'lucide-react';
import { TranscriptionWorkspace } from './TranscriptionWorkspace';
import { SpeechWorkspace } from './SpeechWorkspace';
import { AudioModelCatalogue } from './AudioModelCatalogue';
import { BrandMark } from '@/components/shared/BrandMark';
import { useAuth } from '@/hooks/useAuth';
import { useSettings } from '@/hooks/useSettings';
import { api } from '@/lib/api';
import { brand } from '@/lib/brand';
import type { AudioModelsResponse, AudioRecommendation } from '@/lib/audio';

type Tab = 'transcribe' | 'speak' | 'models';

const TABS: { id: Tab; label: string; icon: typeof Mic2 }[] = [
  { id: 'transcribe', label: 'Transcribe', icon: Mic2 },
  { id: 'speak', label: 'Speak', icon: Volume2 },
  { id: 'models', label: 'Audio models', icon: Boxes },
];

export function AudioWorkspace() {
  const router = useRouter();
  const { token } = useAuth();
  const { settings, update } = useSettings();
  const [tab, setTab] = useState<Tab>('transcribe');
  const [data, setData] = useState<AudioModelsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [recommendations, setRecommendations] = useState<AudioRecommendation[]>([]);

  useEffect(() => {
    let active = true;
    api
      .audioModels()
      .then((response) => {
        if (!active) return;
        setData(response);
        setError(null);
        setLoading(false);
      })
      .catch((cause) => {
        if (!active) return;
        setError((cause as Error).message);
        setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;
    const execution = settings.audioExecutionPreference;
    const cost = settings.audioCostPreference;
    const tasks: ('transcription' | 'speech')[] =
      tab === 'models' ? ['transcription', 'speech'] : [tab === 'speak' ? 'speech' : 'transcription'];
    Promise.all(tasks.map((task) => api.audioModels(task, execution, cost)))
      .then((responses) => {
        if (!active) return;
        setRecommendations(responses.flatMap((response) => response.recommendations));
        setData((current) => current ?? responses[0]);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [tab, settings.audioExecutionPreference, settings.audioCostPreference]);

  const models = data?.models ?? [];
  const transcriptionModels = models.filter((model) => model.task === 'transcription');
  const speechModels = models.filter((model) => model.task === 'speech');

  const useInChat = (text: string) => {
    if (!text.trim()) return;
    try {
      window.sessionStorage.setItem('emberline.audioDraft', text.trim());
    } catch {
      /* storage can be blocked; chat still opens */
    }
    router.push('/chat');
  };

  return (
    <div className="audio-page">
      <header className="app-topbar sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-[var(--hairline-soft)] px-4 py-3 backdrop-blur-md md:px-6">
        <div className="flex items-center gap-3">
          <Link href="/chat" className="icon-btn" aria-label="Back to chat">
            <ArrowLeft size={15} />
          </Link>
          <BrandMark size={24} />
          <span className="font-display text-sm uppercase tracking-[0.2em]">{brand.name}</span>
          <span className="hidden text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)] sm:inline">
            Audio
          </span>
        </div>
        <div className="flex gap-1">
          <Link href="/models" className="btn-ghost !hidden !px-3 !py-1.5 !text-[0.7rem] sm:!inline-flex">
            <Boxes size={13} />
            Model Hub
          </Link>
          <Link href="/settings" className="btn-ghost !px-3 !py-1.5 !text-[0.7rem]">
            <SlidersHorizontal size={13} />
            Settings
          </Link>
        </div>
      </header>

      <main className="audio-main">
        <div className="audio-hero">
          <span className="audio-hero-icon" aria-hidden="true">
            <AudioLines size={22} />
          </span>
          <div>
            <h1>Audio workspace</h1>
            <p>
              Record, transcribe, review and listen. Audio uses its own typed providers; it never
              moves through the chat-completions route.
            </p>
          </div>
        </div>

        <div className="audio-tabs" role="tablist" aria-label="Audio workspace sections">
          {TABS.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                role="tab"
                aria-selected={tab === item.id}
                className="audio-tab"
                data-active={tab === item.id}
                onClick={() => setTab(item.id)}
              >
                <Icon size={14} />
                {item.label}
              </button>
            );
          })}
        </div>

        {!data?.audio_enabled && !loading ? (
          <div className="notice" role="status">
            Audio is disabled on this server. The workspace stays visible so the unavailable state
            is truthful, but no audio request can run.
          </div>
        ) : null}

        {tab === 'transcribe' ? (
          <TranscriptionWorkspace
            token={token}
            models={transcriptionModels}
            maxMb={data?.max_upload_mb ?? 25}
            maxSeconds={data?.max_duration_seconds ?? 600}
            onUseInChat={useInChat}
          />
        ) : tab === 'speak' ? (
          <SpeechWorkspace token={token} models={speechModels} />
        ) : (
          <AudioModelCatalogue
            models={models}
            recommendations={recommendations}
            loading={loading}
            error={error}
            configured={data?.configured ?? {}}
            supportedFormats={data?.supported_formats ?? []}
            execution={settings.audioExecutionPreference}
            cost={settings.audioCostPreference}
            onExecutionChange={(value) =>
              update({ audioExecutionPreference: value as typeof settings.audioExecutionPreference })
            }
            onCostChange={(value) =>
              update({ audioCostPreference: value as typeof settings.audioCostPreference })
            }
          />
        )}
      </main>
    </div>
  );
}
