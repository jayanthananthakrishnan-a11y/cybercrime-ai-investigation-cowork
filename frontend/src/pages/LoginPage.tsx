import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ArrowLeft, Lock, Shield, ShieldAlert, WifiOff } from 'lucide-react';
import { api, ApiError, LoginResponse } from '../api/client';
import { LanguageToggle } from '../components/LanguageToggle';

interface LoginPageProps {
  onSuccess: (res: LoginResponse) => void;
  onBack?: () => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onSuccess, onBack }) => {
  const { t } = useTranslation();
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const res = await api.login(username.trim(), password);
      onSuccess(res);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) setError(t('login.invalid'));
        else if (err.status === 403) setError(t('login.disabled'));
        else setError(err.message);
      } else {
        setError(t('login.networkError'));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-gradient-to-br from-tnp-navy via-tnp-slate to-[#0A192F] text-white">
      <header className="flex items-center justify-between px-6 py-4">
        <div className="flex items-center gap-3">
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 px-3 py-1 text-xs font-medium text-white transition hover:bg-white/10"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              {t('landing.backToHome')}
            </button>
          )}
          <div className="flex items-center gap-2 rounded-full border border-emerald-400/30 bg-emerald-500/10 px-3 py-1 text-xs font-medium text-emerald-300">
            <WifiOff className="h-3.5 w-3.5" />
            <span>{t('offlineBadge')}</span>
          </div>
        </div>
        <LanguageToggle dark />
      </header>

      <main className="flex flex-1 items-center justify-center px-4 pb-12">
        <div className="w-full max-w-md overflow-hidden rounded-2xl border border-white/10 bg-white text-slate-900 shadow-2xl">
          <div className="bg-tnp-navy px-8 py-6 text-center text-white">
            <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-xl border border-tnp-gold/50 bg-tnp-gold/15 text-tnp-gold">
              <Shield className="h-7 w-7" />
            </div>
            <h1 className="text-lg font-bold tracking-tight">{t('appTitle')}</h1>
            <p className="mt-1 text-xs text-slate-300">{t('appSubtitle')}</p>
          </div>

          <div className="p-8">
            <h2 className="text-base font-semibold text-tnp-navy">{t('login.heading')}</h2>
            <p className="mt-1 text-xs text-slate-500">{t('login.subheading')}</p>

            <form onSubmit={handleSubmit} className="mt-5 space-y-4">
              <div>
                <label htmlFor="username" className="mb-1 block text-xs font-semibold text-slate-700">
                  {t('login.username')}
                </label>
                <input
                  id="username"
                  type="text"
                  autoComplete="username"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:border-tnp-accent focus:outline-none focus:ring-2 focus:ring-tnp-accent/20"
                />
              </div>

              <div>
                <label htmlFor="password" className="mb-1 block text-xs font-semibold text-slate-700">
                  {t('login.password')}
                </label>
                <input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:border-tnp-accent focus:outline-none focus:ring-2 focus:ring-tnp-accent/20"
                />
              </div>

              {error && (
                <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-700">
                  <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              <button
                type="submit"
                disabled={busy}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-tnp-navy px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-tnp-slate disabled:opacity-60"
              >
                <Lock className="h-4 w-4" />
                {busy ? t('login.signingIn') : t('login.submit')}
              </button>
            </form>
          </div>
        </div>
      </main>
    </div>
  );
};
