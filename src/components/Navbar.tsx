import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Language } from '../types';
import { useAuthLanguage } from '../contexts/AuthLanguageContext';
import {
  Globe,
  ChevronDown,
  Menu,
  X,
  LogOut,
  Search,
} from 'lucide-react';

interface NavbarProps {
  currentLanguage?: Language;
  onSelectLanguage?: (lang: Language) => void;
  onTriggerAskAi: () => void;
  onNavigateSection: (sectionId: string) => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  onTriggerAskAi,
  onNavigateSection,
}) => {
  const { t } = useTranslation();
  const {
    user,
    language,
    supportedLanguages,
    setLanguage,
    openLanguageModal,
    openAuthModal,
    signOut,
  } = useAuthLanguage();

  const [langMenuOpen, setLangMenuOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const currentLangObj =
    supportedLanguages.find((l) => l.code === language) || supportedLanguages[0];

  const handleNavClick = (sectionId: string) => {
    onNavigateSection(sectionId);
    setMobileMenuOpen(false);
  };

  return (
    <header className="sticky top-0 z-50 bg-white/95 backdrop-blur-md border-b border-slate-200 text-[#111827]">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between gap-6 lg:gap-8">
        {/* Zone 1: Single-element typographic wordmark */}
        <button
          type="button"
          onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
          className="font-display font-bold text-xl tracking-tight text-[#0F2942] hover:text-[#173A5C] transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] rounded"
        >
          {t('brandName')}
        </button>

        {/* Zone 2: Concise single-line text navigation links */}
        <nav className="hidden lg:flex items-center gap-6 text-[13px] font-medium text-slate-600">
          <button
            type="button"
            onClick={() => handleNavClick('loans-section')}
            className="hover:text-[#0F2942] border-b-2 border-transparent hover:border-[#0F2942] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            {t('navLoans')}
          </button>
          <button
            type="button"
            onClick={() => handleNavClick('eligibility-section')}
            className="hover:text-[#0F2942] border-b-2 border-transparent hover:border-[#0F2942] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            {t('navEligibility')}
          </button>
          <button
            type="button"
            onClick={() => handleNavClick('compare-section')}
            className="hover:text-[#0F2942] border-b-2 border-transparent hover:border-[#0F2942] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            {t('navCompare')}
          </button>
          <button
            type="button"
            onClick={() => handleNavClick('emi-section')}
            className="hover:text-[#0F2942] border-b-2 border-transparent hover:border-[#0F2942] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            {t('navEmi')}
          </button>
          <button
            type="button"
            onClick={() => handleNavClick('documents-section')}
            className="hover:text-[#0F2942] border-b-2 border-transparent hover:border-[#0F2942] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
          >
            {t('navDocuments')}
          </button>
          {user && (
            <button
              type="button"
              onClick={() => handleNavClick('dashboard-section')}
              className="text-[#0F766E] hover:text-[#0F2942] font-semibold border-b-2 border-transparent hover:border-[#0F766E] py-1 transition-colors cursor-pointer whitespace-nowrap shrink-0"
            >
              {t('navDashboard')}
            </button>
          )}
        </nav>

        {/* Zone 3: Language switcher, quiet auth link, and single primary action */}
        <div className="flex items-center gap-3 shrink-0">
          <div className="relative">
            <button
              type="button"
              onClick={() => setLangMenuOpen(!langMenuOpen)}
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-slate-200 hover:border-slate-300 bg-white text-slate-700 hover:text-[#0F2942] text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] cursor-pointer whitespace-nowrap shrink-0"
              aria-label={t('navLanguage')}
              aria-expanded={langMenuOpen}
            >
              <Globe className="w-3.5 h-3.5 text-slate-500 shrink-0" />
              <span>{currentLangObj.nativeName}</span>
              <ChevronDown
                className={`w-3.5 h-3.5 text-slate-400 transition-transform ${
                  langMenuOpen ? 'rotate-180' : ''
                }`}
              />
            </button>

            {langMenuOpen && (
              <>
                <div
                  className="fixed inset-0 z-40"
                  onClick={() => setLangMenuOpen(false)}
                  aria-hidden="true"
                />
                <div
                  className="absolute end-0 mt-2 w-64 rounded-lg bg-white border border-slate-200 shadow-lg py-1 z-50 max-h-[75vh] overflow-y-auto"
                  role="menu"
                >
                  <div className="px-3 py-2 border-b border-slate-100 flex items-center justify-between gap-2">
                    <span className="text-[11px] font-medium text-slate-500">
                      {t('navLanguage')} (14)
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setLangMenuOpen(false);
                        openLanguageModal();
                      }}
                      className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#0F2942] hover:underline cursor-pointer"
                    >
                      <Search className="w-3 h-3" />
                      <span>{t('langPreviewTitle')}</span>
                    </button>
                  </div>

                  {supportedLanguages.map((langOpt) => {
                    const isSelected = langOpt.code === language;
                    return (
                      <button
                        key={langOpt.code}
                        type="button"
                        onClick={() => {
                          setLanguage(langOpt.code);
                          setLangMenuOpen(false);
                        }}
                        className={`w-full flex items-center justify-between px-3 py-2 text-start text-xs transition-colors cursor-pointer ${
                          isSelected
                            ? 'bg-slate-100 text-[#0F2942] font-semibold'
                            : 'text-slate-700 hover:bg-slate-50'
                        }`}
                        role="menuitem"
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          <span className="text-[11px] font-medium uppercase text-slate-400 w-6">
                            {langOpt.code}
                          </span>
                          <div className="truncate">
                            <div className="leading-tight font-medium">
                              {langOpt.nativeName}
                            </div>
                            <div className="text-[11px] text-slate-500">
                              {langOpt.name}
                            </div>
                          </div>
                        </div>
                        {langOpt.code === 'kn' && !isSelected && (
                          <span className="text-[10px] font-medium text-[#0F766E]">
                            {t('langPriorityTag')}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </>
            )}
          </div>

          {user ? (
            <div className="hidden sm:flex items-center gap-2">
              <button
                type="button"
                onClick={() => handleNavClick('dashboard-section')}
                className="text-xs font-semibold text-[#0F2942] hover:underline max-w-[100px] truncate cursor-pointer whitespace-nowrap"
              >
                {user.full_name}
              </button>
              <button
                type="button"
                onClick={signOut}
                className="p-1.5 rounded-md text-slate-500 hover:text-red-700 hover:bg-red-50 transition-colors cursor-pointer"
                title={t('navLogout')}
                aria-label={t('navLogout')}
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => openAuthModal('login')}
              className="hidden sm:inline-flex items-center text-xs font-semibold text-slate-700 hover:text-[#0F2942] px-2 py-1.5 transition-colors cursor-pointer whitespace-nowrap shrink-0"
            >
              {t('navLogin')}
            </button>
          )}

          <button
            type="button"
            onClick={onTriggerAskAi}
            className="px-4 py-2 rounded-md bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-xs transition-colors cursor-pointer whitespace-nowrap shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] focus-visible:ring-offset-2"
          >
            {t('ctaAskAi')}
          </button>

          <button
            type="button"
            onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
            className="lg:hidden p-1.5 rounded-md text-slate-600 hover:text-[#0F2942] hover:bg-slate-100 cursor-pointer"
            aria-label="Toggle menu"
          >
            {mobileMenuOpen ? <X className="w-5 h-5" /> : <Menu className="w-5 h-5" />}
          </button>
        </div>
      </div>

      {/* Mobile Drawer Menu */}
      {mobileMenuOpen && (
        <div className="lg:hidden bg-white border-b border-slate-200 px-4 pt-3 pb-5 space-y-3 shadow-sm">
          <div className="grid grid-cols-2 gap-1.5">
            {[
              { id: 'loans-section', label: t('navLoans') },
              { id: 'eligibility-section', label: t('navEligibility') },
              { id: 'compare-section', label: t('navCompare') },
              { id: 'emi-section', label: t('navEmi') },
              { id: 'documents-section', label: t('navDocuments') },
              { id: 'roadmap-section', label: t('navRoadmap') },
            ].map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => handleNavClick(item.id)}
                className="text-start px-3 py-2.5 rounded-md text-slate-700 text-xs font-medium hover:bg-slate-100 hover:text-[#0F2942] transition-colors cursor-pointer"
              >
                {item.label}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 pt-3 border-t border-slate-100">
            {user ? (
              <>
                <button
                  type="button"
                  onClick={() => handleNavClick('dashboard-section')}
                  className="flex-1 py-2.5 rounded-md bg-[#0F2942] text-white text-xs font-semibold cursor-pointer"
                >
                  {t('navDashboard')}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    signOut();
                    setMobileMenuOpen(false);
                  }}
                  className="px-4 py-2.5 rounded-md border border-slate-200 text-red-700 text-xs font-semibold cursor-pointer"
                >
                  {t('navLogout')}
                </button>
              </>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    openAuthModal('login');
                  }}
                  className="flex-1 py-2.5 rounded-md border border-slate-300 text-[#0F2942] text-xs font-semibold cursor-pointer"
                >
                  {t('navLogin')}
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMobileMenuOpen(false);
                    openAuthModal('signup');
                  }}
                  className="flex-1 py-2.5 rounded-md bg-slate-100 text-[#0F2942] text-xs font-semibold cursor-pointer"
                >
                  {t('navSignup')}
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </header>
  );
};
