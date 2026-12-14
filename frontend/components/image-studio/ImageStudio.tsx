'use client';

import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowLeft, Boxes, Download, ImageIcon, RefreshCw, Sparkles, Trash2, Wand2 } from 'lucide-react';
import { brand } from '@/lib/brand';
import { api, dataUrl } from '@/lib/api';
import {
  deleteGuestImageAsync,
  loadGuestImagesAsync,
  saveGuestImagesAsync,
} from '@/lib/guest-store';
import { useAuth } from '@/hooks/useAuth';
import { BrandMark } from '@/components/shared/BrandMark';
import type { GeneratedImage, PublicConfig } from '@/lib/types';

const DitherVeil = dynamic(() => import('@/components/ai/DitherVeil'), { ssr: false });
const PlasmaWave = dynamic(() => import('@/components/ai/PlasmaWave'), { ssr: false });

type Pattern = 'bayer' | 'noise' | 'atkinson' | 'floyd' | 'lines';
type Palette = 'duotone' | 'rgb';

const RATIOS = ['1:1', '16:9', '9:16', '4:3', '3:4'] as const;
const PATTERNS: Pattern[] = ['floyd', 'atkinson', 'bayer', 'noise', 'lines'];

export function ImageStudio() {
  const { token } = useAuth();
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [prompt, setPrompt] = useState('');
  const [ratio, setRatio] = useState<(typeof RATIOS)[number]>('1:1');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [current, setCurrent] = useState<GeneratedImage | null>(null);
  const [gallery, setGallery] = useState<GeneratedImage[]>([]);
  const [veil, setVeil] = useState(true);
  const [pattern, setPattern] = useState<Pattern>('floyd');
  const [palette, setPalette] = useState<Palette>('duotone');
  const [pixelSize, setPixelSize] = useState(2);
  const [revealRadius, setRevealRadius] = useState(220);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.publicConfig().then(setConfig).catch(() => undefined);
    void loadGuestImagesAsync().then(setGallery);
    if (token) {
      api
        .imageHistory(token)
        .then((data) => {
          if (data.images.length) {
            setGallery((existing) => {
              const seen = new Set(existing.map((item) => item.id));
              return [...existing, ...data.images.filter((item) => !seen.has(item.id))].slice(0, 24);
            });
          }
        })
        .catch(() => undefined);
    }
  }, [token]);

  const generate = useCallback(async () => {
    const clean = prompt.trim();
    if (!clean || busy) return;
    setBusy(true);
    setError(null);
    try {
      const image = await api.generateImage(clean, ratio, token);
      setCurrent(image);
      setGallery((existing) => {
        const next = [image, ...existing.filter((item) => item.id !== image.id)].slice(0, 12);
        if (!token) {
          void saveGuestImagesAsync(next).then((saved) => {
            if (!saved) setNotice('This browser is out of local storage. Older guest images may not be kept.');
          });
        }
        return next;
      });
    } catch (generationError) {
      setError((generationError as Error).message);
    } finally {
      setBusy(false);
    }
  }, [busy, prompt, ratio, token]);

  const download = async () => {
    if (!current) return;
    const src = dataUrl(current);
    if (!src) return;
    const name = `emberline-${current.id.slice(0, 8)}.jpg`;
    try {
      const response = await fetch(src);
      if (!response.ok) throw new Error('download failed');
      const blob = await response.blob();
      const objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = objectUrl;
      anchor.download = name;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(objectUrl);
    } catch {
      window.open(src, '_blank', 'noopener,noreferrer');
    }
  };

  const removeImage = async (image: GeneratedImage) => {
    setGallery((existing) => {
      const next = existing.filter((item) => item.id !== image.id);
      if (!token) void deleteGuestImageAsync(image.id);
      return next;
    });
    if (current?.id === image.id) setCurrent(null);
    if (token && !image.id.startsWith('local-')) {
      try {
        await api.deleteImage(image.id, token);
      } catch (deleteError) {
        setError((deleteError as Error).message);
      }
    }
  };

  const loadLocalFile = (file: File | undefined) => {
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const url = String(reader.result);
      const [meta, base64] = url.split(',');
      const mime = meta.replace('data:', '').replace(';base64', '');
      setCurrent({
        id: `local-${Date.now()}`,
        prompt: file.name,
        image_base64: base64,
        mime,
        width: 0,
        height: 0,
        model: 'local preview',
        created_at: new Date().toISOString(),
      });
      setNotice('Local image loaded into the dither preview. It is not a model-generated image.');
    };
    reader.readAsDataURL(file);
    setVeil(true);
  };

  const imageEnabled = config?.image_generation_enabled !== false;

  return (
    <div className="min-h-[100dvh]">
      <header className="app-topbar sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-[var(--hairline-soft)] px-4 py-3 backdrop-blur-md md:px-6">
        <div className="flex items-center gap-3">
          <Link href="/" className="icon-btn" aria-label="Back to landing page">
            <ArrowLeft size={15} />
          </Link>
          <BrandMark size={24} />
          <span className="font-display text-sm tracking-[0.2em] uppercase">{brand.name}</span>
          <span className="hidden text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)] sm:inline">
            Image Studio
          </span>
        </div>
        <nav className="flex items-center gap-1 text-xs text-[var(--muted)]">
          <Link href="/chat" className="btn-ghost !py-1.5 !px-3 !text-[0.7rem] max-[420px]:!hidden">
            Workspace
          </Link>
          <Link href="/models" className="btn-ghost !py-1.5 !px-3 !text-[0.7rem] max-[420px]:!hidden">
            <Boxes size={13} />
            Model Hub
          </Link>
          <Link href="/settings" className="btn-ghost !py-1.5 !px-3 !text-[0.7rem] max-[420px]:!px-2">
            Settings
          </Link>
        </nav>
      </header>

      <div className="studio-grid">
        <aside className="studio-panel">
          <h2>Compose</h2>
          <p className="mt-1 text-[0.7rem] leading-relaxed text-[var(--faint)]">
            {config
              ? `${config.image_model_label || config.image_model || 'The image model'} on Cloudflare Workers AI. Each generation uses the free daily allocation.`
              : 'Cloudflare Workers AI image generation. Each generation uses the free daily allocation.'}
          </p>
          {!imageEnabled ? (
            <p className="notice mt-3">
              Image generation is not configured. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN to the
              backend.
            </p>
          ) : null}

          <label htmlFor="image-prompt" className="field">
            <span>Prompt</span>
            <textarea
              id="image-prompt"
              className="input min-h-[110px] resize-y"
              value={prompt}
              maxLength={2000}
              placeholder="A crystal sphere of warm amber light on black glass, cinematic, fine grain…"
              onChange={(event) => setPrompt(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) void generate();
              }}
            />
          </label>

          <div className="field">
            <span>Aspect ratio</span>
            <div className="chip-row">
              {RATIOS.map((value) => (
                <button key={value} type="button" className="chip" data-active={ratio === value} onClick={() => setRatio(value)}>
                  {value}
                </button>
              ))}
            </div>
          </div>

          <button type="button" className="btn-primary mt-4 w-full" onClick={() => void generate()} disabled={busy || !prompt.trim() || !imageEnabled}>
            {busy ? <span className="spinner !border-[rgba(29,17,10,0.3)] !border-t-[#1d110a]" /> : <Sparkles size={14} />}
            {busy ? 'Generating…' : 'Generate image'}
          </button>
          {current && !current.id.startsWith('local-') && imageEnabled ? (
            <button
              type="button"
              className="btn-ghost mt-2 w-full !text-xs"
              onClick={() => void generate()}
              disabled={busy || !prompt.trim()}
            >
              <RefreshCw size={13} />
              Regenerate
            </button>
          ) : null}

          <div className="field mt-4">
            <span>Preview an image</span>
            <input
              ref={fileInput}
              id="veil-file"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              className="sr-only"
              aria-label="Upload a local image for the dither preview"
              onChange={(event) => loadLocalFile(event.target.files?.[0])}
            />
            <button type="button" className="btn-ghost !justify-start !text-xs" onClick={() => fileInput.current?.click()}>
              <ImageIcon size={13} />
              Use a local image
            </button>
          </div>

          {error ? (
            <div className="error-box" role="alert">
              {error}
            </div>
          ) : null}
          {notice ? <p className="mt-3 text-[0.68rem] leading-relaxed text-[var(--faint)]">{notice}</p> : null}

          {gallery.length ? (
            <>
              <h3 className="mt-6 text-[0.65rem] uppercase tracking-[0.16em] text-[var(--faint)]">Recent</h3>
              <div className="gallery-grid">
                {gallery.map((item) => (
                  <figure className="gallery-item relative" key={item.id}>
                    <img src={dataUrl(item)} alt={item.prompt} />
                    <button type="button" onClick={() => setCurrent(item)} aria-label={`Show image: ${item.prompt}`} />
                    <button
                      type="button"
                      className="icon-btn !absolute right-1.5 top-1.5 z-10 !h-6 !w-6 bg-black/45"
                      onClick={() => void removeImage(item)}
                      aria-label={`Delete image: ${item.prompt}`}
                    >
                      <Trash2 size={11} />
                    </button>
                    <figcaption>{item.prompt}</figcaption>
                  </figure>
                ))}
              </div>
            </>
          ) : null}
        </aside>

        <section className="studio-stage" aria-label="Image preview">
          <div className="studio-canvas">
            {current ? (
              veil ? (
                <div className="dither-mount">
                  <DitherVeil
                    src={dataUrl(current)}
                    fit="contain"
                    pattern={pattern}
                    palette={palette}
                    pixelSize={pixelSize}
                    levels={2}
                    contrast={1.15}
                    revealRadius={revealRadius}
                    softness={0.6}
                    inkColor="#150a05"
                    paperColor="#f6ece2"
                    rimColor="#f1b98a"
                    rim={0.6}
                    clickBurst
                  />
                </div>
              ) : (
                <img src={dataUrl(current)} alt={current.prompt} className="absolute inset-0 h-full w-full object-contain p-4" />
              )
            ) : (
              <div className="studio-empty">
                <div className="studio-empty-plasma" aria-hidden="true">
                  <PlasmaWave
                    colors={['#e8a06a', '#5f2a10']}
                    speed={0.5}
                    speed1={0.04}
                    speed2={0.035}
                    bend1={1}
                    bend2={0.6}
                    thickness={0.2}
                    glow={0.7}
                    core={0.4}
                    grain={0.02}
                    quality={0.5}
                    fade={0.55}
                    opacity={0.42}
                  />
                </div>
                <Wand2 size={26} className="text-[var(--apricot)]" />
                <p className="max-w-[30ch] text-[0.82rem] leading-relaxed">
                  Describe an image. It will arrive here as a real generated file, veiled in dither until you
                  move the pointer across it.
                </p>
                {busy ? (
                  <p className="flex items-center gap-2 text-[0.72rem] text-[var(--muted)]">
                    <span className="spinner" /> Working with the image model…
                  </p>
                ) : null}
              </div>
            )}
          </div>

          <div className="studio-controls">
            <button type="button" className="chip" data-active={veil} onClick={() => setVeil((value) => !value)}>
              {veil ? 'Dither veil on' : 'Original view'}
            </button>
            {veil ? (
              <>
                <label className="flex items-center gap-2">
                  Pattern
                  <select className="model-select !text-[0.66rem]" value={pattern} onChange={(event) => setPattern(event.target.value as Pattern)}>
                    {PATTERNS.map((value) => (
                      <option key={value} value={value}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-2">
                  Palette
                  <select className="model-select !text-[0.66rem]" value={palette} onChange={(event) => setPalette(event.target.value as Palette)}>
                    <option value="duotone">duotone</option>
                    <option value="rgb">rgb</option>
                  </select>
                </label>
                <label className="flex items-center gap-2">
                  Grain
                  <input
                    type="range"
                    min={1}
                    max={6}
                    step={1}
                    value={pixelSize}
                    onChange={(event) => setPixelSize(Number(event.target.value))}
                    className="w-20 accent-[var(--apricot)]"
                    aria-label="Dither pixel size"
                  />
                </label>
                <label className="flex items-center gap-2">
                  Reveal
                  <input
                    type="range"
                    min={80}
                    max={420}
                    step={20}
                    value={revealRadius}
                    onChange={(event) => setRevealRadius(Number(event.target.value))}
                    className="w-20 accent-[var(--apricot)]"
                    aria-label="Reveal radius"
                  />
                </label>
              </>
            ) : null}
            <span className="flex-1" />
            <button type="button" className="btn-ghost !py-1.5 !text-[0.7rem]" onClick={() => void download()} disabled={!current}>
              <Download size={13} />
              Download original
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
