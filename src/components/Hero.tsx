import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Language } from '../types';
import { ArrowRight, Landmark } from 'lucide-react';

interface HeroProps {
  currentLanguage?: Language;
  onAskAiClick: () => void;
  onExploreLoansClick: () => void;
}

const HERO_IMAGE_PATH = '/src/assets/images/credvani_hero_editorial_1797760728243.jpg';

export const Hero: React.FC<HeroProps> = ({
  onAskAiClick,
  onExploreLoansClick,
}) => {
  const { t } = useTranslation();
  const [imgFailed, setImgFailed] = useState(false);

  return (
    <section className="bg-white border-b border-slate-200 text-[#111827]">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 pt-10 pb-12 sm:pt-14 sm:pb-16">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-stretch">
          {/* Left Column: Calm Editorial Proposition & Actions */}
          <div className="lg:col-span-6 flex flex-col justify-center space-y-6">
            <div className="text-xs font-medium text-[#0F766E]">
              {t('heroBadge')}
              <span aria-hidden="true" className="mx-2 text-slate-300">·</span>
              <span className="text-slate-500">{t('zeroCibilNote')}</span>
            </div>

            <h1 className="font-display text-3xl sm:text-4xl lg:text-[46px] font-semibold tracking-tight text-[#0F2942] leading-[1.15] [text-wrap:balance]">
              <span>{t('heroHeadlinePart1')} </span>
              <span className="text-[#0F766E]">{t('heroHeadlinePart2')}</span>{' '}
              <span>{t('heroHeadlinePart3')}</span>
            </h1>

            <p className="text-[15px] sm:text-base text-slate-600 leading-relaxed max-w-[60ch]">
              {t('heroSubtext')}
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-2">
              <button
                type="button"
                onClick={onAskAiClick}
                className="inline-flex items-center gap-2 px-6 py-3 rounded-md bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-sm transition-colors cursor-pointer group focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] focus-visible:ring-offset-2"
              >
                <span>{t('ctaAskAi')}</span>
                <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-0.5" />
              </button>

              <button
                type="button"
                onClick={onExploreLoansClick}
                className="inline-flex items-center gap-2 px-6 py-3 rounded-md bg-white hover:bg-slate-50 text-[#0F2942] font-semibold text-sm border border-slate-300 hover:border-slate-400 transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] focus-visible:ring-offset-2"
              >
                <span>{t('ctaExploreLoans')}</span>
              </button>
            </div>
          </div>

          {/* Right Column: Authentic Documentary Editorial Photography */}
          <div className="lg:col-span-6 flex">
            <div className="relative w-full aspect-[4/3] lg:aspect-auto lg:h-full min-h-[280px] lg:min-h-[380px] rounded-lg overflow-hidden border border-slate-200 bg-slate-100">
              {!imgFailed ? (
                <img
                  src={HERO_IMAGE_PATH}
                  alt="Indian homebuyers reviewing loan options with a financial advisor at a sunlit table"
                  referrerPolicy="no-referrer"
                  onError={() => setImgFailed(true)}
                  className="w-full h-full object-cover object-center"
                />
              ) : (
                <div className="w-full h-full flex flex-col items-center justify-center p-8 text-center bg-gradient-to-br from-slate-100 to-slate-200 text-slate-600">
                  <Landmark className="w-10 h-10 text-[#0F2942] mb-3" />
                  <p className="font-display text-lg font-semibold text-[#0F2942]">
                    {t('brandName')}
                  </p>
                  <p className="text-xs text-slate-500 mt-1 max-w-xs">
                    {t('heroBadge')}
                  </p>
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Full-Width 4-Column Unboxed Key Figures Row */}
        <div className="mt-12 pt-8 border-t border-slate-200 grid grid-cols-2 lg:grid-cols-4 gap-y-6 lg:gap-y-0 lg:divide-x divide-slate-200">
          <div className="lg:pe-8">
            <div className="font-display text-3xl sm:text-4xl font-semibold tabular-nums text-[#0F2942] tracking-tight">
              {t('heroStat1Value')}
            </div>
            <div className="text-xs sm:text-[13px] text-slate-500 mt-1.5">
              {t('heroStat1Label')}
            </div>
          </div>

          <div className="lg:px-8">
            <div className="font-display text-3xl sm:text-4xl font-semibold tabular-nums text-[#0F766E] tracking-tight">
              {t('heroStat2Value')}
            </div>
            <div className="text-xs sm:text-[13px] text-slate-500 mt-1.5">
              {t('heroStat2Label')}
            </div>
          </div>

          <div className="lg:px-8">
            <div className="font-display text-3xl sm:text-4xl font-semibold tabular-nums text-[#0F2942] tracking-tight">
              {t('heroStat3Value')}
            </div>
            <div className="text-xs sm:text-[13px] text-slate-500 mt-1.5">
              {t('heroStat3Label')}
            </div>
          </div>

          <div className="lg:ps-8">
            <div className="font-display text-3xl sm:text-4xl font-semibold tabular-nums text-[#0F2942] tracking-tight">
              {t('heroStat4Value')}
            </div>
            <div className="text-xs sm:text-[13px] text-slate-500 mt-1.5">
              {t('heroStat4Label')}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
