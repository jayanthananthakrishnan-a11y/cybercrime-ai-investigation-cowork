import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Lock, LogOut, Shield, WifiOff } from 'lucide-react';
import { api, ApiError, getStoredToken, LoginResponse, setStoredToken, UserSummary } from './api/client';
import { LanguageToggle } from './components/LanguageToggle';
import { LockScreen } from './components/LockScreen';
import { AdminDashboard } from './pages/AdminDashboard';
import { IoWorkspacePage } from './pages/IoWorkspacePage';
import { LandingPage } from './pages/LandingPage';
import { LoginPage } from './pages/LoginPage';

export default function App() {
  const { t } = useTranslation();
  const [user, setUser] = useState<UserSummary | null>(null);
  const [isLocked, setIsLocked] = useState(false);
  const [booting, setBooting] = useState(true);
  const [showLogin, setShowLogin] = useState(false);
  const lastActivityRef = useRef<number>(Date.now());
  const lastHeartbeatRef = useRef<number>(0);

  const handleLogout = useCallback(async () => {
    try {
      if (getStoredToken()) {
        await api.logout();
      }
    } catch {
      // session may already be expired
    }
    setStoredToken(null);
    setUser(null);
    setIsLocked(false);
    setShowLogin(false);
  }, []);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setBooting(false);
      return;
    }
    api
      .me()
      .then((res) => {
        setUser(res.user);
        setIsLocked(res.is_locked);
      })
      .catch(() => {
        setStoredToken(null);
      })
      .finally(() => setBooting(false));
  }, []);

  // App-level inactivity lock monitor (FR-1.4)
  useEffect(() => {
    if (!user || isLocked) return;

    const timeoutMs = user.inactivity_timeout_min * 60 * 1000;
    lastActivityRef.current = Date.now();

    const onActivity = () => {
      const now = Date.now();
      lastActivityRef.current = now;
      // Throttle backend heartbeat to at most once every 60 seconds
      if (now - lastHeartbeatRef.current > 60_000) {
        lastHeartbeatRef.current = now;
        api.heartbeat().catch((err) => {
          if (err instanceof ApiError && err.status === 423) {
            setIsLocked(true);
          }
        });
      }
    };

    const events = ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart'];
    events.forEach((ev) => window.addEventListener(ev, onActivity, { passive: true }));

    const timer = window.setInterval(() => {
      if (Date.now() - lastActivityRef.current >= timeoutMs) {
        setIsLocked(true);
        api.lock().catch(() => {});
      }
    }, 10_000);

    return () => {
      events.forEach((ev) => window.removeEventListener(ev, onActivity));
      window.clearInterval(timer);
    };
  }, [user, isLocked]);

  const handleLoginSuccess = (res: LoginResponse) => {
    setStoredToken(res.access_token);
    setUser(res.user);
    setIsLocked(res.is_locked);
    lastActivityRef.current = Date.now();
    lastHeartbeatRef.current = Date.now();
  };

  const handleManualLock = async () => {
    setIsLocked(true);
    try {
      await api.lock();
    } catch {
      // ignore if already locked
    }
  };

  if (booting) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-tnp-navy text-sm text-white">
        Loading…
      </div>
    );
  }

  if (!user) {
    if (!showLogin) {
      return <LandingPage onSignIn={() => setShowLogin(true)} />;
    }
    return <LoginPage onSuccess={handleLoginSuccess} onBack={() => setShowLogin(false)} />;
  }

  return (
    <div className="flex min-h-screen flex-col bg-tnp-surface">
      <header className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-3 bg-tnp-navy px-5 py-3 text-white shadow-md">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-tnp-gold/50 bg-tnp-gold/15 text-tnp-gold">
            <Shield className="h-5 w-5" />
          </div>
          <div>
            <div className="text-sm font-bold leading-tight">{t('appTitle')}</div>
            <div className="flex items-center gap-2 text-[11px] text-slate-300">
              <span>{t(`roles.${user.role}`)}</span>
              <span>•</span>
              <span className="inline-flex items-center gap-1 text-emerald-300">
                <WifiOff className="h-3 w-3" />
                {t('offlineBadge')}
              </span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <span className="hidden text-[11px] text-slate-300 sm:inline">
            {t('nav.timeoutHint', { min: user.inactivity_timeout_min })}
          </span>
          <LanguageToggle dark />
          <button
            type="button"
            onClick={handleManualLock}
            className="inline-flex items-center gap-1.5 rounded-lg border border-white/20 px-3 py-1.5 text-xs font-medium text-white hover:bg-white/10"
          >
            <Lock className="h-3.5 w-3.5" />
            {t('nav.lockNow')}
          </button>
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-1.5 rounded-lg bg-red-600/90 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-600"
          >
            <LogOut className="h-3.5 w-3.5" />
            {t('nav.signOut')}
          </button>
        </div>
      </header>

      <main className="flex-1">
        {user.role === 'ADMIN' ? (
          <AdminDashboard currentUser={user} />
        ) : (
          <IoWorkspacePage user={user} />
        )}
      </main>

      {isLocked && (
        <LockScreen
          user={user}
          onUnlocked={() => {
            setIsLocked(false);
            lastActivityRef.current = Date.now();
          }}
          onLogout={handleLogout}
        />
      )}
    </div>
  );
}
