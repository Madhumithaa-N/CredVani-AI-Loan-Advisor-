import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Language, LoanCategory } from '../types';
import { LOAN_PRODUCTS } from '../data/loanData';
import {
  Accessibility,
  ArrowRight,
  Briefcase,
  Building2,
  Car,
  Coins,
  CreditCard,
  ExternalLink,
  GraduationCap,
  HeartHandshake,
  Home,
  Sprout,
  UserCheck,
} from 'lucide-react';

interface LoanTypeCardsProps {
  currentLanguage?: Language;
  onSelectEmiLoan: (loanId: LoanCategory, defaultRate: number) => void;
  onSelectEligibilityLoan: (loanId: LoanCategory) => void;
  onAskAiAboutLoan: (loanTitle: string) => void;
}

const LOAN_ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
  Home,
  UserCheck,
  GraduationCap,
  Car,
  Briefcase,
  Coins,
  Building2,
  CreditCard,
  HeartHandshake,
  Accessibility,
  Sprout,
};

export const LoanTypeCards: React.FC<LoanTypeCardsProps> = ({
  onSelectEmiLoan,
  onSelectEligibilityLoan,
  onAskAiAboutLoan,
}) => {
  const { t } = useTranslation();
  const [activeFilter, setActiveFilter] = useState<
    'all' | 'property' | 'retail' | 'inclusion'
  >('all');

  const filteredLoans = LOAN_PRODUCTS.filter((product) => {
    if (activeFilter === 'all') return true;
    if (activeFilter === 'property')
      return ['home', 'lap', 'gold'].includes(product.id);
    if (activeFilter === 'retail')
      return ['personal', 'vehicle', 'education', 'credit_line'].includes(product.id);
    if (activeFilter === 'inclusion')
      return ['business', 'women', 'disability', 'agriculture'].includes(product.id);
    return true;
  });

  const filterTabs = [
    { id: 'all' as const, label: `${t('loansFilterAll')} (${LOAN_PRODUCTS.length})` },
    { id: 'property' as const, label: t('loansFilterProperty') },
    { id: 'retail' as const, label: t('loansFilterRetail') },
    { id: 'inclusion' as const, label: t('loansFilterInclusion') },
  ];

  return (
    <section
      id="loans-section"
      className="py-16 sm:py-20 bg-white border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Section Heading */}
        <div className="max-w-2xl mb-8">
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight [text-wrap:balance]">
            {t('loansTitle')}
          </h2>
          <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
            {t('loansSubtitle')}
          </p>
        </div>

        {/* Clean Full-Width Underline Filter Tabs (never clips or scrolls) */}
        <div
          className="flex flex-wrap items-center gap-x-7 gap-y-2 border-b border-slate-200 mb-10"
          role="tablist"
          aria-label={t('loansTitle')}
        >
          {filterTabs.map((tab) => {
            const isActive = activeFilter === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setActiveFilter(tab.id)}
                className={`pb-3 text-sm font-medium border-b-2 -mb-px transition-colors cursor-pointer whitespace-nowrap ${
                  isActive
                    ? 'border-[#0F2942] text-[#0F2942] font-semibold'
                    : 'border-transparent text-slate-500 hover:text-[#111827] hover:border-slate-300'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        {/* Open Hairline Editorial Directory Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-x-10 gap-y-10">
          {filteredLoans.map((loan) => {
            const localizedTitle = t(loan.titleKey);
            const localizedDesc = t(loan.descKey);
            const Icon = LOAN_ICON_MAP[loan.iconName] || Home;

            return (
              <article
                key={loan.id}
                className="group flex flex-col justify-between border-t-2 border-slate-200 hover:border-[#0F2942] pt-5 pb-1 transition-colors"
              >
                <div>
                  <div className="flex items-start justify-between gap-4 mb-3">
                    <div className="flex items-center gap-3 min-w-0">
                      <span
                        className="w-9 h-9 rounded-lg bg-slate-100 text-[#0F2942] flex items-center justify-center shrink-0"
                        aria-hidden="true"
                      >
                        <Icon className="w-[18px] h-[18px]" />
                      </span>
                      <h3 className="text-[17px] font-semibold text-[#0F2942] leading-snug tracking-tight">
                        {localizedTitle}
                      </h3>
                    </div>

                    <div className="text-end shrink-0">
                      <div className="text-xl font-bold tabular-nums text-[#0F766E] leading-none">
                        {loan.interestRateMin}%
                      </div>
                      <div className="text-[11px] text-slate-500 mt-1">
                        {t('pAnn')}
                      </div>
                    </div>
                  </div>

                  <p className="text-sm text-slate-600 leading-relaxed">
                    {localizedDesc}
                  </p>

                  {/* Inline Loan Terms */}
                  <dl className="mt-4 flex items-center gap-8 text-sm">
                    <div>
                      <dt className="text-xs text-slate-500">
                        {t('maxAmountLabel')}
                      </dt>
                      <dd className="font-semibold tabular-nums text-[#111827] mt-0.5">
                        {loan.maxAmount}
                      </dd>
                    </div>
                    <div>
                      <dt className="text-xs text-slate-500">
                        {t('maxTenureLabel')}
                      </dt>
                      <dd className="font-semibold tabular-nums text-[#111827] mt-0.5">
                        {loan.maxTenure}
                      </dd>
                    </div>
                  </dl>
                </div>

                {/* Clear Action Hierarchy */}
                <div className="mt-5 pt-4 border-t border-slate-100 space-y-3">
                  <div className="flex items-center justify-between gap-3">
                    <button
                      type="button"
                      onClick={() => onSelectEmiLoan(loan.id, loan.interestRateMin)}
                      className="text-sm font-medium text-slate-700 hover:text-[#0F2942] underline decoration-slate-300 underline-offset-4 hover:decoration-[#0F2942] transition-colors cursor-pointer whitespace-nowrap"
                    >
                      {t('calcEmiBtn')}
                    </button>

                    <button
                      type="button"
                      onClick={() => onSelectEligibilityLoan(loan.id)}
                      className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0F2942] hover:text-[#0F766E] transition-colors cursor-pointer whitespace-nowrap"
                    >
                      <span>{t('checkEligibilityBtn')}</span>
                      <ArrowRight className="w-4 h-4 transition-transform group-hover:translate-x-0.5" />
                    </button>
                  </div>

                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <a
                      href={loan.officialUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 hover:text-[#0F2942] transition-colors"
                    >
                      <span>{t('officialSourceLabel')}</span>
                      <ExternalLink className="w-3 h-3" />
                    </a>

                    <button
                      type="button"
                      onClick={() => onAskAiAboutLoan(localizedTitle)}
                      className="hover:text-[#0F766E] font-medium transition-colors cursor-pointer"
                    >
                      {t('ctaAskAi')}
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      </div>
    </section>
  );
};
