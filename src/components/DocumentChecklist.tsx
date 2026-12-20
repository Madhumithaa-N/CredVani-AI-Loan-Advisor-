import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Language, LoanCategory, EmploymentType } from '../types';
import { DOCUMENT_CHECKLIST_ITEMS } from '../data/loanData';
import { CheckSquare, Square, Copy, Check, ArrowRight } from 'lucide-react';

interface DocumentChecklistProps {
  currentLanguage?: Language;
  preSelectedCategory?: LoanCategory;
  onAskAiDocQuestion: (query: string) => void;
}

export const DocumentChecklist: React.FC<DocumentChecklistProps> = ({
  preSelectedCategory = 'home',
  onAskAiDocQuestion,
}) => {
  const { t } = useTranslation();

  const [profile, setProfile] = useState<EmploymentType>('salaried');
  const [selectedLoan, setSelectedLoan] = useState<LoanCategory>(preSelectedCategory);
  const [checkedDocIds, setCheckedDocIds] = useState<string[]>(['kyc_pan', 'kyc_aadhaar']);
  const [copied, setCopied] = useState(false);

  React.useEffect(() => {
    if (preSelectedCategory) setSelectedLoan(preSelectedCategory);
  }, [preSelectedCategory]);

  const applicableDocs = DOCUMENT_CHECKLIST_ITEMS.filter((doc) => {
    const matchesLoan = doc.applicableLoans.includes(selectedLoan);
    const matchesProfile = doc.mandatoryFor.includes(profile);
    return matchesLoan && matchesProfile;
  });

  const toggleCheck = (id: string) => {
    if (checkedDocIds.includes(id)) {
      setCheckedDocIds(checkedDocIds.filter((dId) => dId !== id));
    } else {
      setCheckedDocIds([...checkedDocIds, id]);
    }
  };

  const handleMarkAll = () => {
    const allIds = applicableDocs.map((d) => d.id);
    setCheckedDocIds(Array.from(new Set([...checkedDocIds, ...allIds])));
  };

  const handleReset = () => {
    setCheckedDocIds([]);
  };

  const completedCount = applicableDocs.filter((d) => checkedDocIds.includes(d.id)).length;
  const progressPct =
    applicableDocs.length > 0
      ? Math.round((completedCount / applicableDocs.length) * 100)
      : 0;

  const handleCopyChecklist = () => {
    const textToCopy =
      `CredVani (${selectedLoan.toUpperCase()} - ${profile.toUpperCase()}):\n` +
      applicableDocs
        .map((d, i) => `${i + 1}. [${checkedDocIds.includes(d.id) ? '✓' : ' '}] ${d.nameKey} - ${d.descKey}`)
        .join('\n');

    navigator.clipboard.writeText(textToCopy);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
  };

  const EMPLOYMENT_LIST: { id: EmploymentType; label: string }[] = [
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

  const LOAN_TABS: { id: LoanCategory; label: string }[] = [
    { id: 'home', label: t('loanHomeTitle') },
    { id: 'personal', label: t('loanPersonalTitle') },
    { id: 'education', label: t('loanEducationTitle') },
    { id: 'business', label: t('loanBusinessTitle') },
    { id: 'women', label: t('loanWomenTitle') },
    { id: 'disability', label: t('loanDisabilityTitle') },
    { id: 'agriculture', label: t('loanAgriTitle') },
    { id: 'lap', label: t('loanLapTitle') },
  ];

  return (
    <section
      id="documents-section"
      className="py-16 sm:py-20 bg-white border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="max-w-2xl mb-8">
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight">
            {t('docTitle')}
          </h2>
          <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
            {t('docSubtitle')}
          </p>
        </div>

        {/* Clean Wrapping Underline Loan Tabs */}
        <div
          className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-slate-200 mb-7"
          role="tablist"
          aria-label={t('docTitle')}
        >
          {LOAN_TABS.map((loan) => {
            const isActive = selectedLoan === loan.id;
            return (
              <button
                key={loan.id}
                type="button"
                role="tab"
                aria-selected={isActive}
                onClick={() => setSelectedLoan(loan.id)}
                className={`pb-3 text-sm font-medium border-b-2 -mb-px transition-colors cursor-pointer whitespace-nowrap ${
                  isActive
                    ? 'border-[#0F2942] text-[#0F2942] font-semibold'
                    : 'border-transparent text-slate-500 hover:text-[#111827] hover:border-slate-300'
                }`}
              >
                {loan.label}
              </button>
            );
          })}
        </div>

        {/* 10 Profile Selector */}
        <div className="mb-7">
          <div className="text-xs font-medium text-slate-500 mb-2.5">
            {t('selectEmploymentLabel')}
          </div>
          <div className="flex flex-wrap gap-2">
            {EMPLOYMENT_LIST.map((emp) => (
              <button
                key={emp.id}
                type="button"
                onClick={() => setProfile(emp.id)}
                className={`px-3.5 py-1.5 text-xs font-medium rounded-md border transition-colors cursor-pointer ${
                  profile === emp.id
                    ? 'bg-[#0F2942] text-white border-[#0F2942]'
                    : 'bg-white text-slate-700 border-slate-200 hover:border-slate-400 hover:bg-slate-50'
                }`}
              >
                {emp.label}
              </button>
            ))}
          </div>
        </div>

        {/* Progress Bar & Actions */}
        <div className="mb-6 py-4 border-t border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex-1 max-w-md">
            <div className="flex justify-between text-xs font-medium text-slate-700 mb-2">
              <span>{t('checklistProgress')}</span>
              <span
                className={`font-semibold tabular-nums ${
                  progressPct === 100 ? 'text-[#047857]' : 'text-[#0F2942]'
                }`}
              >
                {completedCount} / {applicableDocs.length} ({progressPct}%)
              </span>
            </div>
            <div className="w-full h-1.5 bg-slate-200 rounded-full overflow-hidden">
              <div
                className={`h-full transition-all duration-300 rounded-full ${
                  progressPct === 100 ? 'bg-[#047857]' : 'bg-[#0F2942]'
                }`}
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-3">
            <button
              type="button"
              onClick={handleMarkAll}
              className="text-xs font-medium text-slate-700 hover:text-[#0F2942] underline decoration-slate-300 underline-offset-4 cursor-pointer"
            >
              {t('markAllReady')}
            </button>
            <button
              type="button"
              onClick={handleReset}
              className="text-xs font-medium text-slate-500 hover:text-[#0F2942] cursor-pointer"
            >
              {t('resetBtn')}
            </button>
            <button
              type="button"
              onClick={handleCopyChecklist}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-semibold bg-[#0F2942] hover:bg-[#173A5C] text-white rounded-md transition-colors cursor-pointer"
            >
              {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copied ? t('copiedText') : t('copyDossier')}</span>
            </button>
          </div>
        </div>

        {/* Open Two-Column Checklist Ledger */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-10">
          {applicableDocs.map((doc) => {
            const isChecked = checkedDocIds.includes(doc.id);
            return (
              <div
                key={doc.id}
                onClick={() => toggleCheck(doc.id)}
                className="py-4 border-b border-slate-200 transition-colors cursor-pointer flex items-start gap-3.5 select-none group"
              >
                <div className="mt-0.5 shrink-0">
                  {isChecked ? (
                    <CheckSquare className="w-5 h-5 text-[#047857]" />
                  ) : (
                    <Square className="w-5 h-5 text-slate-300 group-hover:text-slate-500 transition-colors" />
                  )}
                </div>

                <div className="flex-1 min-w-0">
                  <div className="flex items-start justify-between gap-3">
                    <h4
                      className={`text-sm font-semibold leading-snug ${
                        isChecked ? 'text-slate-400 line-through' : 'text-[#0F2942]'
                      }`}
                    >
                      {doc.nameKey}
                    </h4>
                    <span className="text-xs text-slate-400 shrink-0 capitalize">
                      {doc.category}
                    </span>
                  </div>

                  <p className={`mt-1 text-xs leading-relaxed ${isChecked ? 'text-slate-400' : 'text-slate-600'}`}>
                    {doc.descKey}
                  </p>
                </div>
              </div>
            );
          })}
        </div>

        {/* AI Verify CTA */}
        <div className="mt-8 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <p className="text-sm text-slate-500">{t('zeroCibilNote')}</p>
          <button
            type="button"
            onClick={() =>
              onAskAiDocQuestion(`${selectedLoan.toUpperCase()} (${profile}): ${t('askAiDocsBtn')}`)
            }
            className="inline-flex items-center gap-1.5 text-sm font-semibold text-[#0F2942] hover:text-[#0F766E] transition-colors cursor-pointer shrink-0"
          >
            <span>{t('askAiDocsBtn')}</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </div>
    </section>
  );
};
