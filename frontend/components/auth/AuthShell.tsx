import type { ReactNode } from 'react';
import Link from 'next/link';
import { BrandMark } from '@/components/shared/BrandMark';
import { brand } from '@/lib/brand';

function EmberArt() {
  return (
    <div className="auth-art" aria-hidden="true">
      <svg viewBox="0 0 400 400" fill="none">
        <defs>
          <radialGradient id="ember-core" cx="0.5" cy="0.45" r="0.62">
            <stop offset="0%" stopColor="#ffd2a6" />
            <stop offset="22%" stopColor="#ff7a4d" />
            <stop offset="52%" stopColor="#c7331f" />
            <stop offset="82%" stopColor="#4b130c" />
            <stop offset="100%" stopColor="#160807" />
          </radialGradient>
          <linearGradient id="ember-ring" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#ff8a5f" stopOpacity="0.85" />
            <stop offset="100%" stopColor="#d08a52" stopOpacity="0.1" />
          </linearGradient>
        </defs>
        <line className="axis" x1="0" y1="200" x2="400" y2="200" />
        <line className="axis" x1="200" y1="0" x2="200" y2="400" />
        <line className="axis" x1="52" y1="52" x2="348" y2="348" />
        <line className="axis" x1="348" y1="52" x2="52" y2="348" />
        <circle className="ring" cx="200" cy="200" r="168" />
        <circle className="ring" cx="200" cy="200" r="132" />
        <circle className="ring" cx="200" cy="200" r="96" />
        <circle className="ring-hot" cx="200" cy="200" r="168" />
        <circle className="ring-hot" cx="200" cy="200" r="112" style={{ animationDuration: '31s', animationDirection: 'reverse' }} />
        <circle cx="200" cy="200" r="58" fill="url(#ember-ring)" opacity="0.22" />
        <circle className="ember" cx="200" cy="200" r="42" />
        <circle cx="200" cy="200" r="42" stroke="#ffb693" strokeOpacity="0.45" strokeWidth="0.8" />
        <path d="M200 32v34M200 334v34M32 200h34M334 200h34" stroke="#d08a52" strokeOpacity="0.5" strokeWidth="0.8" />
        <circle className="spark" cx="312" cy="118" r="2.4" />
        <circle className="spark" cx="92" cy="274" r="1.8" />
        <circle className="spark" cx="262" cy="330" r="1.4" />
        <text x="200" y="390" textAnchor="middle" fill="rgba(222,219,212,0.34)" fontSize="7" letterSpacing="3">
          EMBERLINE · FIELD 001
        </text>
      </svg>
    </div>
  );
}

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="auth-shell">
      <section className="auth-showcase" aria-label={`${brand.name} introduction`}>
        <Link href="/" className="auth-brand" aria-label={`${brand.name} home`}>
          <BrandMark size={26} />
          <span>{brand.name}</span>
          <small>Forge workspace</small>
        </Link>

        <div className="auth-copy">
          <span className="auth-eyebrow">Private AI workspace</span>
          <h1>
            A quieter place
            <br />
            to think <em>in depth.</em>
          </h1>
          <p>
            Emberline brings conversation, documents, reusable prompts, controlled
            workflows and your own evaluated models into one considered workspace.
          </p>
        </div>

        <div className="auth-ledger" aria-hidden="true">
          <div>
            <strong>Workspace</strong>
            Projects, knowledge and memory
          </div>
          <div>
            <strong>Studio</strong>
            Prompts, workflows, image, audio
          </div>
          <div>
            <strong>Forge</strong>
            Datasets, evaluation, lineage
          </div>
        </div>

        <EmberArt />
        <p className="auth-mobile-note">A private AI workspace for deep work.</p>
      </section>

      <section className="auth-form-side">
        <div className="auth-panel">{children}</div>
      </section>
    </div>
  );
}
