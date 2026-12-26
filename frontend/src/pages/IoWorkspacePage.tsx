import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  AlertTriangle,
  ArrowLeft,
  Database,
  FolderOpen,
  FolderPlus,
  FolderSearch,
  Play,
  Plus,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import {
  api,
  AnalysisSnapshotResponse,
  CaseFileItem,
  CaseSummaryItem,
  ImportSummaryResponse,
  PaginatedRecordsResponse,
  RecordType,
  RejectionItemOut,
  ScanSummaryResponse,
  UserSummary,
} from '../api/client';
import { AnalysisView } from '../components/AnalysisView';
import { ChatView } from '../components/ChatView';
import { DocumentsView } from '../components/DocumentsView';

declare global {
  interface Window {
    tnpDesktop?: {
      isElectron: boolean;
      selectFolder: () => Promise<string | null>;
    };
  }
}

const STATUS_BADGE: Record<string, string> = {
  READY: 'bg-emerald-100 text-emerald-800',
  NEEDS_OCR: 'bg-amber-100 text-amber-800',
  UNSUPPORTED: 'bg-slate-200 text-slate-700',
  FAILED: 'bg-red-100 text-red-800',
  SKIPPED_SYMLINK: 'bg-purple-100 text-purple-800',
  HASH_MISMATCH: 'bg-red-600 text-white',
  MISSING: 'bg-rose-100 text-rose-800',
  PARSED: 'bg-blue-100 text-blue-800',
  PARSING: 'bg-indigo-100 text-indigo-800',
};

