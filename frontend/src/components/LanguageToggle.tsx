import React from 'react';
import { useTranslation } from 'react-i18next';
import { Globe } from 'lucide-react';

export const LanguageToggle: React.FC<{ dark?: boolean }> = ({ dark = false }) => {
  const { i18n } = useTranslation();
  const isTa = i18n.language === 'ta';

  const switchLang = (lang: 'en' | 'ta') => {
    i18n.changeLanguage(lang);
    window.localStorage.setItem('tnp_lang', lang);
  };

  return (
    <div
      className={`inline-flex items-center gap-1 rounded-lg p-1 text-xs font-medium ${
        dark ? 'bg-white/10 text-slate-200' : 'bg-slate-200/80 text-slate-700'
      }`}
      role="group"
      aria-label="Language selector"
    >
      <Globe className="ml-1 h-3.5 w-3.5 opacity-75" />
      <button
        type="button"
        onClick={() => switchLang('en')}
        className={`rounded-md px-2.5 py-1 transition ${
          !isTa
            ? dark
              ? 'bg-white text-tnp-navy shadow-sm'
              : 'bg-white text-tnp-navy shadow-sm'
            : 'hover:opacity-100 opacity-75'
        }`}
      >
        EN
      </button>
      <button
        type="button"
        onClick={() => switchLang('ta')}
        className={`rounded-md px-2.5 py-1 transition ${
          isTa
            ? dark
              ? 'bg-white text-tnp-navy shadow-sm'
              : 'bg-white text-tnp-navy shadow-sm'
            : 'hover:opacity-100 opacity-75'
        }`}
      >
        தமிழ்
      </button>
    </div>
  );
};
