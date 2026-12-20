import React, { useMemo, useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { Globe, Search, Check, X, Compass } from 'lucide-react';
import { useAuthLanguage } from '../contexts/AuthLanguageContext';
import { Language } from '../types';
import { resources } from '../i18n';

export const LanguageSelectorModal: React.FC = () => {
  const { t } = useTranslation();
  const {
    language,
    supportedLanguages,
    languageModalOpen,
    setLanguage,
    closeLanguageModal,
  } = useAuthLanguage();

  const [selectedLang, setSelectedLang] = useState<Language>(language);
  const [searchQuery, setSearchQuery] = useState('');
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (languageModalOpen) {
      setSelectedLang(language);
      setSearchQuery('');
    }
  }, [languageModalOpen, language]);

  const filteredLanguages = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return supportedLanguages;
    return supportedLanguages.filter(
      (l) =>
        l.name.toLowerCase().includes(q) ||
        l.nativeName.toLowerCase().includes(q) ||
        l.code.toLowerCase().includes(q)
    );
  }, [searchQuery, supportedLanguages]);

  if (!languageModalOpen) return null;

  const previewTr = resources[selectedLang]?.translation || resources.en.translation;
  const isRtlPreview = selectedLang === 'ur';

  const handleConfirm = async () => {
    setSaving(true);
    try {
      await setLanguage(selectedLang);
      closeLanguageModal();
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/50 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby="lang-modal-title"
    >
      <div className="relative w-full max-w-3xl max-h-[92vh] overflow-y-auto rounded-xl bg-white border border-slate-200 p-5 sm:p-7 text-[#111827] shadow-xl">
        {/* Header */}
        <div className="flex items-start justify-between gap-4 pb-4 border-b border-slate-200">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-lg bg-slate-100 border border-slate-200 flex items-center justify-center shrink-0">
              <Globe className="w-5 h-5 text-[#0F2942]" />
            </div>
            <div>
              <h2
                id="lang-modal-title"
                className="font-display text-xl sm:text-2xl font-semibold text-[#0F2942] tracking-tight"
              >
                {t('langModalTitle')}
              </h2>
              <p className="mt-1 text-xs sm:text-sm text-slate-600">
                {t('langModalSubtitle')}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={closeLanguageModal}
            className="p-1.5 rounded-lg text-slate-400 hover:text-[#111827] hover:bg-slate-100 transition-colors cursor-pointer"
            aria-label={t('compareModalClose')}
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Search Bar */}
        <div className="mt-4 relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={t('langSearchPlaceholder')}
            className="w-full pl-10 pr-4 py-2.5 rounded-lg bg-white border border-slate-300 focus:border-[#0F2942] focus:ring-2 focus:ring-[#0F2942]/10 text-sm text-[#111827] placeholder:text-slate-400 focus:outline-none transition-colors"
          />
        </div>

        {/* 14-Language Grid */}
        <div className="mt-4 grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2.5">
          {filteredLanguages.map((langOpt) => {
            const isSelected = langOpt.code === selectedLang;
            return (
              <button
                key={langOpt.code}
                type="button"
                onClick={() => setSelectedLang(langOpt.code)}
                className={`relative p-3 rounded-lg border text-left transition-colors cursor-pointer flex flex-col justify-between min-h-[78px] ${
                  isSelected
                    ? 'bg-[#0F2942] text-white border-[#0F2942]'
                    : 'bg-white text-[#111827] border-slate-200 hover:border-slate-400 hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-1 w-full">
                  <span
                    className={`text-xs font-medium uppercase ${
                      isSelected ? 'text-slate-300' : 'text-slate-400'
                    }`}
                  >
                    {langOpt.code}
                  </span>
                  {isSelected && (
                    <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-emerald-300">
                      <Check className="w-3 h-3" />
                      <span>{t('langSelectedBadge')}</span>
                    </span>
                  )}
                  {!isSelected && langOpt.code === 'kn' && (
                    <span className="text-[10px] font-medium text-[#0F766E]">
                      {t('langPriorityTag')}
                    </span>
                  )}
                </div>

                <div className="mt-1.5" dir={langOpt.isRtl ? 'rtl' : 'ltr'}>
                  <div className="text-sm font-semibold leading-snug">{langOpt.nativeName}</div>
                  <div className={`text-xs ${isSelected ? 'text-slate-300' : 'text-slate-500'}`}>
                    {langOpt.name}
                  </div>
                </div>
              </button>
            );
          })}
        </div>

        {/* Live Translated Preview Card */}
        <div
          dir={isRtlPreview ? 'rtl' : 'ltr'}
          className="mt-5 p-4 rounded-xl bg-[#F8F9FA] border border-slate-200 space-y-2.5"
        >
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-[#0F766E]">
              {previewTr.langPreviewTitle}
            </span>
            <span className="text-xs text-slate-500">
              {selectedLang.toUpperCase()} {isRtlPreview ? '· RTL' : '· LTR'}
            </span>
          </div>

          <div className="font-display text-base font-semibold text-[#0F2942]">
            {previewTr.heroHeadlinePart1} {previewTr.heroHeadlinePart2} {previewTr.heroHeadlinePart3}
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
            {[
              previewTr.langPreviewExplore,
              previewTr.langPreviewEligibility,
              previewTr.langPreviewEmi,
              previewTr.langPreviewApply,
            ].map((phrase, idx) => (
              <div
                key={idx}
                className="px-2.5 py-2 rounded-lg bg-white border border-slate-200 text-xs font-medium text-slate-700 flex items-center gap-1.5"
              >
                <Compass className="w-3 h-3 text-[#0F766E] shrink-0" />
                <span className="truncate">{phrase}</span>
              </div>
            ))}
          </div>
        </div>

        {/* Footer Actions */}
        <div className="mt-5 pt-4 border-t border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <p className="text-xs text-slate-500">{t('langChangeHint')}</p>
          <button
            type="button"
            onClick={handleConfirm}
            disabled={saving}
            className="px-5 py-2.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer shrink-0 disabled:opacity-50"
          >
            {previewTr.langSaveContinue}
          </button>
        </div>
      </div>
    </div>
  );
};
