import React, { useState, useMemo, useId } from 'react';
import { useTranslation } from 'react-i18next';
import { Language } from '../types';
import { ArrowRight } from 'lucide-react';

interface EmiCalculatorProps {
  currentLanguage?: Language;
  presetAmount?: number;
  presetRate?: number;
  presetTenureYears?: number;
  onAskAiLoanQuestion: (question: string) => void;
}

export const EmiCalculator: React.FC<EmiCalculatorProps> = ({
  presetAmount = 3500000,
  presetRate = 8.5,
  presetTenureYears = 20,
  onAskAiLoanQuestion,
}) => {
  const { t } = useTranslation();
  const loanAmountInputId = useId();
  const interestRateInputId = useId();
  const tenureInputId = useId();

  const [loanAmount, setLoanAmount] = useState<number>(presetAmount);
  const [interestRate, setInterestRate] = useState<number>(presetRate);
  const [tenureYears, setTenureYears] = useState<number>(presetTenureYears);
  const [tenureType, setTenureType] = useState<'years' | 'months'>('years');
  const [extraPrepaymentMonthly, setExtraPrepaymentMonthly] = useState<number>(2500);

  React.useEffect(() => {
    if (presetAmount) setLoanAmount(presetAmount);
    if (presetRate) setInterestRate(presetRate);
    if (presetTenureYears) setTenureYears(presetTenureYears);
  }, [presetAmount, presetRate, presetTenureYears]);

  const calculation = useMemo(() => {
    const totalMonths = tenureType === 'years' ? tenureYears * 12 : tenureYears;
    const monthlyRate = interestRate / (12 * 100);

    if (loanAmount <= 0 || totalMonths <= 0) {
      return {
        monthlyEmi: 0,
        totalInterest: 0,
        totalPayable: 0,
        principalPct: 100,
        interestPct: 0,
        savedInterestWithPrepayment: 0,
        savedMonthsWithPrepayment: 0,
      };
    }

    const emi = Math.round(
      (loanAmount * monthlyRate * Math.pow(1 + monthlyRate, totalMonths)) /
        (Math.pow(1 + monthlyRate, totalMonths) - 1)
    );

    const totalPayable = emi * totalMonths;
    const totalInterest = Math.max(0, totalPayable - loanAmount);
    const principalPct = Math.round((loanAmount / totalPayable) * 100);
    const interestPct = 100 - principalPct;

    let balance = loanAmount;
    let monthsWithPrepay = 0;
    let totalInterestWithPrepay = 0;
    const acceleratedEmi = emi + extraPrepaymentMonthly;

    while (balance > 0 && monthsWithPrepay < 600) {
      const monthInterest = balance * monthlyRate;
      totalInterestWithPrepay += monthInterest;
      const principalPaid = acceleratedEmi - monthInterest;
      balance -= principalPaid;
      monthsWithPrepay++;
    }

    const savedMonths = Math.max(0, totalMonths - monthsWithPrepay);
    const savedInterest = Math.max(0, totalInterest - Math.round(totalInterestWithPrepay));

    return {
      monthlyEmi: emi,
      totalInterest,
      totalPayable,
      principalPct,
      interestPct,
      savedInterestWithPrepayment: savedInterest,
      savedMonthsWithPrepayment: savedMonths,
    };
  }, [loanAmount, interestRate, tenureYears, tenureType, extraPrepaymentMonthly]);

  const amortizationPreview = useMemo(() => {
    const schedule: {
      year: number;
      openingBalance: number;
      principalPaid: number;
      interestPaid: number;
      closingBalance: number;
    }[] = [];
    const monthlyRate = interestRate / (12 * 100);
    let balance = loanAmount;
    const emi = calculation.monthlyEmi;

    for (let yr = 1; yr <= Math.min(5, tenureYears); yr++) {
      let yrPrincipal = 0;
      let yrInterest = 0;
      const opening = balance;

      for (let m = 1; m <= 12; m++) {
        if (balance <= 0) break;
        const interest = balance * monthlyRate;
        const principal = emi - interest;
        yrInterest += interest;
        yrPrincipal += principal;
        balance = Math.max(0, balance - principal);
      }

      schedule.push({
        year: yr,
        openingBalance: Math.round(opening),
        principalPaid: Math.round(yrPrincipal),
        interestPaid: Math.round(yrInterest),
        closingBalance: Math.round(balance),
      });
    }

    return schedule;
  }, [loanAmount, interestRate, tenureYears, calculation.monthlyEmi]);

  const formatIndianCurrency = (num: number) => {
    if (num >= 10000000) return `₹${(num / 10000000).toFixed(2)} Cr`;
    if (num >= 100000) return `₹${(num / 100000).toFixed(2)} L`;
    return `₹${num.toLocaleString('en-IN')}`;
  };

  return (
    <section
      id="emi-section"
      className="py-14 sm:py-18 bg-[#F8F9FA] border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="max-w-2xl mb-10">
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight">
            {t('emiTitle')}
          </h2>
          <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
            {t('emiSubtitle')}
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-8 items-start">
          {/* Controls */}
          <div className="lg:col-span-7 space-y-6">
            <div>
              <div className="flex items-center justify-between mb-2">
                <label htmlFor={loanAmountInputId} className="text-sm font-medium text-slate-700">
                  {t('loanAmountLabel')}
                </label>
                <div className="text-base font-semibold text-[#0F2942] tabular-nums">
                  {formatIndianCurrency(loanAmount)}
                </div>
              </div>
              <input
                id={loanAmountInputId}
                type="range"
                min="50000"
                max="20000000"
                step="50000"
                value={loanAmount}
                onChange={(e) => setLoanAmount(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <label htmlFor={interestRateInputId} className="text-sm font-medium text-slate-700">
                  {t('interestRateSliderLabel')}
                </label>
                <div className="text-base font-semibold text-[#0F2942] tabular-nums">
                  {interestRate}%{' '}
                  <span className="text-xs font-normal text-slate-500">{t('pAnn')}</span>
                </div>
              </div>
              <input
                id={interestRateInputId}
                type="range"
                min="4.0"
                max="20.0"
                step="0.05"
                value={interestRate}
                onChange={(e) => setInterestRate(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
            </div>

            <div>
              <div className="flex items-center justify-between mb-2">
                <label htmlFor={tenureInputId} className="text-sm font-medium text-slate-700">
                  {t('tenureSliderLabel')}
                </label>
                <div className="flex items-center gap-3">
                  <div className="text-base font-semibold text-[#0F2942] tabular-nums">
                    {tenureYears} {tenureType === 'years' ? t('years') : t('months')}
                  </div>
                  <div className="flex items-center p-0.5 bg-slate-100 rounded-md text-xs">
                    <button
                      type="button"
                      onClick={() => setTenureType('years')}
                      className={`px-2.5 py-1 rounded cursor-pointer font-medium transition-colors ${
                        tenureType === 'years'
                          ? 'bg-white text-[#0F2942] shadow-xs font-semibold'
                          : 'text-slate-600'
                      }`}
                    >
                      {t('years')}
                    </button>
                    <button
                      type="button"
                      onClick={() => setTenureType('months')}
                      className={`px-2.5 py-1 rounded cursor-pointer font-medium transition-colors ${
                        tenureType === 'months'
                          ? 'bg-white text-[#0F2942] shadow-xs font-semibold'
                          : 'text-slate-600'
                      }`}
                    >
                      {t('months')}
                    </button>
                  </div>
                </div>
              </div>
              <input
                id={tenureInputId}
                type="range"
                min={tenureType === 'years' ? 1 : 6}
                max={tenureType === 'years' ? 30 : 360}
                value={tenureYears}
                onChange={(e) => setTenureYears(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
            </div>

            {/* Optional Monthly Prepayment */}
            <div className="pt-5 border-t border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-sm font-medium text-slate-700">{t('prepaymentTip')}</span>
                <span className="text-sm tabular-nums font-semibold text-[#0F766E]">
                  +₹{extraPrepaymentMonthly.toLocaleString('en-IN')}
                </span>
              </div>
              <input
                type="range"
                min="0"
                max="25000"
                step="500"
                value={extraPrepaymentMonthly}
                onChange={(e) => setExtraPrepaymentMonthly(Number(e.target.value))}
                className="w-full cursor-pointer"
              />
              {extraPrepaymentMonthly > 0 && calculation.savedMonthsWithPrepayment > 0 && (
                <div className="mt-3 flex items-center justify-between text-xs text-slate-700 bg-emerald-50 border border-emerald-200 rounded-md px-3.5 py-2.5">
                  <span>
                    {(calculation.savedMonthsWithPrepayment / 12).toFixed(1)} {t('years')}
                  </span>
                  <strong className="tabular-nums text-[#047857]">
                    -₹{(calculation.savedInterestWithPrepayment / 100000).toFixed(2)} L
                  </strong>
                </div>
              )}
            </div>
          </div>

          {/* Summary Column */}
          <div className="lg:col-span-5 bg-white border border-slate-200 border-t-2 border-t-[#0F2942] rounded-b-xl p-6 sm:p-7 space-y-5">
            <div>
              <span className="text-xs font-medium text-slate-500 block">
                {t('monthlyEmiLabel')}
              </span>
              <div className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tabular-nums tracking-tight mt-1">
                ₹{calculation.monthlyEmi.toLocaleString('en-IN')}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4 pt-4 border-t border-slate-200 text-xs">
              <div>
                <span className="text-slate-500 block">{t('principalAmountLabel')}</span>
                <span className="text-base font-semibold text-[#0F2942] tabular-nums block mt-0.5">
                  {formatIndianCurrency(loanAmount)}
                </span>
                <span className="text-xs tabular-nums text-slate-500">
                  {calculation.principalPct}%
                </span>
              </div>

              <div>
                <span className="text-slate-500 block">{t('totalInterestLabel')}</span>
                <span className="text-base font-semibold text-[#B45309] tabular-nums block mt-0.5">
                  {formatIndianCurrency(calculation.totalInterest)}
                </span>
                <span className="text-xs tabular-nums text-slate-500">
                  {calculation.interestPct}%
                </span>
              </div>
            </div>

            <div className="pt-4 border-t border-slate-200 flex items-center justify-between text-sm">
              <span className="text-slate-600">{t('totalPayableLabel')}</span>
              <span className="font-semibold text-[#0F2942] tabular-nums">
                {formatIndianCurrency(calculation.totalPayable)}
              </span>
            </div>

            <div>
              <div className="text-xs font-medium text-slate-600 mb-2">
                {t('principalVsInterest')}
              </div>
              <div className="h-2.5 w-full rounded-sm bg-slate-200 flex overflow-hidden">
                <div
                  style={{ width: `${calculation.principalPct}%` }}
                  className="bg-[#0F2942] transition-all duration-300"
                />
                <div
                  style={{ width: `${calculation.interestPct}%` }}
                  className="bg-[#D97706] transition-all duration-300"
                />
              </div>
              <div className="flex items-center justify-between text-xs text-slate-600 mt-2">
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-xs bg-[#0F2942]" />
                  <span>{t('principalAmountLabel')}</span>
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="w-2.5 h-2.5 rounded-xs bg-[#D97706]" />
                  <span>{t('totalInterestLabel')}</span>
                </span>
              </div>
            </div>

            <button
              type="button"
              onClick={() =>
                onAskAiLoanQuestion(
                  `${t('loanAmountLabel')}: ₹${(loanAmount / 100000).toFixed(1)}L, ${interestRate}%`
                )
              }
              className="w-full inline-flex items-center justify-center gap-2 py-2.5 px-4 rounded-md bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-xs transition-colors cursor-pointer"
            >
              <span>{t('ctaAskAi')}</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Amortization Schedule Table */}
        <div className="mt-10 pt-8 border-t border-slate-200">
          <h3 className="text-base font-semibold text-[#0F2942] mb-4">
            {t('amortizationTitle')}
          </h3>

          <div className="overflow-x-auto border-t border-b border-slate-200">
            <table className="w-full text-start text-sm border-collapse">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500 text-xs font-medium">
                  <th className="py-3 pe-4 text-start">{t('colYear')}</th>
                  <th className="py-3 px-4 text-end">{t('colOpening')}</th>
                  <th className="py-3 px-4 text-end">{t('colPrincipal')}</th>
                  <th className="py-3 px-4 text-end">{t('colInterest')}</th>
                  <th className="py-3 ps-4 text-end">{t('colClosing')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 tabular-nums text-slate-700">
                {amortizationPreview.map((row) => (
                  <tr key={row.year} className="hover:bg-slate-50/80 transition-colors">
                    <td className="py-3 px-4 font-semibold text-[#0F2942] text-start">{row.year}</td>
                    <td className="py-3 px-4 text-end">₹{row.openingBalance.toLocaleString('en-IN')}</td>
                    <td className="py-3 px-4 text-end text-[#0F766E] font-medium">
                      ₹{row.principalPaid.toLocaleString('en-IN')}
                    </td>
                    <td className="py-3 px-4 text-end text-[#B45309] font-medium">
                      ₹{row.interestPaid.toLocaleString('en-IN')}
                    </td>
                    <td className="py-3 px-4 text-end font-semibold text-[#0F2942]">
                      ₹{row.closingBalance.toLocaleString('en-IN')}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>
  );
};
