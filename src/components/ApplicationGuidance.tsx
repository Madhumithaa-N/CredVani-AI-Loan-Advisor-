import React from 'react';
import { useTranslation } from 'react-i18next';
import { Language } from '../types';
import { APPLICATION_ROADMAP_STEPS } from '../data/loanData';
import { ArrowRight } from 'lucide-react';

interface ApplicationGuidanceProps {
  currentLanguage?: Language;
  onAskAiGuidance: (topic: string) => void;
}

export const ApplicationGuidance: React.FC<ApplicationGuidanceProps> = ({
  onAskAiGuidance,
}) => {
  const { t } = useTranslation();

  const pitfalls = [
    {
      title: 'Multiple Simultaneous Hard Credit Inquiries',
      risk: 'Triggers multiple bureau pulls dropping CIBIL score.',
      solution: 'Run CredVani AI soft pre-check first, then apply to 1–2 lenders.',
    },
    {
      title: 'High Credit Card Utilization (>30%)',
      risk: 'Signals high credit dependence to bank risk engines.',
      solution: 'Pay balances below 30% one billing cycle before applying.',
    },
    {
      title: 'Unexplained Cash Deposits in Statements',
      risk: 'Underwriters flag untraceable cash inflows.',
      solution: 'Maintain a clean 6-month digital banking trail.',
    },
    {
      title: 'Mismatched KYC Spelling Across Documents',
      risk: 'Automatic CERSAI / PAN-Aadhaar node rejection.',
      solution: 'Ensure identical character-for-character spelling across PAN, Aadhaar & Bank.',
    },
  ];

  return (
    <section
      id="roadmap-section"
      className="py-16 sm:py-20 bg-[#F8F9FA] border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="max-w-2xl mb-10">
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight">
            {t('roadmapTitle')}
          </h2>
          <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
            {t('roadmapSubtitle')}
          </p>
        </div>

        {/* Open 5-Step Editorial Timeline */}
        <ol className="grid grid-cols-1 md:grid-cols-5 gap-x-7 gap-y-8">
          {APPLICATION_ROADMAP_STEPS.map((step) => (
            <li
              key={step.step}
              className="border-t-2 border-[#0F2942]/80 pt-5 flex flex-col justify-between"
            >
              <div>
                <div className="flex items-baseline justify-between gap-2 mb-3">
                  <span className="font-display text-2xl font-semibold text-[#0F2942] tabular-nums">
                    0{step.step}
                  </span>
                  <span className="text-xs font-medium text-[#0F766E]">
                    {step.timeline}
                  </span>
                </div>

                <h3 className="text-[15px] font-semibold text-[#111827] mb-2 leading-snug">
                  {step.title}
                </h3>

                <p className="text-xs sm:text-[13px] text-slate-600 leading-relaxed mb-4">
                  {step.action}
                </p>
              </div>

              <div className="pt-3 border-t border-slate-200 text-xs leading-relaxed text-slate-600">
                <strong className="text-[#B45309] font-semibold">
                  {t('aiTipTitle')}:{' '}
                </strong>
                <span>{step.tip}</span>
              </div>
            </li>
          ))}
        </ol>

        <div className="mt-16 pt-12 border-t border-slate-200">
          <h3 className="font-display text-2xl sm:text-3xl font-semibold text-[#0F2942] tracking-tight mb-8">
            {t('rejectionPitfallsTitle')}
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-x-12 gap-y-8">
            {pitfalls.map((pitfall, i) => (
              <div
                key={i}
                className="border-t border-slate-300 pt-5 flex flex-col gap-2"
              >
                <h4 className="text-[15px] font-semibold text-[#0F2942]">
                  {pitfall.title}
                </h4>
                <p className="text-xs sm:text-[13px] text-slate-600 leading-relaxed">
                  <span className="text-[#B91C1C] font-semibold">{t('riskLabel')}: </span>
                  {pitfall.risk}
                </p>
                <p className="text-xs sm:text-[13px] text-slate-700 leading-relaxed">
                  <strong className="font-semibold text-[#047857]">{t('fixLabel')}: </strong>
                  {pitfall.solution}
                </p>
              </div>
            ))}
          </div>

          <div className="mt-10">
            <button
              type="button"
              onClick={() => onAskAiGuidance(t('roadmapSubtitle'))}
              className="inline-flex items-center gap-2 text-sm font-semibold text-[#0F2942] bg-white hover:bg-slate-50 border border-slate-300 px-5 py-2.5 rounded-md transition-colors cursor-pointer"
            >
              <span>{t('ctaAskAi')}</span>
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
};
