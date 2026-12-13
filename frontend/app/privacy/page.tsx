import Link from 'next/link';
import { brand } from '@/lib/brand';

export const metadata = { title: 'Privacy and third-party notices' };

export default function PrivacyPage() {
  return (
    <main className="mx-auto w-full max-w-2xl px-5 py-16">
      <Link href="/" className="eyebrow hover:text-[var(--ink)]">
        ← {brand.name}
      </Link>
      <h1 className="display mt-6 text-4xl md:text-5xl">Privacy & notices</h1>
      <p className="mt-4 text-sm leading-relaxed text-[var(--muted)]">
        This page explains what leaves your browser, which providers process it, and how the local guest
        mode works. It is a product notice, not a substitute for each provider&apos;s legal terms.
      </p>

      <section className="mt-10 space-y-4 text-sm leading-relaxed text-[var(--muted)]">
        <h2 className="font-display text-xl text-[var(--ink)]">What is sent</h2>
        <p>
          When you send a chat message, the message text, the recent conversation context you selected,
          and any attached image are sent to this application&apos;s backend over HTTPS. The backend
          forwards them to the model provider configured by the operator.
        </p>
        <p>
          Uploaded documents are processed by the backend. Text extraction and OCR run on the server.
          Temporary files are held in memory for the request and are not written to disk.
        </p>

        <h2 className="font-display text-xl text-[var(--ink)]">Free-tier provider data use</h2>
        <p>
          Free tiers can differ from paid tiers. Google&apos;s Gemini API free tier, for example, may use
          submitted content to improve its products, and human reviewers may read it. Do not submit
          confidential material to a free tier unless you accept the provider&apos;s current terms. Check
          the provider&apos;s documentation for the exact policy that applies to your account.
        </p>
        <p>
          Cloudflare Workers AI states zero data retention for the Flux image model. Groq&apos;s policies
          apply when the optional Groq provider is enabled.
        </p>

        <h2 className="font-display text-xl text-[var(--ink)]">What is stored</h2>
        <p>
          With an account, conversations, messages and generated-image records are stored in Supabase and
          protected by Row Level Security. Without an account, guest conversations and the last few
          generated images stay in your browser&apos;s local storage. Clearing site data removes them.
        </p>

        <h2 className="font-display text-xl text-[var(--ink)]">Secrets</h2>
        <p>
          Provider API keys are backend environment variables. They are never sent to the browser and do
          not appear in settings or API responses.
        </p>

        <h2 className="font-display text-xl text-[var(--ink)]">Third-party notices</h2>
        <p>
          CrystalizedBall, DitherVeil and GlassSurface come from React Bits by DavidHDev, licensed under
          the MIT licence plus the Commons Clause. Their copyright and licence notice is preserved in
          this project. They are integrated as parts of this application and are not sold or distributed
          as standalone components.
        </p>
        <p>
          Icons come from Lucide (ISC licence). Markdown rendering uses react-markdown and remark-gfm.
          Syntax highlighting uses react-syntax-highlighter and Prism. WebGL rendering uses OGL. The full
          notice is in <code className="inline-code">docs/THIRD_PARTY_NOTICES.md</code>.
        </p>

        <h2 className="font-display text-xl text-[var(--ink)]">Contact</h2>
        <p>Questions about this deployment go to the operator of this instance.</p>
      </section>

      <Link href="/chat" className="btn-primary mt-10">
        Back to the workspace
      </Link>
    </main>
  );
}
