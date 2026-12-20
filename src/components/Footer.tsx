import React from 'react';
import { useTranslation } from 'react-i18next';
import { Language } from '../types';
import { useAuthLanguage } from '../contexts/AuthLanguageContext';

interface FooterProps {
  currentLanguage?: Language;
  onSelectLanguage?: (lang: Language) => void;
  onNavigateSection: (sectionId: string) => void;
}

export const Footer: React.FC<FooterProps> = ({ onNavigateSection }) => {
  const { t } = useTranslation();
  const { language, supportedLanguages, setLanguage } = useAuthLanguage();

  return (
    <footer className="bg-[#F1F5F9]/70 border-t border-slate-200 text-slate-600 text-xs py-12">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="grid grid-cols-1 md:grid-cols-12 gap-10 pb-10 border-b border-slate-200">
          {/* Brand Column */}
          <div className="md:col-span-5 space-y-3">
            <div className="font-display font-bold text-xl text-[#0F2942] tracking-tight">
              {t('brandName')}
            </div>
            <p className="text-slate-600 text-sm leading-relaxed max-w-md">
              {t('heroSubtext')}
            </p>
            <div className="text-xs text-slate-500 pt-1">
              {t('heroBadge')}
              <span aria-hidden="true" className="mx-2 text-slate-300">·</span>
              {t('zeroCibilNote')}
            </div>
          </div>

          {/* Navigation Mirror */}
          <div className="md:col-span-3 space-y-3">
            <div className="font-semibold text-[#0F2942] text-xs">
              {t('ctaExploreLoans')}
            </div>
            <ul className="space-y-2 text-xs text-slate-600">
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('loans-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navLoans')}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('eligibility-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navEligibility')}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('compare-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navCompare')}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('emi-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navEmi')}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('documents-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navDocuments')}
                </button>
              </li>
              <li>
                <button
                  type="button"
                  onClick={() => onNavigateSection('roadmap-section')}
                  className="hover:text-[#0F2942] hover:underline transition-colors cursor-pointer"
                >
                  {t('navRoadmap')}
                </button>
              </li>
            </ul>
          </div>

          {/* 14 Indian Languages */}
          <div className="md:col-span-4 space-y-3">
            <div className="font-semibold text-[#0F2942] text-xs">
              {t('navLanguage')} (14)
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-3 gap-y-1.5 text-xs">
              {supportedLanguages.map((langOpt) => (
                <button
                  key={langOpt.code}
                  type="button"
                  onClick={() => setLanguage(langOpt.code)}
                  className={`text-start py-1 transition-colors cursor-pointer truncate ${
                    langOpt.code === language
                      ? 'text-[#0F2942] font-semibold underline underline-offset-4'
                      : 'text-slate-600 hover:text-[#0F2942]'
                  }`}
                >
                  {langOpt.nativeName}
                </button>
              ))}
            </div>
          </div>
        </div>

        {/* Disclaimer & Copyright */}
        <div className="pt-6 text-xs text-slate-500 leading-relaxed space-y-3">
          <p className="max-w-4xl">{t('footerDisclaimer')}</p>
          <div className="pt-3 border-t border-slate-200 flex flex-wrap items-center justify-between gap-3 text-slate-500">
            <div>
              © {new Date().getFullYear()} {t('brandName')}. {t('allRightsReserved')}
            </div>
          </div>
        </div>
      </div>
    </footer>
  );
};
