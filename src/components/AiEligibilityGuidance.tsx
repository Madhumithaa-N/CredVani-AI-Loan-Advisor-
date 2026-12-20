import React, { useState, useId } from 'react';
import { useTranslation } from 'react-i18next';
import { Language, LoanCategory, EmploymentType } from '../types';
import {
  AlertTriangle,
  CheckCircle2,
  ArrowRight,
  Calculator,
} from 'lucide-react';

interface AiEligibilityGuidanceProps {
  currentLanguage?: Language;
  preSelectedLoanCategory?: LoanCategory;
  onNavigateToEmi: (amount: number, tenureYears: number) => void;
  onAskAiWithContext: (prompt: string) => void;
}

export const AiEligibilityGuidance: React.FC<AiEligibilityGuidanceProps> = ({
  preSelectedLoanCategory = 'home',
  onNavigateToEmi,
  onAskAiWithContext,
}) => {
  const { t } = useTranslation();
  const incomeInputId = useId();
  const existingEmiInputId = useId();
  const cibilInputId = useId();
  const tenureInputId = useId();

  const [monthlyIncome, setMonthlyIncome] = useState<number>(75000);
  const [existingEmis, setExistingEmis] = useState<number>(12000);
  const [cibilScore, setCibilScore] = useState<number>(760);
  const [employmentType, setEmploymentType] = useState<EmploymentType>('salaried');
  const [loanCategory, setLoanCategory] = useState<LoanCategory>(preSelectedLoanCategory);
  const [tenureYears, setTenureYears] = useState<number>(20);

  React.useEffect(() => {
    if (preSelectedLoanCategory) {
      setLoanCategory(preSelectedLoanCategory);
    }
  }, [preSelectedLoanCategory]);

  const EMPLOYMENT_OPTIONS: { id: EmploymentType; label: string }[] = [
    { id: 'salaried', label: t('salaried') },
    { id: 'self_employed', label: t('selfEmployed') },
    { id: 'business', label: t('businessOwner') },
    { id: 'freelancer', label: t('freelancer') },
    { id: 'gov_psu', label: t('govPsu') },
    { id: 'farmer', label: t('farmer') },
    { id: 'student', label: t('student') },
    { id: 'retired', label: t('retired') },
    { id: 'homemaker', label: t('homemaker') },
    { id: 'other', label: t('other') },
  ];

  let maxAllowedFoirPct = 50;
  if (employmentType === 'gov_psu') {
    maxAllowedFoirPct = monthlyIncome < 50000 ? 55 : monthlyIncome <= 100000 ? 60 : 65;
  } else if (employmentType === 'salaried') {
    maxAllowedFoirPct = monthlyIncome < 50000 ? 50 : monthlyIncome <= 100000 ? 55 : 60;
  } else if (employmentType === 'business' || employmentType === 'self_employed') {
    maxAllowedFoirPct = monthlyIncome < 60000 ? 45 : 55;
  } else if (employmentType === 'freelancer' || employmentType === 'retired' || employmentType === 'other') {
    maxAllowedFoirPct = 45;
  }

  const maxPermissibleTotalEmi = (monthlyIncome * maxAllowedFoirPct) / 100;
  const safeMonthlyEmiCapacity = Math.max(0, maxPermissibleTotalEmi - existingEmis);
  const currentFoir = monthlyIncome > 0 ? Math.round((existingEmis / monthlyIncome) * 100) : 0;

  let baseRate =
    loanCategory === 'home'
      ? 8.4
      : loanCategory === 'personal'
      ? 11.0
      : loanCategory === 'agriculture' || loanCategory === 'disability'
      ? 4.5
      : loanCategory === 'women'
      ? 8.25
      : 9.0;

  if (employmentType === 'gov_psu') {
    baseRate = Math.max(4.0, baseRate - 0.25);
  } else if (employmentType === 'farmer' && loanCategory === 'agriculture') {
    baseRate = 4.0;
  } else if (employmentType === 'homemaker' || employmentType === 'student') {
    baseRate = Math.max(4.0, baseRate - 0.05);
  }

  const monthlyRate = baseRate / (12 * 100);
  const totalMonths = tenureYears * 12;
  const factor = (1 - Math.pow(1 + monthlyRate, -totalMonths)) / monthlyRate;
  const rawMaxLoan = safeMonthlyEmiCapacity > 0 ? Math.round(safeMonthlyEmiCapacity * factor) : 0;

  let cibilMultiplier = cibilScore >= 780 ? 1.05 : cibilScore >= 720 ? 1.0 : cibilScore >= 650 ? 0.8 : 0.4;
  if (employmentType === 'gov_psu') cibilMultiplier *= 1.05;
  if (employmentType === 'student') cibilMultiplier = Math.max(0.9, cibilMultiplier);

  const finalMaxLoan = Math.round(rawMaxLoan * cibilMultiplier);

  let verdict: 'high' | 'moderate' | 'low' = 'high';
  if (cibilScore < 650 || currentFoir > 55 || safeMonthlyEmiCapacity <= 5000) {
    verdict = 'low';
  } else if (cibilScore < 720 || currentFoir > 45) {
    verdict = 'moderate';
  }

  const loanChoices: { id: LoanCategory; label: string; rate: string }[] = [
    { id: 'home', label: t('loanHomeTitle'), rate: '8.35%' },
    { id: 'personal', label: t('loanPersonalTitle'), rate: '10.5%' },
    { id: 'vehicle', label: t('loanVehicleTitle'), rate: '8.75%' },
    { id: 'education', label: t('loanEducationTitle'), rate: '8.15%' },
    { id: 'business', label: t('loanBusinessTitle'), rate: '9.25%' },
    { id: 'women', label: t('loanWomenTitle'), rate: '8.25%' },
    { id: 'disability', label: t('loanDisabilityTitle'), rate: '4.0%' },
    { id: 'agriculture', label: t('loanAgriTitle'), rate: '4.0%' },
  ];

  const selectedProfileLabel =
    EMPLOYMENT_OPTIONS.find((e) => e.id === employmentType)?.label || t('salaried');
  const selectedLoanLabel =
    loanChoices.find((l) => l.id === loanCategory)?.label || t('loanHomeTitle');

  return (
    <section
      id="eligibility-section"
      className="py-14 sm:py-18 bg-[#F8F9FA] border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="max-w-2xl mb-10">
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight">
            {t('eligibilityTitle')}
          </h2>
          <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
            {t('eligibilitySubtitle')}
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 lg:gap-12 items-start">
          {/* Left Column: Open Inputs */}
          <div className="lg:col-span-7 space-y-7">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-2.5">
                {t('selectEmploymentLabel')}
              </label>
              <div className="flex flex-wrap gap-2">
                {EMPLOYMENT_OPTIONS.map((item) => {
                  const isSelected = employmentType === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setEmploymentType(item.id)}
                      className={`px-3 py-1.5 rounded-md border text-xs font-medium transition-colors cursor-pointer ${
                        isSelected
                          ? 'bg-[#0F2942] text-white border-[#0F2942]'
                          : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                      }`}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="space-y-5 pt-2 border-t border-slate-100">
              <div>
                <div className="flex items-center justify-between mb-2">
                  <label htmlFor={incomeInputId} className="text-sm font-medium text-slate-700">
                    {t('monthlyIncome')}
                  </label>
                  <div className="text-base font-semibold text-[#0F2942] tabular-nums">
                    ₹{monthlyIncome.toLocaleString('en-IN')}
                  </div>
                </div>
                <input
                  id={incomeInputId}
                  type="range"
                  min="10000"
                  max="500000"
                  step="5000"
                  value={monthlyIncome}
                  onChange={(e) => setMonthlyIncome(Number(e.target.value))}
                  className="w-full cursor-pointer"
                />
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <label htmlFor={existingEmiInputId} className="text-sm font-medium text-slate-700">
                    {t('existingEmis')}
                  </label>
                  <div className="text-base font-semibold text-[#111827] tabular-nums">
                    ₹{existingEmis.toLocaleString('en-IN')}
                  </div>
                </div>
                <input
                  id={existingEmiInputId}
                  type="range"
                  min="0"
                  max="200000"
                  step="2000"
                  value={existingEmis}
                  onChange={(e) => setExistingEmis(Number(e.target.value))}
                  className="w-full cursor-pointer"
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-5">
                <div>
                  <div className="flex items-center justify-between mb-2">
                    <label htmlFor={cibilInputId} className="text-sm font-medium text-slate-700">
                      {t('cibilScore')}
                    </label>
                    <span
                      className={`text-sm font-semibold tabular-nums ${
                        cibilScore >= 750
                          ? 'text-[#047857]'
                          : cibilScore >= 680
                          ? 'text-[#B45309]'
                          : 'text-[#B91C1C]'
                      }`}
                    >
                      {cibilScore}
                    </span>
                  </div>
                  <input
                    id={cibilInputId}
                    type="range"
                    min="550"
                    max="850"
                    step="10"
                    value={cibilScore}
                    onChange={(e) => setCibilScore(Number(e.target.value))}
                    className="w-full cursor-pointer"
                  />
                </div>

                <div>
                  <div className="flex items-center justify-between mb-2">
                    <label htmlFor={tenureInputId} className="text-sm font-medium text-slate-700">
                      {t('desiredTenure')}
                    </label>
                    <span className="text-sm font-semibold text-[#111827] tabular-nums">
                      {tenureYears} {t('years')}
                    </span>
                  </div>
                  <input
                    id={tenureInputId}
                    type="range"
                    min="1"
                    max="30"
                    step="1"
                    value={tenureYears}
                    onChange={(e) => setTenureYears(Number(e.target.value))}
                    className="w-full cursor-pointer"
                  />
                </div>
              </div>
            </div>

            <div className="pt-4 border-t border-slate-100">
              <label className="block text-xs font-semibold text-slate-700 mb-2.5">
                {t('desiredLoanType')}
              </label>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                {loanChoices.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => setLoanCategory(item.id)}
                    className={`py-2 px-3 rounded-md border text-start transition-colors cursor-pointer ${
                      loanCategory === item.id
                        ? 'bg-[#0F2942] text-white border-[#0F2942]'
                        : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-50 hover:border-slate-300'
                    }`}
                  >
                    <div className="text-xs font-medium truncate">{item.label}</div>
                    <div
                      className={`text-xs tabular-nums mt-0.5 ${
                        loanCategory === item.id ? 'text-slate-200' : 'text-slate-500'
                      }`}
                    >
                      {item.rate}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Right Column: Estimate Summary */}
          <div className="lg:col-span-5 bg-white border border-slate-200 border-t-2 border-t-[#0F2942] rounded-b-xl p-6 sm:p-7">
            <div className="flex items-center justify-between gap-2 pb-4 border-b border-slate-100">
              <span className="text-xs font-semibold text-slate-600">
                {t('eligibilityScore')}
              </span>
              <span
                className={`inline-flex items-center gap-1.5 text-xs font-semibold ${
                  verdict === 'high'
                    ? 'text-[#047857]'
                    : verdict === 'moderate'
                    ? 'text-[#B45309]'
                    : 'text-[#B91C1C]'
                }`}
              >
                {verdict === 'high' ? (
                  <CheckCircle2 className="w-4 h-4" />
                ) : (
                  <AlertTriangle className="w-4 h-4" />
                )}
                <span>
                  {verdict === 'high'
                    ? t('aiVerdictHigh')
                    : verdict === 'moderate'
                    ? t('aiVerdictModerate')
                    : t('aiVerdictLow')}
                </span>
              </span>
            </div>

            <div className="py-6 border-b border-slate-100">
              <div className="text-xs text-slate-500">
                {t('maxEligibleAmount')}
              </div>
              <div className="mt-1.5 flex flex-wrap items-baseline gap-2.5">
                <span className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tabular-nums tracking-tight">
                  ₹{(finalMaxLoan / 100000).toFixed(2)} L
                </span>
                <span className="text-xs text-slate-500 tabular-nums">
                  ₹{finalMaxLoan.toLocaleString('en-IN')}
                </span>
              </div>
              <p className="mt-2 text-xs text-slate-500">
                FOIR {maxAllowedFoirPct}% · {selectedProfileLabel} · {selectedLoanLabel}
              </p>
            </div>

            <div className="grid grid-cols-2 gap-4 py-4 border-b border-slate-100 text-sm">
              <div>
                <div className="text-xs text-slate-500">{t('estimatedMonthlyEmi')}</div>
                <div className="text-base font-semibold text-[#0F766E] tabular-nums mt-0.5">
                  ₹{safeMonthlyEmiCapacity.toLocaleString('en-IN')}
                </div>
              </div>
              <div>
                <div className="text-xs text-slate-500">{t('foirRatio')}</div>
                <div
                  className={`text-base font-semibold tabular-nums mt-0.5 ${
                    currentFoir <= 40
                      ? 'text-[#047857]'
                      : currentFoir <= 50
                      ? 'text-[#B45309]'
                      : 'text-[#B91C1C]'
                  }`}
                >
                  {currentFoir}%
                </div>
              </div>
            </div>

            <p className="mt-4 text-xs text-slate-500 leading-relaxed">
              {t('zeroCibilNote')}
            </p>

            <div className="mt-6 flex flex-col sm:flex-row gap-2.5">
              <button
                type="button"
                onClick={() => onNavigateToEmi(finalMaxLoan, tenureYears)}
                className="flex-1 inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-md bg-[#0F2942] hover:bg-[#173A5C] text-white text-xs font-semibold transition-colors cursor-pointer"
              >
                <Calculator className="w-4 h-4" />
                <span>{t('calcLimitEmiBtn')}</span>
              </button>

              <button
                type="button"
                onClick={() =>
                  onAskAiWithContext(
                    `${selectedLoanLabel} (${selectedProfileLabel}): ₹${monthlyIncome}/mo, EMI ₹${existingEmis}, CIBIL ${cibilScore}`
                  )
                }
                className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-md bg-white hover:bg-slate-50 text-[#0F2942] text-xs font-semibold transition-colors cursor-pointer border border-slate-300"
              >
                <span>{t('ctaAskAi')}</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};
