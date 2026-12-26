import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Cpu,
  Download,
  KeyRound,
  RefreshCw,
  ScrollText,
  ShieldCheck,
  UserPlus,
  Users,
} from 'lucide-react';
import { api, AuditLogPage, ModelReleaseItem, UserRole, UserSummary } from '../api/client';

type AdminTab = 'users' | 'audit' | 'models';

export const AdminDashboard: React.FC<{ currentUser: UserSummary }> = ({ currentUser }) => {
  const { t } = useTranslation();
  const [tab, setTab] = useState<AdminTab>('users');

  return (
    <div className="mx-auto max-w-7xl space-y-5 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs font-medium text-amber-900">
        <span>{t('admin.rbacNote')}</span>
        <button
          type="button"
          onClick={() => api.exportAnonymizedDataset()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-tnp-slate"
        >
          <Download className="h-3.5 w-3.5" />
          Export Anonymized Research Dataset (FR-15.6)
        </button>
      </div>

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        <button
          type="button"
          onClick={() => setTab('users')}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
            tab === 'users'
              ? 'bg-tnp-navy text-white shadow-sm'
              : 'bg-white text-slate-700 hover:bg-slate-100'
          }`}
        >
          <Users className="h-4 w-4" />
          {t('nav.users')}
        </button>
        <button
          type="button"
          onClick={() => setTab('audit')}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
            tab === 'audit'
              ? 'bg-tnp-navy text-white shadow-sm'
              : 'bg-white text-slate-700 hover:bg-slate-100'
          }`}
        >
          <ScrollText className="h-4 w-4" />
          {t('nav.audit')}
        </button>
        <button
          type="button"
          onClick={() => setTab('models')}
          className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-medium transition ${
            tab === 'models'
              ? 'bg-tnp-navy text-white shadow-sm'
              : 'bg-white text-slate-700 hover:bg-slate-100'
          }`}
        >
          <Cpu className="h-4 w-4" />
          {t('nav.models')}
        </button>
      </div>

      {tab === 'users' && <UsersPanel currentUserId={currentUser.id} />}
      {tab === 'audit' && <AuditPanel />}
      {tab === 'models' && <ModelsPanel />}
    </div>
  );
};

const UsersPanel: React.FC<{ currentUserId: string }> = ({ currentUserId }) => {
  const { t } = useTranslation();
  const [users, setUsers] = useState<UserSummary[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [form, setForm] = useState({
    username: '',
    full_name: '',
    badge_no: '',
    role: 'IO' as UserRole,
    password: '',
    inactivity_timeout_min: 30,
  });

  const load = async () => {
    try {
      setUsers(await api.listUsers());
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to load users');
    }
  };

  useEffect(() => {
    load();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr('');
    setMsg('');
    try {
      await api.createUser({
        ...form,
        badge_no: form.badge_no.trim() || null,
      });
      setMsg(t('admin.createdOk'));
      setForm({ username: '', full_name: '', badge_no: '', role: 'IO', password: '', inactivity_timeout_min: 30 });
      setShowCreate(false);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Failed to create user');
    }
  };

  const toggleActive = async (u: UserSummary) => {
    setErr('');
    try {
      await api.updateUser(u.id, { is_active: !u.is_active });
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Update failed');
    }
  };

  const resetPwd = async (u: UserSummary) => {
    const newPwd = window.prompt(t('admin.newPwdPrompt'));
    if (!newPwd) return;
    setErr('');
    try {
      await api.resetUserPassword(u.id, newPwd);
      setMsg(`Password reset for ${u.username}.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Password reset failed');
    }
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-bold text-tnp-navy">{t('admin.usersTitle')}</h2>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-3.5 py-2 text-xs font-semibold text-white hover:bg-tnp-slate"
        >
          <UserPlus className="h-4 w-4" />
          {t('admin.createUser')}
        </button>
      </div>

      {msg && <div className="mb-3 rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-800">{msg}</div>}
      {err && <div className="mb-3 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">{err}</div>}

      {showCreate && (
        <form onSubmit={handleCreate} className="mb-5 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 md:grid-cols-3">
          <input
            placeholder={t('admin.username')}
            required
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          />
          <input
            placeholder={t('admin.fullName')}
            required
            value={form.full_name}
            onChange={(e) => setForm({ ...form, full_name: e.target.value })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          />
          <input
            placeholder={t('admin.badgeNo')}
            value={form.badge_no}
            onChange={(e) => setForm({ ...form, badge_no: e.target.value })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          />
          <select
            value={form.role}
            onChange={(e) => setForm({ ...form, role: e.target.value as UserRole })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          >
            <option value="IO">{t('roles.IO')}</option>
            <option value="ADMIN">{t('roles.ADMIN')}</option>
          </select>
          <input
            type="password"
            placeholder={t('admin.password')}
            minLength={8}
            required
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          />
          <input
            type="number"
            min={1}
            max={240}
            title={t('admin.timeoutMin')}
            value={form.inactivity_timeout_min}
            onChange={(e) => setForm({ ...form, inactivity_timeout_min: Number(e.target.value) })}
            className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
          />
          <div className="flex gap-2 md:col-span-3">
            <button type="submit" className="rounded-lg bg-tnp-accent px-4 py-2 text-xs font-semibold text-white">
              {t('common.save')}
            </button>
            <button
              type="button"
              onClick={() => setShowCreate(false)}
              className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-xs font-medium text-slate-700"
            >
              {t('common.cancel')}
            </button>
          </div>
        </form>
      )}

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 text-slate-500">
              <th className="px-3 py-2 font-semibold">{t('admin.username')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.fullName')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.badgeNo')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.role')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.timeoutMin')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.status')}</th>
              <th className="px-3 py-2 text-right font-semibold">{t('admin.actions')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {users.map((u) => (
              <tr key={u.id} className="hover:bg-slate-50">
                <td className="px-3 py-2.5 font-medium text-slate-900">{u.username}</td>
                <td className="px-3 py-2.5 text-slate-700">{u.full_name}</td>
                <td className="px-3 py-2.5 text-slate-500">{u.badge_no || '—'}</td>
                <td className="px-3 py-2.5">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      u.role === 'ADMIN' ? 'bg-purple-100 text-purple-800' : 'bg-blue-100 text-blue-800'
                    }`}
                  >
                    {t(`roles.${u.role}`)}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-slate-600">{u.inactivity_timeout_min} min</td>
                <td className="px-3 py-2.5">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      u.is_active ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-200 text-slate-600'
                    }`}
                  >
                    {u.is_active ? t('admin.active') : t('admin.disabled')}
                  </span>
                </td>
                <td className="px-3 py-2.5 text-right">
                  <div className="inline-flex gap-2">
                    <button
                      type="button"
                      onClick={() => resetPwd(u)}
                      className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                    >
                      <KeyRound className="h-3 w-3" />
                      {t('admin.resetPwd')}
                    </button>
                    {u.id !== currentUserId && (
                      <button
                        type="button"
                        onClick={() => toggleActive(u)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100"
                      >
                        {u.is_active ? t('admin.disable') : t('admin.enable')}
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

const AuditPanel: React.FC = () => {
  const { t } = useTranslation();
  const [data, setData] = useState<AuditLogPage | null>(null);
  const [page, setPage] = useState(1);
  const [eventType, setEventType] = useState('');
  const [username, setUsername] = useState('');
  const pageSize = 25;

  const load = async (targetPage = page) => {
    const res = await api.listAudit({
      page: targetPage,
      page_size: pageSize,
      event_type: eventType.trim() || undefined,
      username: username.trim() || undefined,
    });
    setData(res);
  };

  useEffect(() => {
    load(page);
  }, [page]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / pageSize)) : 1;

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-base font-bold text-tnp-navy">{t('admin.auditTitle')}</h2>
          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
            <ShieldCheck className="h-3.5 w-3.5" />
            {t('admin.appendOnlyBadge')}
          </span>
        </div>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => api.exportAudit('csv', { event_type: eventType || undefined, username: username || undefined })}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" />
            {t('admin.exportCsv')}
          </button>
          <button
            type="button"
            onClick={() => api.exportAudit('json', { event_type: eventType || undefined, username: username || undefined })}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" />
            {t('admin.exportJson')}
          </button>
        </div>
      </div>

      <div className="mb-4 flex flex-wrap gap-2">
        <input
          placeholder={t('admin.filterEvent')}
          value={eventType}
          onChange={(e) => setEventType(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
        <input
          placeholder={t('admin.filterUser')}
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
        />
        <button
          type="button"
          onClick={() => {
            setPage(1);
            load(1);
          }}
          className="rounded-lg bg-tnp-navy px-3 py-1.5 text-xs font-semibold text-white"
        >
          {t('admin.applyFilter')}
        </button>
        <button
          type="button"
          onClick={() => load(page)}
          className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          {t('common.refresh')}
        </button>
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 text-slate-500">
              <th className="px-3 py-2 font-semibold">{t('admin.colTime')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colEvent')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colUser')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colRole')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colComputer')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colModel')}</th>
              <th className="px-3 py-2 font-semibold">{t('admin.colDetails')}</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data && data.items.length > 0 ? (
              data.items.map((row) => (
                <tr key={row.id} className="hover:bg-slate-50">
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-[11px] text-slate-600">
                    {new Date(row.created_at).toISOString().replace('T', ' ').slice(0, 19)}
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 font-semibold text-tnp-navy">{row.event_type}</td>
                  <td className="px-3 py-2 text-slate-700">{row.username || '—'}</td>
                  <td className="px-3 py-2 text-slate-600">{row.role || '—'}</td>
                  <td className="px-3 py-2 text-slate-500">{row.computer_name}</td>
                  <td className="px-3 py-2 font-mono text-[11px] text-slate-500">{row.model_version || '—'}</td>
                  <td className="max-w-xs truncate px-3 py-2 font-mono text-[11px] text-slate-500">
                    {JSON.stringify(row.details_json)}
                  </td>
                </tr>
              ))
            ) : (
              <tr>
                <td colSpan={7} className="px-3 py-8 text-center text-slate-500">
                  {t('admin.noRecords')}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex items-center justify-between text-xs text-slate-600">
        <span>{t('common.pageOf', { page, total: totalPages })}</span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={page <= 1}
            onClick={() => setPage((p) => p - 1)}
            className="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          >
            {t('common.prev')}
          </button>
          <button
            type="button"
            disabled={page >= totalPages}
            onClick={() => setPage((p) => p + 1)}
            className="rounded border border-slate-300 px-3 py-1 disabled:opacity-40"
          >
            {t('common.next')}
          </button>
        </div>
      </div>
    </div>
  );
};

const ModelsPanel: React.FC = () => {
  const { t } = useTranslation();
  const [models, setModels] = useState<ModelReleaseItem[]>([]);

  useEffect(() => {
    api.listModels().then(setModels).catch(() => setModels([]));
  }, []);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h2 className="text-base font-bold text-tnp-navy">{t('admin.modelsTitle')}</h2>
      <p className="mt-1 text-xs text-slate-600">{t('admin.modelNote')}</p>
      <div className="mt-4 grid gap-3">
        {models.map((m) => (
          <div key={m.id} className="rounded-lg border border-slate-200 bg-slate-50 p-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-sm font-bold text-tnp-navy">{m.name}</span>
              <span className="rounded-full bg-slate-200 px-2.5 py-0.5 font-semibold text-slate-700">
                {m.status}
              </span>
            </div>
            <div className="mt-2 grid gap-1 text-slate-600 sm:grid-cols-2">
              <div>Tag: <code className="font-mono">{m.ollama_tag}</code></div>
              <div>License: {m.license}</div>
              <div>Quantization: {m.quantization}</div>
              <div>SHA-256: <code className="font-mono">{m.sha256_hash || 'Pending install'}</code></div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
