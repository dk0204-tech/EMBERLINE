'use client';

import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { ArrowRight, ArrowUpRight } from 'lucide-react';
import { brand } from '@/lib/brand';
import { BrandMark } from '@/components/shared/BrandMark';
import { useSettings } from '@/hooks/useSettings';
import { useMediaQuery } from '@/hooks/useMediaQuery';

const CrystalizedBall = dynamic(() => import('@/components/ai/CrystalizedBall'), {
  ssr: false,
  loading: () => <div className="ball-fallback" aria-hidden="true" />,
});

const PlasmaWave = dynamic(() => import('@/components/ai/PlasmaWave'), { ssr: false });

const NeonGlyphs = dynamic(() => import('@/components/ai/NeonGlyphs'), {
  ssr: false,
  loading: () => <div className="glyph-fallback" aria-hidden="true" />,
});

const CAPABILITIES = [
  {
    title: 'Chat',
    body: 'Ask a question, refine the answer and follow the conversation as it develops.',
    link: '/chat',
    action: 'Start a chat',
  },
  {
    title: 'Image understanding',
    body: 'Upload an image and ask the model to explain what it contains.',
    link: '/chat',
    action: 'Attach an image',
  },
  {
    title: 'Document reading',
    body: 'Extract text from PDFs, DOCX and TXT files, find relevant passages and ask questions about them.',
    link: '/chat',
    action: 'Read a document',
  },
  {
    title: 'Image generation',
    body: 'Turn a written description into a generated image and download the original.',
    link: '/images',
    action: 'Open Image Studio',
  },
];

const DETAILS = [
  {
    label: 'Saved conversations',
    detail: 'Return to your conversations and continue where you left off. Guest history stays in this browser.',
  },
  {
    label: 'Answers you can stop',
    detail: 'Answers stream as they are written. Stop a response or ask again without starting over.',
  },
  {
    label: 'Files read on the server',
    detail: 'PDF pages, DOCX text and OCR on images are processed on the backend before they reach a model.',
  },
  {
    label: 'Export when you need it',
    detail: 'Download one conversation as Markdown or JSON, or export your account data from Settings.',
  },
];

const GLYPH_COLORS = ['#f1b98a', '#f6ece2', '#c97a3d', '#ffe0bd', '#8a3f18'];

