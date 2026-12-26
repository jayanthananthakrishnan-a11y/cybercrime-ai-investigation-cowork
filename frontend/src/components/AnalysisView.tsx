import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  Activity,
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Compass,
  Link2,
  Network,
  Play,
  ShieldAlert,
} from 'lucide-react';
import { AnalysisSnapshotResponse, api, ApiError } from '../api/client';

interface AnalysisViewProps {
  caseId: string;
  initialSnapshot: AnalysisSnapshotResponse | null;
  onSnapshotUpdated: (snap: AnalysisSnapshotResponse) => void;
}

export const AnalysisView: React.FC<AnalysisViewProps> = ({
  caseId,
  initialSnapshot,
  onSnapshotUpdated,
}) => {
  const { i18n } = useTranslation();
  const isTa = i18n.language === 'ta';
  const [snap, setSnap] = useState<AnalysisSnapshotResponse | null>(initialSnapshot);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [expandedLink, setExpandedLink] = useState<string | null>(null);

  const runAnalysis = async () => {
    setBusy(true);
    setError('');
    try {
      const next = await api.runAnalysis(caseId);
      setSnap(next);
      onSnapshotUpdated(next);
    } catch (e) {
      if (e instanceof ApiError) setError(e.message);
      else setError('Failed to run analysis.');
    } finally {
      setBusy(false);
    }
  };

  if (!snap) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center shadow-sm">
        <Activity className="mx-auto mb-3 h-9 w-9 text-tnp-navy/50" />
        <h3 className="text-sm font-bold text-tnp-navy">
          {isTa ? 'பகுப்பாய்வு இன்னும் இயக்கப்படவில்லை' : 'No analysis computed yet'}
        </h3>
        <p className="mt-1 text-xs text-slate-600">
          {isTa
            ? 'CDR, IPDR, CAF, வங்கி ஒப்பீடு மற்றும் குறுக்கு-வழக்கு இணைப்புகளைக் கணக்கிட இயக்கவும்.'
            : 'Run deterministic SQL/Python analysis to compute indicators, correlations, timeline, and authorized cross-case links.'}
        </p>
        {error && (
          <div className="mx-auto mt-3 max-w-md rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
            {error}
          </div>
        )}
        <button
          type="button"
          disabled={busy}
          onClick={runAnalysis}
          className="mt-4 inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-4 py-2 text-xs font-semibold text-white hover:bg-tnp-slate disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {busy ? (isTa ? 'கணக்கிடுகிறது…' : 'Computing…') : isTa ? 'பகுப்பாய்வை இயக்கு' : 'Run Analysis'}
        </button>
      </div>
    );
  }

  const { cdr, ipdr, bank, correlation, next_steps } = snap.summary;
  const links = snap.cross_case_links || [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900">
        <div className="flex items-center gap-2 font-medium">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>
            {isTa
              ? 'அனைத்து கண்டறிதல்களும் விசாரணை அதிகாரியின் சரிபார்ப்பிற்கான குறிகாட்டிகள் மட்டுமே — குற்ற முடிவுகள் அல்ல (FR-8.6).'
              : snap.indicator_disclaimer}
          </span>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={runAnalysis}
          className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-navy px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-tnp-slate disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" />
          {busy ? (isTa ? 'புதுப்பிக்கிறது…' : 'Refreshing…') : isTa ? 'பகுப்பாய்வைப் புதுப்பி' : 'Refresh Analysis'}
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'மொத்த அழைப்புகள்' : 'CDR Calls'}</div>
          <div className="mt-1 text-lg font-bold text-tnp-navy">{cdr.total_calls.toLocaleString()}</div>
          <div className="text-[10px] text-slate-500">
            {isTa ? 'இரவு' : 'Night'}: {cdr.night_calls_count} • CF: {cdr.forwarded_calls_count}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'பகிரப்பட்ட IMEI' : 'Shared IMEIs'}</div>
          <div className="mt-1 text-lg font-bold text-amber-700">{cdr.shared_imeis.length}</div>
          <div className="text-[10px] text-slate-500">
            {isTa ? 'அதிகபட்ச திடீர் உயர்வு' : 'Bursts'}: {cdr.timeline_bursts.length}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'IPDR அமர்வுகள்' : 'IPDR Sessions'}</div>
          <div className="mt-1 text-lg font-bold text-tnp-navy">{ipdr.total_sessions.toLocaleString()}</div>
          <div className="text-[10px] text-slate-500">
            {isTa ? 'பொது IP' : 'Public IPs'}: {ipdr.top_public_ips.length}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'வங்கி வரவு' : 'Bank Credits'}</div>
          <div className="mt-1 text-sm font-bold text-emerald-700">₹{Number(bank.total_credits).toLocaleString()}</div>
          <div className="text-[10px] text-slate-500">
            {isTa ? 'செலவு' : 'Debits'}: ₹{Number(bank.total_debits).toLocaleString()}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'விரைவு மாற்றம்' : 'Pass-Through'}</div>
          <div className="mt-1 text-lg font-bold text-rose-700">{bank.rapid_passthrough_indicators.length}</div>
          <div className="text-[10px] text-slate-500">
            {isTa ? 'முழுத் தொகை' : 'Round Amt'}: {bank.round_amount_transfers.length}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
          <div className="text-[11px] text-slate-500">{isTa ? 'குறுக்கு-வழக்கு' : 'Cross-Case Links'}</div>
          <div className="mt-1 text-lg font-bold text-tnp-accent">{links.length}</div>
          <div className="text-[10px] text-slate-500">{isTa ? 'அங்கீகரிக்கப்பட்டவை மட்டும்' : 'Authorized IO only'}</div>
        </div>
      </div>

      {/* Cross-Case Entity Links */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <Link2 className="h-4 w-4 text-tnp-accent" />
          <h3 className="text-sm font-bold text-tnp-navy">
            {isTa ? 'குறுக்கு-வழக்கு இணைப்புகள் (அங்கீகரிக்கப்பட்ட வழக்குகள் மட்டும்)' : 'Cross-Case Entity Links (Masked & Authorized)'}
          </h3>
        </div>
        {links.length === 0 ? (
          <p className="text-xs text-slate-500">
            {isTa
              ? 'உங்கள் மற்ற வழக்குகளுடன் பகிரப்பட்ட அடையாளங்கள் கண்டறியப்படவில்லை.'
              : 'No shared entities found across your other authorized cases.'}
          </p>
        ) : (
          <div className="space-y-2">
            {links.map((lk) => {
              const isOpen = expandedLink === lk.id;
              return (
                <div key={lk.id} className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-tnp-navy px-2 py-0.5 text-[10px] font-bold text-white">
                        {lk.entity_type}
                      </span>
                      <code className="font-mono font-semibold text-slate-900">{lk.display_value_masked}</code>
                      <span className="rounded-full bg-indigo-100 px-2 py-0.5 text-[10px] font-semibold text-indigo-800">
                        {lk.match_basis}
                      </span>
                      <span className="text-slate-600">
                        ↔ <strong>{lk.linked_crime_number || lk.linked_case_id}</strong>
                        {lk.linked_station ? ` (${lk.linked_station})` : ''}
                      </span>
                    </div>
                    <div className="flex items-center gap-3">
                      <span className="text-[11px] text-slate-600">
                        {lk.case_occurrence_count} / {lk.linked_case_occurrence_count} hits
                      </span>
                      <button
                        type="button"
                        onClick={() => setExpandedLink(isOpen ? null : lk.id)}
                        className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700"
                      >
                        {isTa ? 'ஆதாரம்' : 'Provenance'}
                        {isOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                      </button>
                    </div>
                  </div>
                  {isOpen && (
                    <div className="mt-2 space-y-1 border-t border-slate-200 pt-2 font-mono text-[10px] text-slate-600">
                      {lk.provenance_json.map((p, idx) => (
                        <div key={idx}>
                          [{p.crime_number}] {p.table} • {p.file_name} (row/page {p.source_row_or_page}, id #{p.record_id})
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Two-Column Breakdown */}
      <div className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="mb-3 text-sm font-bold text-tnp-navy">
            {isTa ? 'முக்கிய CDR தொடர்புகள்' : 'Top CDR Contacts'}
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-1.5 font-semibold">{isTa ? 'எண்' : 'Number'}</th>
                  <th className="py-1.5 font-semibold">{isTa ? 'அழைப்புகள்' : 'Calls'}</th>
                  <th className="py-1.5 font-semibold">{isTa ? 'நேரம் (வி.)' : 'Dur (s)'}</th>
                  <th className="py-1.5 font-semibold">OUT / IN / CF</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {cdr.top_contacts.slice(0, 8).map((c) => (
                  <tr key={c.number}>
                    <td className="py-1.5 font-mono font-medium text-slate-900">{c.number}</td>
                    <td className="py-1.5">{c.call_count}</td>
                    <td className="py-1.5">{c.total_duration_sec}</td>
                    <td className="py-1.5 text-slate-600">{c.outgoing} / {c.incoming} / {c.forwarded}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="mb-3 text-sm font-bold text-tnp-navy">
            {isTa ? 'முக்கிய பொது IP & போர்ட்கள்' : 'Top Public IPs & Ports'}
          </h3>
          <div className="space-y-3 text-xs">
            <div>
              {ipdr.top_public_ips.slice(0, 5).map((p) => (
                <div key={p.ip} className="flex justify-between border-b border-slate-100 py-1.5">
                  <code className="font-mono text-slate-800">{p.ip}</code>
                  <span className="text-slate-600">{p.sessions} sessions • {(p.volume_bytes / 1024 / 1024).toFixed(2)} MB</span>
                </div>
              ))}
            </div>
            <div className="flex flex-wrap gap-1.5">
              {ipdr.port_summary.slice(0, 8).map((pt) => (
                <span key={pt.port} className="rounded bg-slate-100 px-2 py-0.5 text-[11px] text-slate-700">
                  {pt.port} ({pt.protocol_hint}): {pt.sessions}
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <Network className="h-4 w-4 text-tnp-navy" />
            <h3 className="text-sm font-bold text-tnp-navy">
              {isTa ? 'CDR ↔ CAF இணைப்புகள்' : 'CDR ↔ CAF Subscriber Matches'}
            </h3>
          </div>
          {correlation.cdr_caf_links.length === 0 ? (
            <p className="text-xs text-slate-500">{isTa ? 'பொருத்தங்கள் இல்லை.' : 'No exact CDR ↔ CAF matches.'}</p>
          ) : (
            <div className="space-y-2 text-xs">
              {correlation.cdr_caf_links.map((lk) => (
                <div key={lk.phone_number} className="rounded-lg bg-slate-50 p-2.5">
                  <div className="flex justify-between font-semibold text-slate-900">
                    <span>{lk.phone_number} — {lk.subscriber_name || 'Unknown'}</span>
                    <span className={lk.imei_seen_in_cdr ? 'text-emerald-700' : 'text-amber-700'}>
                      {lk.imei_seen_in_cdr ? 'IMEI Match' : 'IMEI Diff'}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-600">
                    {lk.operator || '—'} • ID: {lk.id_number_masked || '—'} • {lk.cdr_call_count} CDR hits
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center gap-2">
            <Compass className="h-4 w-4 text-tnp-accent" />
            <h3 className="text-sm font-bold text-tnp-navy">
              {isTa ? 'அடுத்தகட்ட விசாரணை வழிகாட்டுதல்' : 'Suggested Next Steps (FR-9.1)'}
            </h3>
          </div>
          {next_steps.length === 0 ? (
            <p className="text-xs text-slate-500">{isTa ? 'பரிந்துரைகள் இல்லை.' : 'No gap-based leads triggered yet.'}</p>
          ) : (
            <div className="space-y-2 text-xs">
              {next_steps.map((s, idx) => (
                <div key={idx} className="rounded-lg border border-blue-100 bg-blue-50/50 p-2.5">
                  <div className="font-semibold text-tnp-navy">{isTa ? s.step_ta : s.step}</div>
                  <div className="mt-0.5 text-[11px] text-slate-600">{s.triggering_finding}</div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Correlation Timeline */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 text-sm font-bold text-tnp-navy">
          {isTa ? 'ஒருங்கிணைந்த காலவரிசை' : 'Unified Correlation Timeline'}
        </h3>
        <div className="max-h-72 space-y-1.5 overflow-y-auto text-xs">
          {correlation.timeline.slice(0, 25).map((ev, idx) => (
            <div key={idx} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 py-1.5">
              <div className="flex items-center gap-2">
                <span className="font-mono text-[10px] text-slate-500">{ev.timestamp_ist.slice(0, 19).replace('T', ' ')}</span>
                <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-bold text-slate-800">{ev.source_type}</span>
                <span className="text-slate-800">{ev.summary}</span>
              </div>
              <span className="font-mono text-[10px] text-slate-500">
                {ev.citation.file_name}:{ev.citation.source_row_or_page}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
