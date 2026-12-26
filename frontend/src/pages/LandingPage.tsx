import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ArrowRight,
  Cpu,
  Database,
  EyeOff,
  FileSearch,
  FileSpreadsheet,
  FileText,
  Fingerprint,
  Info,
  Landmark,
  Lock,
  Network,
  PhoneCall,
  ScrollText,
  Shield,
  ShieldCheck,
  UserCheck,
  WifiOff,
  X,
} from 'lucide-react';
import { LanguageToggle } from '../components/LanguageToggle';

interface LandingPageProps {
  onSignIn: () => void;
}

export const LandingPage: React.FC<LandingPageProps> = ({ onSignIn }) => {
  const { t } = useTranslation();
  const [aboutOpen, setAboutOpen] = useState(false);

  const guarantees = [
    { icon: WifiOff, title: t('landing.guarantees.loopback'), desc: t('landing.guarantees.loopbackDesc') },
    { icon: EyeOff, title: t('landing.guarantees.readonly'), desc: t('landing.guarantees.readonlyDesc') },
    { icon: Fingerprint, title: t('landing.guarantees.sha256'), desc: t('landing.guarantees.sha256Desc') },
    { icon: Lock, title: t('landing.guarantees.crypto'), desc: t('landing.guarantees.cryptoDesc') },
    { icon: ScrollText, title: t('landing.guarantees.audit'), desc: t('landing.guarantees.auditDesc') },
    { icon: ShieldCheck, title: t('landing.guarantees.rbac'), desc: t('landing.guarantees.rbacDesc') },
  ];

  const steps = [
    { num: '01', icon: FileSearch, title: t('landing.steps.s1Title'), desc: t('landing.steps.s1Desc') },
    { num: '02', icon: Database, title: t('landing.steps.s2Title'), desc: t('landing.steps.s2Desc') },
    { num: '03', icon: Network, title: t('landing.steps.s3Title'), desc: t('landing.steps.s3Desc') },
    { num: '04', icon: FileText, title: t('landing.steps.s4Title'), desc: t('landing.steps.s4Desc') },
  ];

  const recordTypes = [
    { icon: PhoneCall, title: t('landing.records.cdr'), desc: t('landing.records.cdrDesc') },
    { icon: Network, title: t('landing.records.ipdr'), desc: t('landing.records.ipdrDesc') },
    { icon: UserCheck, title: t('landing.records.caf'), desc: t('landing.records.cafDesc') },
    { icon: Landmark, title: t('landing.records.bank'), desc: t('landing.records.bankDesc') },
  ];

  return (
    <div className="flex min-h-screen flex-col bg-tnp-surface text-slate-900">
      {/* Top Bar */}
      <header className="bg-tnp-navy text-white shadow-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-tnp-gold/50 bg-tnp-gold/15 text-tnp-gold">
              <Shield className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-bold leading-tight">{t('appTitle')}</div>
              <div className="flex items-center gap-1.5 text-[11px] text-emerald-300">
                <WifiOff className="h-3 w-3" />
                <span>{t('offlineBadge')}</span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => setAboutOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-white/10"
            >
              <Info className="h-3.5 w-3.5" />
              {t('landing.aboutCta')}
            </button>
            <LanguageToggle dark />
            <button
              type="button"
              onClick={onSignIn}
              className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-gold px-4 py-1.5 text-xs font-bold text-tnp-navy shadow-sm transition hover:brightness-105"
            >
              <Lock className="h-3.5 w-3.5" />
              {t('landing.signInCta')}
            </button>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="bg-gradient-to-br from-tnp-navy via-tnp-slate to-[#0A192F] px-6 py-14 text-white">
        <div className="mx-auto max-w-4xl text-center">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-tnp-gold/40 bg-tnp-gold/10 px-3.5 py-1 text-[11px] font-medium text-tnp-gold">
            {t('landing.badge')}
          </span>
          <h1 className="mt-5 text-3xl font-bold tracking-tight sm:text-4xl">
            {t('landing.heroTitle')}
          </h1>
          <p className="mx-auto mt-4 max-w-2xl text-sm leading-relaxed text-slate-200 sm:text-base">
            {t('landing.heroDesc')}
          </p>
          <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
            <button
              type="button"
              onClick={onSignIn}
              className="inline-flex items-center gap-2 rounded-xl bg-tnp-gold px-7 py-3 text-sm font-bold text-tnp-navy shadow-lg transition hover:brightness-105"
            >
              <Lock className="h-4 w-4" />
              {t('landing.signInCta')}
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => setAboutOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl border border-white/25 bg-white/5 px-6 py-3 text-sm font-semibold text-white transition hover:bg-white/10"
            >
              <Info className="h-4 w-4" />
              {t('landing.aboutCta')}
            </button>
          </div>
        </div>
      </section>

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-10 px-6 py-10">
        {/* Security & Privacy Guarantees Strip */}
        <section>
          <h2 className="mb-4 text-sm font-bold uppercase tracking-wider text-tnp-navy">
            {t('landing.securityHeading')}
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {guarantees.map((g) => (
              <div
                key={g.title}
                className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-700">
                  <g.icon className="h-4 w-4" />
                </div>
                <div>
                  <h3 className="text-xs font-bold text-tnp-navy">{g.title}</h3>
                  <p className="mt-0.5 text-[11px] leading-relaxed text-slate-600">{g.desc}</p>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* 4-Step Workflow Overview */}
        <section>
          <h2 className="mb-4 text-sm font-bold uppercase tracking-wider text-tnp-navy">
            {t('landing.workflowHeading')}
          </h2>
          <div className="grid gap-4 md:grid-cols-4">
            {steps.map((s, idx) => (
              <div key={s.num} className="relative flex flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="mb-3 flex items-center justify-between">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-tnp-navy/10 text-tnp-navy">
                    <s.icon className="h-4 w-4" />
                  </div>
                  <span className="font-mono text-xs font-bold text-tnp-gold">{s.num}</span>
                </div>
                <h3 className="text-sm font-bold text-tnp-navy">{s.title}</h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-600">{s.desc}</p>
                {idx < steps.length - 1 && (
                  <ArrowRight className="absolute -right-2.5 top-1/2 hidden h-5 w-5 -translate-y-1/2 rounded-full border border-slate-200 bg-white p-0.5 text-tnp-navy/60 md:block" />
                )}
              </div>
            ))}
          </div>
        </section>

        {/* Supported Record Types */}
        <section>
          <h2 className="mb-4 text-sm font-bold uppercase tracking-wider text-tnp-navy">
            {t('landing.recordsHeading')}
          </h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {recordTypes.map((r) => (
              <div
                key={r.title}
                className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-tnp-accent">
                  <r.icon className="h-5 w-5" />
                </div>
                <div>
                  <div className="text-xs font-bold text-tnp-navy">{r.title}</div>
                  <div className="mt-0.5 text-[11px] text-slate-600">{r.desc}</div>
                </div>
              </div>
            ))}
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-200 bg-white px-6 py-4 text-center text-xs text-slate-500">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2">
          <span>{t('landing.footer')}</span>
          <span className="inline-flex items-center gap-1 font-mono text-[11px] text-slate-400">
            <FileSpreadsheet className="h-3 w-3" />
            v0.1.0 • 127.0.0.1
          </span>
        </div>
      </footer>

      {/* About Modal */}
      {aboutOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/65 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="about-modal-title"
        >
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded-2xl bg-white shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-2 bg-tnp-navy px-6 py-4 text-white">
              <div className="flex items-center gap-2">
                <Cpu className="h-5 w-5 text-tnp-gold" />
                <h2 id="about-modal-title" className="text-base font-bold">
                  {t('about.title')}
                </h2>
              </div>
              <div className="flex items-center gap-2">
                <LanguageToggle dark />
                <button
                  type="button"
                  onClick={() => setAboutOpen(false)}
                  aria-label={t('about.close')}
                  className="rounded-lg p-1 text-slate-200 hover:bg-white/10 hover:text-white"
                >
                  <X className="h-5 w-5" />
                </button>
              </div>
            </div>

            <div className="space-y-5 p-6 text-xs leading-relaxed text-slate-700">
              <div>
                <h3 className="text-sm font-bold text-tnp-navy">{t('about.llmHeading')}</h3>
                <p className="mt-1.5">{t('about.llmBody')}</p>
              </div>

              <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-amber-950">
                <h3 className="text-sm font-bold">{t('about.disclaimerHeading')}</h3>
                <ul className="mt-2 list-disc space-y-1.5 pl-4">
                  <li>{t('about.disclaimer1')}</li>
                  <li>{t('about.disclaimer2')}</li>
                  <li>{t('about.disclaimer3')}</li>
                </ul>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                <h3 className="mb-2 text-sm font-bold text-tnp-navy">{t('about.versionHeading')}</h3>
                <div className="grid gap-1.5 sm:grid-cols-2">
                  <div className="text-slate-500">{t('about.versionLabel')}</div>
                  <div className="font-mono font-semibold text-slate-900">v0.1.0</div>
                  <div className="text-slate-500">{t('about.editionLabel')}</div>
                  <div className="font-semibold text-slate-900">{t('about.editionValue')}</div>
                  <div className="text-slate-500">{t('about.languagesLabel')}</div>
                  <div className="font-semibold text-slate-900">{t('about.languagesValue')}</div>
                </div>
              </div>

              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setAboutOpen(false)}
                  className="rounded-lg bg-tnp-navy px-4 py-2 text-xs font-semibold text-white hover:bg-tnp-slate"
                >
                  {t('about.close')}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