export default function Landing() {
  const [introDone, setIntroDone] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const { reducedMotion, particleBudget } = useSettings();
  const wide = useMediaQuery('(min-width: 1024px)');
  const orbRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (reducedMotion) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- one-shot reduced-motion gate on mount
      setIntroDone(true);
      return;
    }
    const timer = window.setTimeout(() => setIntroDone(true), 1250);
    return () => window.clearTimeout(timer);
  }, [reducedMotion]);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    const elements = Array.from(document.querySelectorAll<HTMLElement>('[data-reveal]'));
    if (reducedMotion || typeof IntersectionObserver === 'undefined') {
      elements.forEach((element) => element.classList.add('in-view'));
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add('in-view');
            observer.unobserve(entry.target);
          }
        });
      },
      { rootMargin: '0px 0px -8% 0px', threshold: 0.12 },
    );
    elements.forEach((element) => observer.observe(element));
    return () => observer.disconnect();
  }, [reducedMotion]);

  useEffect(() => {
    if (!wide || reducedMotion) return;
    let frame = 0;
    const onScroll = () => {
      if (frame) return;
      frame = window.requestAnimationFrame(() => {
        frame = 0;
        const shift = Math.min(window.scrollY * 0.04, 26);
        if (orbRef.current) orbRef.current.style.setProperty('--orb-shift', `${shift}px`);
      });
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      window.cancelAnimationFrame(frame);
      window.removeEventListener('scroll', onScroll);
    };
  }, [wide, reducedMotion]);

  return (
    <div className="landing">
      <div className={`intro-loader ${introDone ? 'done' : ''}`} aria-hidden={introDone}>
        <div className="intro-inner">
          <span className="intro-mark">{brand.name}</span>
          <div className="intro-line">
            <span />
          </div>
        </div>
      </div>

      <div className={`landing-shell ${introDone ? 'ready' : ''}`}>
        <header className={`landing-nav ${scrolled ? 'scrolled' : ''}`}>
          <Link href="/" className="flex items-center gap-3" aria-label={`${brand.name} home`}>
            <BrandMark size={27} />
            <span className="wordmark">{brand.name}</span>
            <span className="wordmark-sub">AI workspace</span>
          </Link>
          <nav className="nav-links" aria-label="Landing navigation">
            <a href="#capabilities">What you can do</a>
            <a href="#signal">How it works</a>
            <Link href="/models">Model Hub</Link>
            <Link href="/privacy">Privacy</Link>
          </nav>
          <Link href="/chat" className="btn-primary nav-cta">
            Open workspace
            <ArrowUpRight size={14} />
          </Link>
        </header>

        <main>
          <section className="hero" aria-labelledby="hero-title">
            {wide ? (
              <div className="hero-plasma" aria-hidden="true">
                <PlasmaWave
                  colors={['#e8a06a', '#7a3414']}
                  speed={0.75}
                  speed1={0.045}
                  speed2={0.038}
                  bend1={1.1}
                  bend2={0.7}
                  thickness={0.24}
                  glow={0.9}
                  core={0.45}
                  grain={0.02}
                  quality={0.6}
                  fade={0.35}
                  opacity={0.5}
                  mouseInteraction
                  paused={reducedMotion}
                />
              </div>
            ) : null}

            <div className="hero-copy">
              <h1 id="hero-title" className="display hero-title">
                <span className="line">
                  <span style={{ '--line-delay': '140ms' } as CSSProperties}>Ask questions.</span>
                </span>
                <span className="line">
                  <span style={{ '--line-delay': '260ms' } as CSSProperties}>Explore images.</span>
                </span>
                <span className="line">
                  <span style={{ '--line-delay': '380ms' } as CSSProperties}>
                    Work through <em>documents.</em>
                  </span>
                </span>
              </h1>
              <p className="hero-sub reveal" style={{ '--reveal-delay': '480ms' } as CSSProperties}>
                Chat with AI models, inspect images, extract information from files and create new visuals
                in one workspace.
              </p>
              <div className="hero-actions reveal" style={{ '--reveal-delay': '580ms' } as CSSProperties}>
                <Link href="/chat" className="btn-primary">
                  Open workspace
                  <ArrowRight size={15} />
                </Link>
                <a href="#capabilities" className="text-link">
                  Explore features
                  <ArrowUpRight size={13} />
                </a>
              </div>
              <dl className="hero-meta reveal" style={{ '--reveal-delay': '680ms' } as CSSProperties}>
                <div>
                  <dt>Chat</dt>
                  <dd>Stream or stop an answer</dd>
                </div>
                <div>
                  <dt>Images</dt>
                  <dd>Understand or generate</dd>
                </div>
                <div>
                  <dt>Files</dt>
                  <dd>PDF, DOCX, TXT and OCR</dd>
                </div>
              </dl>
            </div>

            <div
              ref={orbRef}
              className="hero-visual reveal"
              style={{ '--reveal-delay': '300ms' } as CSSProperties}
            >
              <div className="orb-glow" aria-hidden="true" />
              <div className="ball-mount" aria-hidden="true">
                <CrystalizedBall
                  preset="ember"
                  theme="dark"
                  size={0.72}
                  particleCount={particleBudget}
                  speed={1}
                  interactive
                  intro
                  paused={reducedMotion}
                  hoverStrength={0.7}
                />
              </div>
            </div>
          </section>

          <section
            className="landing-section"
            id="capabilities"
            aria-labelledby="capabilities-title"
            data-reveal
          >
            <div className="section-label">
              <h2 id="capabilities-title">What you can do</h2>
            </div>
            <div className="capability-grid">
              {CAPABILITIES.map((capability, index) => (
                <article
                  className="capability"
                  key={capability.title}
                  data-reveal
                  style={{ '--reveal-delay': `${index * 70}ms` } as CSSProperties}
                >
                  <div>
                    <h3>{capability.title}</h3>
                    <p>{capability.body}</p>
                  </div>
                  <Link href={capability.link}>
                    {capability.action}
                    <ArrowUpRight size={12} />
                  </Link>
                </article>
              ))}
            </div>
          </section>

          <section
            className="landing-section signal-section"
            id="signal"
            aria-labelledby="signal-title"
            data-reveal
          >
            <div className="section-label">
              <h2 id="signal-title">How it works</h2>
            </div>
            <div className="signal-layout">
              <div className="signal-copy">
                <h3 className="signal-heading">One conversation, with the context you added.</h3>
                <p className="signal-body">
                  Send a message, an image or a document. Emberline reads the file on the server, keeps the
                  conversation in order and returns an answer you can stop, edit or continue.
                </p>
                <div className="signal-notes">
                  <div>
                    <span>Chat</span>
                    <p>Streaming answers with stop, regenerate and edit.</p>
                  </div>
                  <div>
                    <span>Vision</span>
                    <p>Describe an uploaded image, or ask what changed in it.</p>
                  </div>
                  <div>
                    <span>Documents</span>
                    <p>Page-aware text from PDFs, DOCX and OCR, with page citations.</p>
                  </div>
                </div>
                <Link href="/chat" className="text-link mt-6">
                  Start a conversation
                  <ArrowRight size={13} />
                </Link>
              </div>
              <div className="signal-visual">
                <NeonGlyphs
                  colors={GLYPH_COLORS}
                  cellSize={24}
                  depth={7}
                  tilt={30}
                  turn={-8}
                  perspective={58}
                  sway={0.35}
                  speed={0.12}
                  density={0.13}
                  trails={0.2}
                  glow={0.55}
                  flicker={0.45}
                  scramble={0.3}
                  brightness={1.05}
                  fade={0.92}
                  aberration={0.35}
                  variation={3}
                  opacity={0.9}
                  mouseInteraction
                  burstOnClick
                  paused={reducedMotion}
                  intro
                />
              </div>
            </div>
          </section>

          <section className="landing-section" id="workspace" aria-labelledby="details-title" data-reveal>
            <div className="landing-ledger">
              <h2 className="ledger-title" id="details-title">
                Built to keep the work you have done.
              </h2>
              <div className="ledger-list">
                {DETAILS.map((row) => (
                  <div className="ledger-row" key={row.label} data-reveal>
                    <div>
                      <strong>{row.label}</strong>
                      {row.detail}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </section>

          <section className="cta-band" aria-label="Open the workspace">
            <p>Bring a question. Bring a document. See what comes back.</p>
            <div className="flex flex-wrap gap-3">
              <Link href="/chat" className="btn-primary">
                Open workspace
                <ArrowRight size={15} />
              </Link>
              <Link href="/images" className="btn-ghost">
                Try Image Studio
              </Link>
            </div>
          </section>
        </main>

        <footer className="landing-footer">
          <span className="flex items-center gap-2.5">
            <BrandMark size={18} />
            © {new Date().getFullYear()} {brand.name}. An independent AI workspace.
          </span>
          <nav aria-label="Footer navigation">
            <Link href="/chat">Workspace</Link>
            <Link href="/models">Model Hub</Link>
            <Link href="/images">Image Studio</Link>
            <Link href="/settings">Settings</Link>
            <Link href="/privacy">Privacy & notices</Link>
          </nav>
        </footer>
      </div>
    </div>
  );
}
