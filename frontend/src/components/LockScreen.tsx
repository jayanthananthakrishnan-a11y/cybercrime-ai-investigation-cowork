import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Lock, LogOut, ShieldAlert } from 'lucide-react';
import { api, ApiError, UserSummary } from '../api/client';

interface LockScreenProps {
  user: UserSummary;
  onUnlocked: () => void;
  onLogout: () => void;
}

export const LockScreen: React.FC<LockScreenProps> = ({ user, onUnlocked, onLogout }) => {
  const { t } = useTranslation();
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      await api.unlock(password);
      setPassword('');
      onUnlocked();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setError(t('lock.wrongPassword'));
      } else {
        setError(err instanceof Error ? err.message : t('lock.wrongPassword'));
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-tnp-navy/95 px-4 backdrop-blur-md">
      <div className="w-full max-w-md rounded-2xl border border-white/15 bg-white p-8 shadow-2xl">
        <div className="mb-5 flex flex-col items-center text-center">
          <div className="mb-3 flex h-14 w-14 items-center justify-center rounded-full bg-amber-100 text-amber-700">
            <Lock className="h-7 w-7" />
          </div>
          <h2 className="text-xl font-bold text-tnp-navy">{t('lock.title')}</h2>
          <p className="mt-1 text-sm text-slate-600">{t('lock.subtitle')}</p>
          <div className="mt-3 rounded-full bg-slate-100 px-3 py-1 text-xs font-medium text-slate-700">
            {user.full_name} ({user.username}) • {t(`roles.${user.role}`)}
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="mb-1 block text-sm font-medium text-slate-700" htmlFor="unlock-pwd">
              {t('lock.password')}
            </label>
            <input
              id="unlock-pwd"
              type="password"
              required
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm focus:border-tnp-accent focus:outline-none focus:ring-2 focus:ring-tnp-accent/20"
            />
          </div>

          {error && (
            <div className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
              <ShieldAlert className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={busy || !password}
            className="w-full rounded-lg bg-tnp-navy px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-tnp-slate disabled:opacity-50"
          >
            {busy ? t('lock.unlocking') : t('lock.unlock')}
          </button>

          <button
            type="button"
            onClick={onLogout}
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-4 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            <LogOut className="h-3.5 w-3.5" />
            {t('lock.signOut')}
          </button>
        </form>
      </div>
    </div>
  );
};
