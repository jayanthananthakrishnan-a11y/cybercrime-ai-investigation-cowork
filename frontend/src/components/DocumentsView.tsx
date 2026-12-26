import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Download, FilePlus2, FileText, ShieldAlert } from 'lucide-react';
import {
  api,
  DocTemplateItem,
  GeneratedDocumentItem,
} from '../api/client';

export const DocumentsView: React.FC<{ caseId: string }> = ({ caseId }) => {
  const { i18n } = useTranslation();
  const isTa = i18n.language === 'ta';

  const [templates, setTemplates] = useState<DocTemplateItem[]>([]);
  const [docs, setDocs] = useState<GeneratedDocumentItem[]>([]);
  const [selectedKey, setSelectedKey] = useState('case_summary_report');
  const [fileFormat, setFileFormat] = useState<'DOCX' | 'PDF' | 'TXT'>('PDF');
  const [docLang, setDocLang] = useState<'en' | 'ta'>(isTa ? 'ta' : 'en');
  const [includeLegal, setIncludeLegal] = useState(false);
  const [extraFields, setExtraFields] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const loadAll = async () => {
    const [tpls, list] = await Promise.all([
      api.listDocTemplates(),
      api.listCaseDocuments(caseId),
    ]);
    setTemplates(tpls);
    setDocs(list);
  };

  useEffect(() => {
    loadAll().catch(() => {});
  }, [caseId]);

  const activeTpl = templates.find((t) => t.template_key === selectedKey) || templates[0];

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeTpl) return;
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const created = await api.generateDocument(caseId, {
        template_key: activeTpl.template_key,
        file_format: fileFormat,
        language: docLang,
        include_legal_refs: activeTpl.doc_kind === 'REPORT' ? includeLegal : false,
        extra_fields: extraFields,
      });
      setNotice(
        isTa
          ? `${created.file_name} (பதிப்பு v${created.version}) பாதுகாப்பாக உருவாக்கப்பட்டது.`
          : `Generated ${created.file_name} (v${created.version}) in isolated output folder.`
      );
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Generation failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <form
        onSubmit={handleGenerate}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-bold text-tnp-navy">
            <FilePlus2 className="h-4 w-4" />
            {isTa ? 'ஆவண உருவாக்கம் (பதிப்புக் கட்டுப்பாட்டுடன்)' : 'Generate Versioned Report / Notice / Draft'}
          </div>
          <span className="text-[11px] text-slate-500">
            {isTa ? 'தனி வெளியீட்டுக் கோப்புறையில் மட்டும் சேமிக்கப்படும்' : 'Saved strictly to excluded output folder (FR-12.6)'}
          </span>
        </div>

        <div className="grid gap-3 md:grid-cols-4">
          <div className="md:col-span-2">
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              {isTa ? 'வார்ப்புரு (Template)' : 'Template'}
            </label>
            <select
              value={selectedKey}
              onChange={(e) => {
                setSelectedKey(e.target.value);
                setExtraFields({});
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs"
            >
              {templates.map((t) => (
                <option key={t.template_key} value={t.template_key}>
                  [{t.doc_kind}] {docLang === 'ta' && t.name_ta ? t.name_ta : t.name}
                </option>
              ))}
            </select>
            {activeTpl?.description && (
              <p className="mt-1 text-[11px] text-slate-500">{activeTpl.description}</p>
            )}
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              {isTa ? 'ஆவண மொழி' : 'Language'}
            </label>
            <div className="flex gap-1.5">
              {(['en', 'ta'] as const).map((lng) => (
                <button
                  key={lng}
                  type="button"
                  onClick={() => setDocLang(lng)}
                  className={`flex-1 rounded-lg border px-2 py-2 text-xs font-semibold ${
                    docLang === lng
                      ? 'border-tnp-navy bg-tnp-navy text-white'
                      : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {lng === 'ta' ? 'தமிழ்' : 'EN'}
                </button>
              ))}
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-semibold text-slate-700">
              {isTa ? 'வடிவம்' : 'Format'}
            </label>
            <div className="flex gap-1.5">
              {(['PDF', 'DOCX', 'TXT'] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => setFileFormat(fmt)}
                  className={`flex-1 rounded-lg border px-2 py-2 text-xs font-semibold ${
                    fileFormat === fmt
                      ? 'border-tnp-navy bg-tnp-navy text-white'
                      : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {fmt}
                </button>
              ))}
            </div>
          </div>
        </div>

        {activeTpl && activeTpl.placeholders_json.length > 0 && (
          <div className="grid gap-3 rounded-lg bg-slate-50 p-3 md:grid-cols-2">
            {activeTpl.placeholders_json.map((field) => (
              <div key={field}>
                <label className="mb-1 block text-[11px] font-semibold text-slate-700">
                  {field.replace(/_/g, ' ').toUpperCase()} *
                </label>
                <input
                  required
                  value={extraFields[field] || ''}
                  onChange={(e) => setExtraFields({ ...extraFields, [field]: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
              </div>
            ))}
          </div>
        )}

        {activeTpl?.doc_kind === 'REPORT' && (
          <label className="inline-flex items-center gap-2 text-xs text-slate-700">
            <input
              type="checkbox"
              checked={includeLegal}
              onChange={(e) => setIncludeLegal(e.target.checked)}
              className="rounded border-slate-300"
            />
            {isTa
              ? 'சட்ட ஆலோசனைக் குறிப்புகளை (Advisory) இணைக்கவும்'
              : 'Include optional Advisory Legal References (marked for Legal Cell verification)'}
          </label>
        )}

        {notice && (
          <div className="rounded-lg bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-800">{notice}</div>
        )}
        {error && (
          <div className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700">
            <ShieldAlert className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg bg-tnp-accent px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
        >
          <FileText className="h-4 w-4" />
          {busy ? (isTa ? 'உருவாக்குகிறது…' : 'Generating…') : isTa ? 'புதிய பதிப்பை உருவாக்கு' : 'Generate New Version'}
        </button>
      </form>

      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <h3 className="mb-3 text-sm font-bold text-tnp-navy">
          {isTa ? 'உருவாக்கப்பட்ட ஆவணப் பதிப்புகள்' : 'Generated Document Version History'} ({docs.length})
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 text-slate-500">
                <th className="px-2 py-2 font-semibold">{isTa ? 'கோப்பு' : 'File'}</th>
                <th className="px-2 py-2 font-semibold">{isTa ? 'வகை' : 'Kind'}</th>
                <th className="px-2 py-2 font-semibold">{isTa ? 'பதிப்பு' : 'Version'}</th>
                <th className="px-2 py-2 font-semibold">{isTa ? 'வடிவம்' : 'Format'}</th>
                <th className="px-2 py-2 font-semibold">SHA-256</th>
                <th className="px-2 py-2 font-semibold">{isTa ? 'உருவாக்கியவர்' : 'Author'}</th>
                <th className="px-2 py-2 text-right font-semibold">{isTa ? 'பதிவிறக்கு' : 'Download'}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {docs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-2 py-8 text-center text-slate-500">
                    {isTa ? 'இன்னும் ஆவணங்கள் உருவாக்கப்படவில்லை.' : 'No documents generated yet.'}
                  </td>
                </tr>
              ) : (
                docs.map((d) => (
                  <tr key={d.id} className="hover:bg-slate-50">
                    <td className="px-2 py-2 font-medium text-slate-900">{d.file_name}</td>
                    <td className="px-2 py-2 text-slate-600">{d.doc_kind}</td>
                    <td className="px-2 py-2">
                      <span className="rounded bg-blue-100 px-1.5 py-0.5 text-[10px] font-bold text-blue-800">
                        v{d.version}
                      </span>
                    </td>
                    <td className="px-2 py-2 font-mono text-[11px]">{d.file_format}</td>
                    <td className="max-w-[140px] truncate px-2 py-2 font-mono text-[10px] text-slate-500" title={d.sha256_hash}>
                      {d.sha256_hash.slice(0, 12)}…
                    </td>
                    <td className="px-2 py-2 text-slate-600">{d.generated_by_username}</td>
                    <td className="px-2 py-2 text-right">
                      <button
                        type="button"
                        onClick={async () => {
                          const desktop = (window as unknown as {
                            tnpDesktop?: {
                              printPdfFromHtml?: (html: string, outPath: string) => Promise<{ ok: boolean }>;
                            };
                          }).tnpDesktop;
                          if (d.file_format === 'PDF' && desktop?.printPdfFromHtml) {
                            const html = await api.getDocumentHtml(caseId, d.id);
                            await desktop.printPdfFromHtml(html, d.file_name);
                            return;
                          }
                          await api.downloadDocument(caseId, d.id, d.file_name);
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-1 text-[10px] font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <Download className="h-3 w-3" />
                        Download
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