function formatBytes(bytes: number | null): string {
  if (bytes === null || bytes === undefined) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

type RecordTab = 'CDR' | 'IPDR' | 'CAF' | 'BANK';

export const IoWorkspacePage: React.FC<{ user: UserSummary }> = ({ user }) => {
  const { i18n } = useTranslation();
  const isTa = i18n.language === 'ta';

  const [cases, setCases] = useState<CaseSummaryItem[]>([]);
  const [selectedCase, setSelectedCase] = useState<CaseSummaryItem | null>(null);
  const [files, setFiles] = useState<CaseFileItem[]>([]);
  const [scanResult, setScanResult] = useState<ScanSummaryResponse | null>(null);
  const [importSummary, setImportSummary] = useState<ImportSummaryResponse | null>(null);
  const [rejections, setRejections] = useState<RejectionItemOut[]>([]);
  const [recordTab, setRecordTab] = useState<RecordTab>('CDR');
  const [recordsPage, setRecordsPage] = useState<PaginatedRecordsResponse | null>(null);
  const [recordSearch, setRecordSearch] = useState('');
  const [showRejections, setShowRejections] = useState(false);
  const [caseViewTab, setCaseViewTab] = useState<'files' | 'analysis' | 'chat' | 'docs'>('files');
  const [analysisSnap, setAnalysisSnap] = useState<AnalysisSnapshotResponse | null>(null);

  const [showCreate, setShowCreate] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [assignPath, setAssignPath] = useState('');

  const [form, setForm] = useState({
    crime_number: '',
    incident_date: '',
    station: '',
    district: '',
    description: '',
    evidence_folder_path: '',
  });

  const loadCases = async () => {
    try {
      const list = await api.listCases();
      setCases(list);
      if (selectedCase) {
        const updated = list.find((c) => c.id === selectedCase.id) || null;
        setSelectedCase(updated);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load cases');
    }
  };

  useEffect(() => {
    loadCases();
  }, []);

  const refreshCaseArtifacts = async (caseId: string, activeTab: RecordTab = recordTab, search = recordSearch) => {
    const [summary, rejs, recs] = await Promise.all([
      api.getImportSummary(caseId),
      api.listRejections(caseId),
      api.queryRecords(caseId, activeTab, 1, 20, search),
    ]);
    setImportSummary(summary);
    setFiles(summary.files);
    setRejections(rejs);
    setRecordsPage(recs);
  };

  const openCase = async (c: CaseSummaryItem) => {
    setSelectedCase(c);
    setScanResult(null);
    setError('');
    setNotice('');
    setAssignPath('');
    setShowRejections(false);
    setRecordSearch('');
    setCaseViewTab('files');
    setAnalysisSnap(null);
    try {
      await refreshCaseArtifacts(c.id, 'CDR', '');
      setRecordTab('CDR');
      api.getLatestAnalysis(c.id).then(setAnalysisSnap).catch(() => setAnalysisSnap(null));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load case files');
    }
  };

  const pickFolder = async (onPick: (folder: string) => void) => {
    if (window.tnpDesktop?.selectFolder) {
      const picked = await window.tnpDesktop.selectFolder();
      if (picked) onPick(picked);
    }
  };

  const handleCreateCase = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const created = await api.createCase({
        crime_number: form.crime_number.trim(),
        incident_date: form.incident_date || null,
        station: form.station.trim(),
        district: form.district.trim(),
        description: form.description.trim() || null,
        evidence_folder_path: form.evidence_folder_path.trim() || null,
      });
      setForm({ crime_number: '', incident_date: '', station: '', district: '', description: '', evidence_folder_path: '' });
      setShowCreate(false);
      await loadCases();
      await openCase(created);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to create case');
    } finally {
      setBusy(false);
    }
  };

  const handleAssignFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCase || !assignPath.trim()) return;
    setError('');
    setBusy(true);
    try {
      const updated = await api.assignFolder(selectedCase.id, assignPath.trim());
      setSelectedCase(updated);
      setAssignPath('');
      await loadCases();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to assign folder');
    } finally {
      setBusy(false);
    }
  };

  const runScan = async (mode: 'SCAN' | 'VERIFY') => {
    if (!selectedCase) return;
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const res =
        mode === 'VERIFY'
          ? await api.verifyCaseIntegrity(selectedCase.id)
          : await api.scanCase(selectedCase.id);
      setScanResult(res);
      await refreshCaseArtifacts(selectedCase.id);
      await loadCases();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Scan failed');
    } finally {
      setBusy(false);
    }
  };

  const runParseAll = async () => {
    if (!selectedCase) return;
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const job = await api.parseCaseFiles(selectedCase.id);
      setNotice(
        isTa
          ? `பகுப்பாய்வு முடிந்தது (${job.status}): ${job.rows_parsed} வரிகள் சேர்க்கப்பட்டன, ${job.rows_rejected} நிராகரிக்கப்பட்டன (${job.duration_ms} ms).`
          : `Parse job ${job.status}: ${job.rows_parsed.toLocaleString()} rows parsed, ${job.rows_rejected.toLocaleString()} rejected in ${job.duration_ms} ms.`
      );
      await refreshCaseArtifacts(selectedCase.id);
      await loadCases();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Parse failed');
    } finally {
      setBusy(false);
    }
  };

  const runParseSingle = async (fileId: string) => {
    if (!selectedCase) return;
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const job = await api.parseSingleFile(selectedCase.id, fileId);
      setNotice(
        isTa
          ? `கோப்புப் பகுப்பாய்வு ${job.status}: ${job.rows_parsed} வரிகள் சேர்க்கப்பட்டன (${job.duration_ms} ms).`
          : `File parse ${job.status}: ${job.rows_parsed.toLocaleString()} rows parsed, ${job.rows_rejected.toLocaleString()} rejected (${job.duration_ms} ms).`
      );
      await refreshCaseArtifacts(selectedCase.id);
      await loadCases();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'File parse failed');
    } finally {
      setBusy(false);
    }
  };

  const handleOverride = async (fileId: string, recordType: RecordType) => {
    if (!selectedCase) return;
    setError('');
    try {
      const updated = await api.overrideFileType(selectedCase.id, fileId, recordType);
      setFiles((prev) => prev.map((f) => (f.id === fileId ? updated : f)));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Override failed');
    }
  };

  const switchRecordTab = async (tab: RecordTab) => {
    setRecordTab(tab);
    if (!selectedCase) return;
    try {
      setRecordsPage(await api.queryRecords(selectedCase.id, tab, 1, 20, recordSearch));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Query failed');
    }
  };

  const searchRecords = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCase) return;
    try {
      setRecordsPage(await api.queryRecords(selectedCase.id, recordTab, 1, 20, recordSearch));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Search failed');
    }
  };

  if (selectedCase) {
    const canParseAny = files.some((f) => f.status === 'READY' || f.status === 'PARSED' || f.status === 'FAILED');
    return (
      <div className="mx-auto max-w-7xl space-y-5 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => {
              setSelectedCase(null);
              setScanResult(null);
              setImportSummary(null);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <ArrowLeft className="h-4 w-4" />
            {isTa ? 'வழக்குப் பட்டியலுக்குத் திரும்பு' : 'Back to Cases'}
          </button>
          <div className="flex flex-wrap items-center gap-2">
            {selectedCase.evidence_folder_path && (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => runScan('SCAN')}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-3.5 py-2 text-xs font-semibold text-white hover:bg-tnp-slate disabled:opacity-50"
                >
                  <FolderSearch className="h-4 w-4" />
                  {isTa ? 'கோப்புறையை ஸ்கேன் செய்' : 'Scan Folder'}
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => runScan('VERIFY')}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-tnp-navy bg-white px-3.5 py-2 text-xs font-semibold text-tnp-navy hover:bg-slate-50 disabled:opacity-50"
                >
                  <ShieldCheck className="h-4 w-4" />
                  {isTa ? 'ஒருமைப்பாட்டை சரிபார்' : 'Verify Hashes'}
                </button>
                <button
                  type="button"
                  disabled={busy || !canParseAny}
                  onClick={runParseAll}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-accent px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  <Play className="h-4 w-4" />
                  {isTa ? 'தரவுகளைப் பிரித்தெடு' : 'Parse Ready Files'}
                </button>
              </>
            )}
          </div>
        </div>

        {notice && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-medium text-emerald-800">
            {notice}
          </div>
        )}
        {error && (
          <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
            <ShieldAlert className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div>
              <h2 className="text-lg font-bold text-tnp-navy">{selectedCase.crime_number}</h2>
              <p className="text-xs text-slate-600">
                {selectedCase.station} • {selectedCase.district}
                {selectedCase.incident_date ? ` • ${selectedCase.incident_date}` : ''}
              </p>
              {selectedCase.description && <p className="mt-2 text-xs text-slate-700">{selectedCase.description}</p>}
            </div>
            <span className="rounded-full bg-blue-100 px-3 py-1 text-xs font-semibold text-blue-800">{selectedCase.status}</span>
          </div>

          <div className="mt-4 grid gap-3 text-xs md:grid-cols-2">
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="font-semibold text-slate-500">
                {isTa ? 'ஆதாரக் கோப்புறை (படிக்க மட்டுமே)' : 'Evidence Folder (Read-Only)'}
              </div>
              <div className="mt-1 break-all font-mono text-[11px] text-slate-800">
                {selectedCase.evidence_folder_path || (isTa ? 'இணைக்கப்படவில்லை' : 'Not assigned yet')}
              </div>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <div className="font-semibold text-slate-500">
                {isTa ? 'வெளியீட்டுக் கோப்புறை (ஸ்கேனில் இருந்து விலக்கப்பட்டது)' : 'System Output Folder (Excluded from Scans)'}
              </div>
              <div className="mt-1 break-all font-mono text-[11px] text-slate-600">{selectedCase.output_folder_path}</div>
            </div>
          </div>

          {!selectedCase.evidence_folder_path && (
            <form onSubmit={handleAssignFolder} className="mt-4 flex flex-wrap gap-2">
              <input
                type="text"
                required
                placeholder={isTa ? 'ஆதாரக் கோப்புறையின் முழுப் பாதையை உள்ளிடவும்...' : 'Enter absolute read-only evidence folder path...'}
                value={assignPath}
                onChange={(e) => setAssignPath(e.target.value)}
                className="min-w-[280px] flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
              {window.tnpDesktop?.selectFolder && (
                <button
                  type="button"
                  onClick={() => pickFolder(setAssignPath)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <FolderOpen className="h-4 w-4" />
                  Browse
                </button>
              )}
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-tnp-accent px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
              >
                {isTa ? 'கோப்புறையை இணை' : 'Link Folder'}
              </button>
            </form>
          )}
        </div>

        {/* Case Sub-Tabs: Files & Parsing | Analysis & Links */}
        <div className="flex gap-2 border-b border-slate-200 pb-2">
          <button
            type="button"
            onClick={() => setCaseViewTab('files')}
            className={`rounded-lg px-4 py-1.5 text-xs font-semibold ${
              caseViewTab === 'files' ? 'bg-tnp-navy text-white' : 'bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            {isTa ? 'கோப்புகள் & பகுப்பாய்வு' : 'Files & Parsing'}
          </button>
          <button
            type="button"
            onClick={() => setCaseViewTab('analysis')}
            className={`rounded-lg px-4 py-1.5 text-xs font-semibold ${
              caseViewTab === 'analysis' ? 'bg-tnp-navy text-white' : 'bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            {isTa ? 'கண்டறிதல் & குறுக்கு-வழக்கு இணைப்புகள்' : 'Analysis & Cross-Case Links'}
          </button>
          <button
            type="button"
            onClick={() => setCaseViewTab('chat')}
            className={`rounded-lg px-4 py-1.5 text-xs font-semibold ${
              caseViewTab === 'chat' ? 'bg-tnp-navy text-white' : 'bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            {isTa ? 'AI இணை-விசாரணையாளர்' : 'AI Co-Investigator'}
          </button>
          <button
            type="button"
            onClick={() => setCaseViewTab('docs')}
            className={`rounded-lg px-4 py-1.5 text-xs font-semibold ${
              caseViewTab === 'docs' ? 'bg-tnp-navy text-white' : 'bg-white text-slate-700 hover:bg-slate-100'
            }`}
          >
            {isTa ? 'அறிக்கைகள் & ஆவணங்கள்' : 'Reports & Documents'}
          </button>
        </div>

        {caseViewTab === 'docs' ? (
          <DocumentsView caseId={selectedCase.id} />
        ) : caseViewTab === 'chat' ? (
          <ChatView caseId={selectedCase.id} />
        ) : caseViewTab === 'analysis' ? (
          <AnalysisView
            caseId={selectedCase.id}
            initialSnapshot={analysisSnap}
            onSnapshotUpdated={(snap) => {
              setAnalysisSnap(snap);
              loadCases();
            }}
          />
        ) : (
        <>
        {/* Phase 3 Import Summary Strip */}
        {importSummary && (
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-bold text-tnp-navy">
                <Database className="h-4 w-4" />
                {isTa ? 'இறக்குமதி சுருக்கம்' : 'Import Summary'}
              </div>
              {rejections.length > 0 && (
                <button
                  type="button"
                  onClick={() => setShowRejections((v) => !v)}
                  className="inline-flex items-center gap-1 rounded bg-amber-100 px-2.5 py-1 text-[11px] font-semibold text-amber-900"
                >
                  <AlertTriangle className="h-3.5 w-3.5" />
                  {showRejections
                    ? isTa ? 'நிராகரிப்புகளை மறை' : 'Hide Rejected Rows'
                    : isTa ? `நிராகரிக்கப்பட்ட வரிகள் (${rejections.length})` : `View Rejected Rows (${rejections.length})`}
                </button>
              )}
            </div>
            <div className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-4 lg:grid-cols-8">
              <div className="rounded-lg bg-slate-50 p-2.5">
                <div className="text-[10px] text-slate-500">{isTa ? 'படிக்கப்பட்டது' : 'Rows Read'}</div>
                <div className="text-sm font-bold text-slate-900">{importSummary.total_rows_read.toLocaleString()}</div>
              </div>
              <div className="rounded-lg bg-emerald-50 p-2.5">
                <div className="text-[10px] text-emerald-700">{isTa ? 'சேர்க்கப்பட்டது' : 'Parsed'}</div>
                <div className="text-sm font-bold text-emerald-800">{importSummary.total_rows_parsed.toLocaleString()}</div>
              </div>
              <div className="rounded-lg bg-rose-50 p-2.5">
                <div className="text-[10px] text-rose-700">{isTa ? 'நிராகரிப்பு' : 'Rejected'}</div>
                <div className="text-sm font-bold text-rose-800">{importSummary.total_rows_rejected.toLocaleString()}</div>
              </div>
              <div className="rounded-lg bg-amber-50 p-2.5">
                <div className="text-[10px] text-amber-700">{isTa ? 'எச்சரிக்கைகள்' : 'Warnings'}</div>
                <div className="text-sm font-bold text-amber-800">{importSummary.total_warnings}</div>
              </div>
              {(['CDR', 'IPDR', 'CAF', 'BANK'] as RecordTab[]).map((rt) => (
                <div key={rt} className="rounded-lg bg-blue-50 p-2.5">
                  <div className="text-[10px] text-blue-700">{rt}</div>
                  <div className="text-sm font-bold text-blue-900">
                    {(importSummary.counts_by_record_type[rt] || 0).toLocaleString()}
                  </div>
                </div>
              ))}
            </div>
            {importSummary.latest_job && (
              <div className="mt-2 text-[11px] text-slate-500">
                Latest job: <span className="font-semibold">{importSummary.latest_job.status}</span> •{' '}
                {importSummary.latest_job.files_completed}/{importSummary.latest_job.files_total} completed •{' '}
                {importSummary.latest_job.duration_ms} ms
              </div>
            )}
            {showRejections && rejections.length > 0 && (
              <div className="mt-3 max-h-48 overflow-y-auto rounded-lg border border-amber-200 bg-amber-50/60 p-2 text-[11px]">
                {rejections.map((r) => (
                  <div key={r.id} className="border-b border-amber-100 py-1 last:border-0">
                    <span className="font-semibold text-amber-900">
                      {r.file_name} (row/page {r.source_row_or_page}) [{r.reason_code}]
                    </span>
                    : {r.reason_text}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {scanResult && scanResult.warnings.length > 0 && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
            {scanResult.warnings.map((w, i) => (
              <div key={i} className="flex items-center gap-1.5">
                <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                <span>{w}</span>
              </div>
            ))}
          </div>
        )}

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-bold text-tnp-navy">
              {isTa ? 'ஆதாரக் கோப்புப் பட்டியல்' : 'Evidence File Inventory'} ({files.length})
            </h3>
            <span className="text-[11px] text-slate-500">
              {isTa ? 'SHA-256 சரிபார்க்கப்பட்டது • படிக்க மட்டுமே' : 'SHA-256 hashed • Read-only access'}
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="px-2 py-2 font-semibold">{isTa ? 'கோப்பு' : 'File'}</th>
                  <th className="px-2 py-2 font-semibold">{isTa ? 'வகை' : 'Kind'}</th>
                  <th className="px-2 py-2 font-semibold">{isTa ? 'பதிவு வகை' : 'Record Type'}</th>
                  <th className="px-2 py-2 font-semibold">{isTa ? 'அளவு' : 'Size'}</th>
                  <th className="px-2 py-2 font-semibold">{isTa ? 'வரிகள்' : 'Parsed / Rej'}</th>
                  <th className="px-2 py-2 font-semibold">{isTa ? 'நிலை' : 'Status'}</th>
                  <th className="px-2 py-2 font-semibold">SHA-256</th>
                  <th className="px-2 py-2 text-right font-semibold">{isTa ? 'செயல்' : 'Action'}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {files.length === 0 ? (
                  <tr>
                    <td colSpan={8} className="px-2 py-8 text-center text-slate-500">
                      {isTa ? 'இன்னும் கோப்புகள் ஸ்கேன் செய்யப்படவில்லை.' : 'No files scanned yet. Link a folder and click Scan Folder.'}
                    </td>
                  </tr>
                ) : (
                  files.map((f) => {
                    const parseable =
                      ['READY', 'PARSED', 'FAILED'].includes(f.status) &&
                      ['CDR', 'IPDR', 'CAF', 'BANK'].includes(f.effective_record_type);
                    return (
                      <tr key={f.id} className="hover:bg-slate-50">
                        <td className="px-2 py-2">
                          <div className="font-medium text-slate-900">{f.relative_path}</div>
                          {f.skip_reason && <div className="text-[11px] text-slate-500">{f.skip_reason}</div>}
                        </td>
                        <td className="px-2 py-2 font-mono text-[11px] text-slate-600">{f.detected_file_kind}</td>
                        <td className="px-2 py-2">
                          <select
                            value={f.effective_record_type}
                            onChange={(e) => handleOverride(f.id, e.target.value as RecordType)}
                            className="rounded border border-slate-300 bg-white px-2 py-1 text-[11px] font-medium"
                          >
                            {(['CDR', 'IPDR', 'CAF', 'BANK', 'OTHER'] as RecordType[]).map((rt) => (
                              <option key={rt} value={rt}>{rt}</option>
                            ))}
                          </select>
                        </td>
                        <td className="whitespace-nowrap px-2 py-2 text-slate-600">{formatBytes(f.file_size_bytes)}</td>
                        <td className="whitespace-nowrap px-2 py-2 text-[11px] text-slate-600">
                          {f.rows_parsed > 0 || f.rows_rejected > 0 ? `${f.rows_parsed} / ${f.rows_rejected}` : '—'}
                        </td>
                        <td className="px-2 py-2">
                          <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${STATUS_BADGE[f.status] || 'bg-slate-100 text-slate-700'}`}>
                            {f.status}
                          </span>
                        </td>
                        <td className="max-w-[140px] truncate px-2 py-2 font-mono text-[10px] text-slate-500" title={f.sha256_hash || ''}>
                          {f.sha256_hash ? `${f.sha256_hash.slice(0, 12)}…` : '—'}
                        </td>
                        <td className="px-2 py-2 text-right">
                          {parseable && (
                            <button
                              type="button"
                              disabled={busy}
                              onClick={() => runParseSingle(f.id)}
                              className="rounded border border-tnp-accent/40 bg-blue-50 px-2 py-1 text-[10px] font-semibold text-tnp-accent hover:bg-blue-100 disabled:opacity-40"
                            >
                              {f.status === 'PARSED' ? (isTa ? 'மீண்டும் பிரி' : 'Re-parse') : (isTa ? 'பிரி' : 'Parse')}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Phase 3 Normalized Record Preview */}
        {importSummary && (
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex gap-1.5">
                {(['CDR', 'IPDR', 'CAF', 'BANK'] as RecordTab[]).map((rt) => (
                  <button
                    key={rt}
                    type="button"
                    onClick={() => switchRecordTab(rt)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-semibold ${
                      recordTab === rt ? 'bg-tnp-navy text-white' : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                    }`}
                  >
                    {rt} ({(importSummary.counts_by_record_type[rt] || 0).toLocaleString()})
                  </button>
                ))}
              </div>
              <form onSubmit={searchRecords} className="flex gap-2">
                <input
                  value={recordSearch}
                  onChange={(e) => setRecordSearch(e.target.value)}
                  placeholder={isTa ? 'தேடு...' : 'Filter records...'}
                  className="rounded-lg border border-slate-300 px-3 py-1 text-xs"
                />
                <button type="submit" className="rounded-lg bg-slate-800 px-3 py-1 text-xs font-semibold text-white">
                  {isTa ? 'தேடு' : 'Search'}
                </button>
              </form>
            </div>
            <div className="overflow-x-auto">
              {!recordsPage || recordsPage.items.length === 0 ? (
                <div className="py-6 text-center text-xs text-slate-500">
                  {isTa ? 'இந்த வகையில் பதிவுகள் இல்லை.' : `No parsed ${recordTab} records yet.`}
                </div>
              ) : (
                <table className="w-full text-left text-[11px]">
                  <thead>
                    <tr className="border-b border-slate-200 text-slate-500">
                      {Object.keys(recordsPage.items[0]).filter((k) => k !== 'id').map((k) => (
                        <th key={k} className="whitespace-nowrap px-2 py-1.5 font-semibold">{k}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {recordsPage.items.map((row, idx) => (
                      <tr key={idx} className="hover:bg-slate-50">
                        {Object.entries(row).filter(([k]) => k !== 'id').map(([k, v]) => (
                          <td key={k} className="max-w-[200px] truncate whitespace-nowrap px-2 py-1.5 text-slate-700">
                            {v === null || v === undefined ? '—' : String(v)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}
        </>
        )}
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 p-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div>
          <h2 className="text-lg font-bold text-tnp-navy">
            {isTa ? `வணக்கம், ${user.full_name}` : `Welcome, ${user.full_name}`}
          </h2>
          <p className="mt-0.5 text-xs text-slate-600">
            {isTa
              ? 'உள்ளூர் வழக்குகளை நிர்வகித்து, படிக்க மட்டுமேயான ஆதாரக் கோப்புறைகளை ஸ்கேன் மற்றும் பகுப்பாய்வு செய்யவும்.'
              : 'Manage local cybercrime cases, scan read-only evidence folders, and parse CDR/IPDR/CAF/Bank records.'}
          </p>
        </div>
        <button
          type="button"
          onClick={() => setShowCreate((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-4 py-2 text-xs font-semibold text-white hover:bg-tnp-slate"
        >
          <Plus className="h-4 w-4" />
          {isTa ? 'புதிய வழக்கு' : 'New Case'}
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {showCreate && (
        <form onSubmit={handleCreateCase} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm md:grid-cols-2">
          <input
            required
            placeholder={isTa ? 'குற்ற எண் (எ.கா. CR-101/2026)' : 'Crime Number (e.g. CR-101/2026)'}
            value={form.crime_number}
            onChange={(e) => setForm({ ...form, crime_number: e.target.value })}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <input
            type="date"
            value={form.incident_date}
            onChange={(e) => setForm({ ...form, incident_date: e.target.value })}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <input
            required
            placeholder={isTa ? 'காவல் நிலையம்' : 'Police Station'}
            value={form.station}
            onChange={(e) => setForm({ ...form, station: e.target.value })}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <input
            required
            placeholder={isTa ? 'மாவட்டம்' : 'District'}
            value={form.district}
            onChange={(e) => setForm({ ...form, district: e.target.value })}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <div className="flex gap-2 md:col-span-2">
            <input
              placeholder={isTa ? 'ஆதாரக் கோப்புறை பாதை (விருப்பத்தேர்வு)' : 'Evidence Folder Path (optional, absolute path)'}
              value={form.evidence_folder_path}
              onChange={(e) => setForm({ ...form, evidence_folder_path: e.target.value })}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            {window.tnpDesktop?.selectFolder && (
              <button
                type="button"
                onClick={() => pickFolder((p) => setForm({ ...form, evidence_folder_path: p }))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-3 py-2 text-xs font-medium text-slate-700"
              >
                <FolderOpen className="h-4 w-4" />
                Browse
              </button>
            )}
          </div>
          <textarea
            rows={2}
            placeholder={isTa ? 'வழக்கு சுருக்கம்' : 'Case Description'}
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            className="rounded-lg border border-slate-300 px-3 py-2 text-xs md:col-span-2"
          />
          <div className="flex gap-2 md:col-span-2">
            <button type="submit" disabled={busy} className="rounded-lg bg-tnp-accent px-4 py-2 text-xs font-semibold text-white disabled:opacity-50">
              {isTa ? 'வழக்கை உருவாக்கு' : 'Create Case'}
            </button>
            <button type="button" onClick={() => setShowCreate(false)} className="rounded-lg border border-slate-300 px-4 py-2 text-xs font-medium text-slate-700">
              {isTa ? 'ரத்து' : 'Cancel'}
            </button>
          </div>
        </form>
      )}

      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {cases.length === 0 ? (
          <div className="col-span-full flex flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white py-14 text-center">
            <FolderPlus className="mb-2 h-8 w-8 text-slate-400" />
            <p className="text-sm font-medium text-slate-700">{isTa ? 'இன்னும் வழக்குகள் இல்லை' : 'No cases created yet'}</p>
            <p className="mt-1 text-xs text-slate-500">
              {isTa ? 'தொடங்க "புதிய வழக்கு" என்பதைக் கிளிக் செய்க.' : 'Click "New Case" to manually create a case and link an evidence folder.'}
            </p>
          </div>
        ) : (
          cases.map((c) => (
            <button
              key={c.id}
              type="button"
              onClick={() => openCase(c)}
              className="flex flex-col rounded-xl border border-slate-200 bg-white p-5 text-left shadow-sm transition hover:border-tnp-accent hover:shadow-md"
            >
              <div className="flex w-full items-center justify-between gap-2">
                <span className="text-sm font-bold text-tnp-navy">{c.crime_number}</span>
                <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-semibold text-blue-800">{c.status}</span>
              </div>
              <div className="mt-1 text-xs text-slate-600">{c.station} • {c.district}</div>
              <div className="mt-3 flex flex-wrap gap-2 text-[11px] text-slate-600">
                <span className="rounded bg-slate-100 px-2 py-0.5">Files: {c.file_count}</span>
                <span className="rounded bg-emerald-50 px-2 py-0.5 text-emerald-700">Ready: {c.ready_count}</span>
                {c.mismatch_count > 0 && (
                  <span className="rounded bg-red-100 px-2 py-0.5 font-semibold text-red-700">Tampered: {c.mismatch_count}</span>
                )}
                {c.missing_count > 0 && (
                  <span className="rounded bg-rose-100 px-2 py-0.5 font-semibold text-rose-700">Missing: {c.missing_count}</span>
                )}
              </div>
            </button>
          ))
        )}
      </div>
    </div>
  );
};
