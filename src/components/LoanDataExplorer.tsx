import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Building2,
  Calculator,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronUp,
  Download,
  ExternalLink,
  MessageSquare,
  RotateCcw,
  Scale,
  Search,
  X,
} from 'lucide-react';
import {
  CatalogBankSummary,
  CatalogLoanRow,
  TranslatedLoanDetails,
  fetchLoanCatalog,
  translateLoanDetails,
} from '../services/api';
import { Language, LoanCategory } from '../types';
import {
  CATALOG_UI_STRINGS,
  CatalogUiStrings,
  cleanScrapedList,
  getDefaultGuideForCategory,
  localizeBankName,
  localizeFee,
  localizeRateType,
} from '../data/catalogTranslations';
import { BANK_COMPARISONS } from '../data/loanData';

const EXTRACTED_BANK_CODES = new Set(['all', 'sbi', 'canarabank', 'icici']);
const OTHER_BANKS = BANK_COMPARISONS.filter(
  (b) => b.id !== 'sbi' && b.id !== 'canara' && b.id !== 'icici'
);
const MAX_COMPARE = 3;

const REF_BANK_LABELS: Record<
  Language,
  { minCibil: string; approvalSpeed: string; prepayment: string; highlight: string }
> = {
  en: { minCibil: 'Min CIBIL', approvalSpeed: 'Approval Speed', prepayment: 'Prepayment Charges', highlight: 'Key Highlight' },
  kn: { minCibil: 'ಕನಿಷ್ಠ CIBIL', approvalSpeed: 'ಅನುಮೋದನೆ ವೇಗ', prepayment: 'ಮುಂಚಿತ ಪಾವತಿ ಶುಲ್ಕ', highlight: 'ಪ್ರಮುಖ ವಿಶೇಷತೆ' },
  hi: { minCibil: 'न्यूनतम CIBIL', approvalSpeed: 'स्वीकृति समय', prepayment: 'पूर्व-भुगतान शुल्क', highlight: 'मुख्य विशेषता' },
  ta: { minCibil: 'குறைந்தபட்ச CIBIL', approvalSpeed: 'ஒப்புதல் வேகம்', prepayment: 'முன்கூட்டிய கட்டணம்', highlight: 'முக்கிய சிறப்பு' },
  te: { minCibil: 'కనీస CIBIL', approvalSpeed: 'ఆమోద సమయం', prepayment: 'ముందస్తు చెల్లింపు ఛార్జీలు', highlight: 'ప్రధాన అంశం' },
  ml: { minCibil: 'കുറഞ്ഞ CIBIL', approvalSpeed: 'അംഗീകാര വേഗത', prepayment: 'മുൻകൂർ അടവ് നിരക്ക്', highlight: 'പ്രധാന സവിശേഷത' },
  mr: { minCibil: 'किमान CIBIL', approvalSpeed: 'मंजुरी वेळ', prepayment: 'पूर्व-परतफेड शुल्क', highlight: 'मुख्य वैशिष्ट्य' },
  ur: { minCibil: 'کم از کم CIBIL', approvalSpeed: 'منظوری کی رفتار', prepayment: 'قبل از وقت ادائیگی چارجز', highlight: 'اہم خصوصیت' },
  bn: { minCibil: 'ন্যূনতম CIBIL', approvalSpeed: 'অনুমোদনের সময়', prepayment: 'আগাম পরিশোধ চার্জ', highlight: 'মূল বৈশিষ্ট্য' },
  gu: { minCibil: 'ન્યૂનતમ CIBIL', approvalSpeed: 'મંજૂરી સમય', prepayment: 'અગાઉ ચુકવણી ચાર્જ', highlight: 'મુખ્ય વિશેષતા' },
  pa: { minCibil: 'ਘੱਟੋ-ਘੱਟ CIBIL', approvalSpeed: 'ਮਨਜ਼ੂਰੀ ਸਮਾਂ', prepayment: 'ਪੂਰਵ-ਭੁਗਤਾਨ ਫੀਸ', highlight: 'ਮੁੱਖ ਖਾਸੀਅਤ' },
  or: { minCibil: 'ସର୍ବନିମ୍ନ CIBIL', approvalSpeed: 'ଅନୁମୋଦନ ସମୟ', prepayment: 'ପୂର୍ବ-ପରିଶୋଧ ଶୁଳ୍କ', highlight: 'ମୁଖ୍ୟ ବିଶେଷତା' },
  as: { minCibil: 'ন্যূনতম CIBIL', approvalSpeed: 'অনুমোদনৰ সময়', prepayment: 'আগতিয়া পৰিশোধ মাচুল', highlight: 'মূল বৈশিষ্ট্য' },
  kok: { minCibil: 'किमान CIBIL', approvalSpeed: 'मंजुरी वेळ', prepayment: 'आगाऊ परतफेड शुल्क', highlight: 'मुखेल खाशेलपण' },
};

interface LoanDataExplorerProps {
  currentLanguage: Language;
  onCalculateEmi: (payload: {
    category: LoanCategory;
    amount: number;
    rate: number;
    tenureYears: number;
  }) => void;
  onAskAi: (prompt: string) => void;
}

type SortField = 'loan_name' | 'min_rate_pct' | 'max_amount_inr' | 'max_months';
type SortDir = 'asc' | 'desc';

const CATEGORY_ORDER: ('all' | LoanCategory)[] = [
  'all',
  'home',
  'personal',
  'education',
  'vehicle',
  'business',
  'gold',
  'lap',
  'credit_line',
  'women',
  'disability',
  'agriculture',
];

function formatInrCompact(val: number | null): string {
  if (val === null || Number.isNaN(val) || val <= 0) return '—';
  if (val >= 10000000) {
    const cr = val / 10000000;
    return `₹${Number.isInteger(cr) ? cr : cr.toFixed(2).replace(/\.?0+$/, '')} Cr`;
  }
  if (val >= 100000) {
    const lk = val / 100000;
    return `₹${Number.isInteger(lk) ? lk : lk.toFixed(2).replace(/\.?0+$/, '')} L`;
  }
  return `₹${val.toLocaleString('en-IN')}`;
}

function formatTenure(months: number | null, s: CatalogUiStrings): string {
  if (months === null || months <= 0) return '—';
  if (months >= 12 && months % 12 === 0) {
    const yrs = months / 12;
    return `${yrs} ${s.yrShort} (${months} ${s.moShort})`;
  }
  return `${months} ${s.moShort}`;
}

function formatRate(minRate: number | null, maxRate: number | null): string {
  if (minRate === null || minRate <= 0) return '—';
  if (maxRate !== null && maxRate > minRate) {
    return `${minRate.toFixed(2)}% – ${maxRate.toFixed(2)}%`;
  }
  return `${minRate.toFixed(2)}%`;
}

function statusDisplay(row: CatalogLoanRow, s: CatalogUiStrings): { label: string; className: string } {
  if (row.strict_db_sync_eligible) {
    return { label: s.statusSyncReady, className: 'text-[#047857]' };
  }
  if (row.min_rate_pct !== null || row.max_amount_inr !== null) {
    return { label: s.statusPartial, className: 'text-[#B45309]' };
  }
  return { label: s.statusIncomplete, className: 'text-slate-500' };
}

function csvEscape(val: unknown): string {
  const s = val === null || val === undefined ? '' : String(val);
  if (/[",\n\r]/.test(s)) {
    return `"${s.replace(/"/g, '""')}"`;
  }
  return s;
}

export const LoanDataExplorer: React.FC<LoanDataExplorerProps> = ({
  currentLanguage,
  onCalculateEmi,
  onAskAi,
}) => {
  const s = CATALOG_UI_STRINGS[currentLanguage] || CATALOG_UI_STRINGS.en;

  const [rows, setRows] = useState<CatalogLoanRow[]>([]);
  const [summary, setSummary] = useState<{
    total_products: number;
    sync_eligible_count: number;
    with_rate_count: number;
    banks: CatalogBankSummary[];
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState('');
  const [bankFilter, setBankFilter] = useState('all');
  const [categoryFilter, setCategoryFilter] = useState<'all' | LoanCategory>('all');
  const [syncOnly, setSyncOnly] = useState(false);

  const [sortField, setSortField] = useState<SortField>('min_rate_pct');
  const [sortDir, setSortDir] = useState<SortDir>('asc');

  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [compareModalOpen, setCompareModalOpen] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(15);

  // Client-side cache of live-translated expanded rows keyed by `${lang}:${product_id}`
  const [translatedCache, setTranslatedCache] = useState<Record<string, TranslatedLoanDetails>>({});
  const [translatingKey, setTranslatingKey] = useState<string | null>(null);
  const inflightRef = useRef<Set<string>>(new Set());

  const loadCatalog = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchLoanCatalog();
      setRows(data.products || []);
      setSummary(data.summary || null);
    } catch (err: any) {
      setError(err?.message || 'Unable to load loan extraction catalog.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadCatalog();
  }, []);

  // When a row is expanded or compared in a non-English language, fetch live Gemini translation for scraped fields (if configured)
  useEffect(() => {
    if (currentLanguage === 'en') return;
    const targets = new Set<string>();
    if (expandedId) targets.add(expandedId);
    if (compareModalOpen) {
      selectedIds.forEach((id) => targets.add(id));
    }
    if (targets.size === 0) return;

    targets.forEach((id) => {
      const row = rows.find((r) => r.product_id === id);
      if (!row) return;
      const key = `${currentLanguage}:${row.product_id}`;
      if (translatedCache[key] || inflightRef.current.has(key)) return;

      const cleanedElig = cleanScrapedList(row.eligibility_criteria);
      const cleanedDocs = cleanScrapedList(row.required_documents);
      const needsRemoteTranslation =
        Boolean(row.loan_name) ||
        cleanedElig.length > 0 ||
        cleanedDocs.length > 0 ||
        Boolean(row.processing_fees);
      if (!needsRemoteTranslation) return;

      inflightRef.current.add(key);
      setTranslatingKey(key);
      translateLoanDetails({
        language: currentLanguage,
        product_id: row.product_id,
        loan_name: row.loan_name,
        processing_fees: row.processing_fees,
        eligibility_criteria: cleanedElig.slice(0, 5),
        required_documents: cleanedDocs.slice(0, 6),
      })
        .then((res) => {
          if (res.translated) {
            setTranslatedCache((prev) => ({ ...prev, [key]: res }));
          }
        })
        .catch(() => {
          // Silently keep localized UI + default guides when offline / API key missing
        })
        .finally(() => {
          inflightRef.current.delete(key);
          setTranslatingKey((cur) => (cur === key ? null : cur));
        });
    });
  }, [expandedId, compareModalOpen, selectedIds, currentLanguage, rows, translatedCache]);

  useEffect(() => {
    if (!compareModalOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setCompareModalOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [compareModalOpen]);

  const selectedReferenceBank = useMemo(
    () =>
      EXTRACTED_BANK_CODES.has(bankFilter)
        ? null
        : OTHER_BANKS.find((b) => b.id === bankFilter) || null,
    [bankFilter]
  );

  const selectedRows = useMemo(
    () =>
      selectedIds
        .map((id) => rows.find((r) => r.product_id === id))
        .filter((r): r is CatalogLoanRow => Boolean(r)),
    [selectedIds, rows]
  );

  const lowestComparedRate = useMemo(() => {
    const rates = selectedRows
      .map((r) => r.min_rate_pct)
      .filter((r): r is number => r !== null && r > 0);
    if (rates.length < 2) return null;
    return Math.min(...rates);
  }, [selectedRows]);

  const toggleSelectRow = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((item) => item !== id);
      if (prev.length >= MAX_COMPARE) return prev;
      return [...prev, id];
    });
  };

  const filteredAndSorted = useMemo(() => {
    if (selectedReferenceBank) return [];
    const q = searchQuery.trim().toLowerCase();
    const filtered = rows.filter((row) => {
      if (bankFilter !== 'all' && row.bank_code !== bankFilter) return false;
      if (categoryFilter !== 'all' && row.primary_category !== categoryFilter) return false;
      if (syncOnly && !row.strict_db_sync_eligible) return false;
      if (q) {
        const localBank = localizeBankName(row.bank_code, row.bank_name, s);
        const localCat = s.categories[row.primary_category as LoanCategory] || row.primary_category;
        const hay = [
          row.loan_name,
          row.bank_name,
          localBank,
          row.primary_category,
          localCat,
          row.benchmark || '',
          row.processing_fees || '',
        ]
          .join(' ')
          .toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    return [...filtered].sort((a, b) => {
      if (sortField === 'loan_name') {
        const cmp = a.loan_name.localeCompare(b.loan_name);
        return sortDir === 'asc' ? cmp : -cmp;
      }
      const av = a[sortField];
      const bv = b[sortField];
      const aMissing = av === null || av === undefined || av <= 0;
      const bMissing = bv === null || bv === undefined || bv <= 0;
      if (aMissing && bMissing) return a.loan_name.localeCompare(b.loan_name);
      if (aMissing) return 1;
      if (bMissing) return -1;
      return sortDir === 'asc' ? av - bv : bv - av;
    });
  }, [rows, bankFilter, selectedReferenceBank, categoryFilter, syncOnly, searchQuery, sortField, sortDir, s]);

  useEffect(() => {
    setPage(1);
    setExpandedId(null);
  }, [bankFilter, categoryFilter, syncOnly, searchQuery, pageSize]);

  const totalPages = Math.max(1, Math.ceil(filteredAndSorted.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const startIdx = (safePage - 1) * pageSize;
  const pageRows = filteredAndSorted.slice(startIdx, startIdx + pageSize);

  const handleSort = (field: SortField) => {
    if (sortField === field) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDir(field === 'max_amount_inr' || field === 'max_months' ? 'desc' : 'asc');
    }
  };

  const resetFilters = () => {
    setSearchQuery('');
    setBankFilter('all');
    setCategoryFilter('all');
    setSyncOnly(false);
    setSortField('min_rate_pct');
    setSortDir('asc');
  };

  const getRowDossier = (row: CatalogLoanRow) => {
    const cacheKey = `${currentLanguage}:${row.product_id}`;
    const tr = currentLanguage !== 'en' ? translatedCache[cacheKey] : undefined;
    const defaultGuide = getDefaultGuideForCategory(currentLanguage, row.primary_category);

    const cleanedElig = cleanScrapedList(row.eligibility_criteria);
    const cleanedDocs = cleanScrapedList(row.required_documents);

    const usingDefaultElig = cleanedElig.length === 0;
    const usingDefaultDocs = cleanedDocs.length === 0;

    const eligibility = usingDefaultElig
      ? defaultGuide.eligibility
      : (tr && tr.eligibility_criteria.length > 0 ? tr.eligibility_criteria : cleanedElig);

    const documents = usingDefaultDocs
      ? defaultGuide.documents
      : (tr && tr.required_documents.length > 0 ? tr.required_documents : cleanedDocs);

    const feeText = localizeFee(tr?.processing_fees || row.processing_fees, s);
    const loanName = tr?.loan_name || row.loan_name;

    return {
      loanName,
      feeText,
      eligibility,
      documents,
      usingDefaultElig,
      usingDefaultDocs,
      isTranslating: translatingKey === cacheKey,
    };
  };

  const exportCsv = () => {
    const headers = [
      s.kpiBanks,
      s.allCategories,
      s.colScheme,
      `${s.colRate} Min (%)`,
      `${s.colRate} Max (%)`,
      s.colMaxAmt,
      s.colTenure,
      s.colFee,
      s.colStatus,
      s.eligibilityTitle,
      s.documentsTitle,
      'URL',
    ];
    const lines = [
      headers.map(csvEscape).join(','),
      ...filteredAndSorted.map((r) => {
        const d = getRowDossier(r);
        return [
          localizeBankName(r.bank_code, r.bank_name, s),
          s.categories[r.primary_category as LoanCategory] || r.primary_category,
          d.loanName,
          r.min_rate_pct ?? '',
          r.max_rate_pct ?? '',
          r.max_amount_inr ?? '',
          r.max_months ?? '',
          d.feeText,
          statusDisplay(r, s).label,
          d.eligibility.join(' | '),
          d.documents.join(' | '),
          r.source_url ?? '',
        ]
          .map(csvEscape)
          .join(',');
      }),
    ];
    const blob = new Blob(['\uFEFF' + lines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `credvani_loan_catalog_${currentLanguage}_${bankFilter}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const exportJson = () => {
    const payload = filteredAndSorted.map((r) => {
      const d = getRowDossier(r);
      return {
        ...r,
        bank_name: localizeBankName(r.bank_code, r.bank_name, s),
        category_label: s.categories[r.primary_category as LoanCategory] || r.primary_category,
        eligibility_criteria: d.eligibility,
        required_documents: d.documents,
        used_default_eligibility: d.usingDefaultElig,
        used_default_documents: d.usingDefaultDocs,
      };
    });
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: 'application/json;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `credvani_loan_catalog_${currentLanguage}_${bankFilter}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const renderSortIcon = (field: SortField) => {
    if (sortField !== field) {
      return <ArrowUpDown className="w-3 h-3 text-slate-400 shrink-0" />;
    }
    return sortDir === 'asc' ? (
      <ArrowUp className="w-3 h-3 text-[#0F2942] shrink-0" />
    ) : (
      <ArrowDown className="w-3 h-3 text-[#0F2942] shrink-0" />
    );
  };

  const bankTabs = [
    { id: 'all', label: s.allBanks },
    { id: 'sbi', label: 'SBI' },
    { id: 'canarabank', label: s.bankCanara },
    { id: 'icici', label: s.bankIcici },
  ];

  const hasActiveFilters =
    bankFilter !== 'all' || categoryFilter !== 'all' || syncOnly || searchQuery.trim().length > 0;

  return (
    <section
      id="compare-section"
      className="py-16 sm:py-20 bg-white border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div id="catalog-section" className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        {/* Heading & Real Summary Strip */}
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-6 mb-8">
          <div className="max-w-2xl">
            <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight [text-wrap:balance]">
              {s.title}
            </h2>
            <p className="mt-2 text-slate-600 text-sm sm:text-base leading-relaxed">
              {s.subtitle}
            </p>
          </div>

          {summary && (
            <div className="grid grid-cols-2 sm:grid-cols-4 divide-y sm:divide-y-0 sm:divide-x divide-slate-200 border-t border-b border-slate-200 shrink-0">
              <div className="px-4 py-3 sm:ps-0">
                <div className="text-xs text-slate-500">{s.kpiExtracted}</div>
                <div className="mt-0.5 font-display text-2xl font-semibold tabular-nums text-[#0F2942]">
                  {summary.total_products}
                </div>
              </div>
              <div className="px-4 py-3">
                <div className="text-xs text-slate-500">{s.kpiSyncReady}</div>
                <div className="mt-0.5 font-display text-2xl font-semibold tabular-nums text-[#047857]">
                  {summary.sync_eligible_count}
                </div>
              </div>
              <div className="px-4 py-3">
                <div className="text-xs text-slate-500">{s.kpiWithRate}</div>
                <div className="mt-0.5 font-display text-2xl font-semibold tabular-nums text-[#B45309]">
                  {summary.with_rate_count}
                </div>
              </div>
              <div className="px-4 py-3 sm:pe-0">
                <div className="text-xs text-slate-500">{s.kpiBanks}</div>
                <div className="mt-0.5 font-display text-2xl font-semibold tabular-nums text-[#0F766E]">
                  {summary.banks.length}
                </div>
              </div>
            </div>
          )}
        </div>

        {/* Filter & Export Toolbar */}
        <div className="flex flex-col gap-4 mb-5">
          <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-3 border-b border-slate-200">
            {/* Clean Wrapping Underline Bank Tabs */}
            <div className="flex flex-wrap items-center gap-x-6 gap-y-2" role="tablist">
              {bankTabs.map((tab) => {
                const count =
                  tab.id === 'all'
                    ? summary?.total_products
                    : summary?.banks.find((b) => b.bank_code === tab.id)?.total;
                const active = bankFilter === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setBankFilter(tab.id)}
                    className={`pb-3 text-sm font-medium border-b-2 -mb-px transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] ${
                      active
                        ? 'border-[#0F2942] text-[#0F2942] font-semibold'
                        : 'border-transparent text-slate-500 hover:text-[#111827] hover:border-slate-300'
                    }`}
                  >
                    {tab.label}
                    {typeof count === 'number' && (
                      <span
                        className={`ms-1.5 text-xs tabular-nums ${
                          active ? 'text-[#0F766E]' : 'text-slate-400'
                        }`}
                      >
                        {count}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>

            {/* Export Actions */}
            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={exportCsv}
                disabled={filteredAndSorted.length === 0}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-white hover:bg-slate-50 disabled:opacity-40 border border-slate-300 text-xs font-semibold text-[#0F2942] transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942]"
              >
                <Download className="w-3.5 h-3.5 text-[#0F766E]" />
                <span>{s.exportCsv}</span>
              </button>
              <button
                type="button"
                onClick={exportJson}
                disabled={filteredAndSorted.length === 0}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-white hover:bg-slate-50 disabled:opacity-40 border border-slate-300 text-xs font-medium text-slate-700 hover:text-[#111827] transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942]"
              >
                <Download className="w-3.5 h-3.5 text-slate-500" />
                <span>{s.exportJson}</span>
              </button>
            </div>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
            {/* Search */}
            <div className="relative flex-1 min-w-0">
              <Search className="w-4 h-4 text-slate-400 absolute start-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder={s.searchPlaceholder}
                className="w-full ps-9 pe-3 py-2 rounded-lg bg-white border border-slate-300 text-xs sm:text-sm text-[#111827] placeholder:text-slate-400 focus:outline-none focus:border-[#0F2942] focus:ring-2 focus:ring-[#0F2942]/10"
              />
            </div>

            {/* All Banks Dropdown (3 Extracted + 11 Karnataka/Indian Banks) */}
            <select
              value={bankFilter}
              onChange={(e) => setBankFilter(e.target.value)}
              aria-label={s.allBanks}
              className="px-3 py-2 rounded-lg bg-white border border-slate-300 text-xs sm:text-sm text-[#111827] focus:outline-none focus:border-[#0F2942] focus:ring-2 focus:ring-[#0F2942]/10 cursor-pointer shrink-0 max-w-full sm:max-w-[230px]"
            >
              <option value="all">{s.allBanks}</option>
              <optgroup label={s.extractedGroupLabel}>
                <option value="sbi">
                  {s.bankSbi} ({summary?.banks.find((b) => b.bank_code === 'sbi')?.total ?? 85})
                </option>
                <option value="canarabank">
                  {s.bankCanara} ({summary?.banks.find((b) => b.bank_code === 'canarabank')?.total ?? 51})
                </option>
                <option value="icici">
                  {s.bankIcici} ({summary?.banks.find((b) => b.bank_code === 'icici')?.total ?? 134})
                </option>
              </optgroup>
              <optgroup label={s.otherBanksGroupLabel}>
                {OTHER_BANKS.map((bank) => (
                  <option key={bank.id} value={bank.id}>
                    {bank.bankName}
                  </option>
                ))}
              </optgroup>
            </select>

            {/* Category Filter */}
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value as 'all' | LoanCategory)}
              aria-label={s.allCategories}
              className="px-3 py-2 rounded-lg bg-white border border-slate-300 text-xs sm:text-sm text-[#111827] focus:outline-none focus:border-[#0F2942] focus:ring-2 focus:ring-[#0F2942]/10 cursor-pointer shrink-0"
            >
              {CATEGORY_ORDER.map((slug) => (
                <option key={slug} value={slug}>
                  {slug === 'all' ? s.allCategories : s.categories[slug]}
                </option>
              ))}
            </select>

            {/* Sync-Ready Filter Toggle */}
            <button
              type="button"
              onClick={() => setSyncOnly((v) => !v)}
              aria-pressed={syncOnly}
              className={`px-3.5 py-2 rounded-lg border text-xs font-semibold transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942] ${
                syncOnly
                  ? 'bg-emerald-50 border-emerald-300 text-[#047857]'
                  : 'bg-white border-slate-300 text-slate-700 hover:bg-slate-50'
              }`}
            >
              {syncOnly ? s.showingSyncOnly : s.syncReadyOnly}
            </button>

            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-medium text-slate-600 hover:text-[#0F2942] whitespace-nowrap shrink-0 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                <span>{s.reset}</span>
              </button>
            )}
          </div>
        </div>

        {/* Selected Schemes Comparison Action Bar */}
        {selectedRows.length > 0 && (
          <div className="mb-3 px-4 py-3 rounded-xl border border-[#0F2942]/20 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              {selectedRows.map((row) => {
                const dossier = getRowDossier(row);
                const localBank = localizeBankName(row.bank_code, row.bank_name, s);
                const localCat = s.categories[row.primary_category as LoanCategory] || row.primary_category;
                return (
                  <span
                    key={row.product_id}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-white border border-slate-200 text-xs text-slate-700 max-w-full"
                  >
                    <span className="font-semibold text-[#0F2942] truncate max-w-[160px]" title={dossier.loanName}>
                      {dossier.loanName}
                    </span>
                    <span className="text-slate-300 hidden md:inline">·</span>
                    <span className="text-slate-500 hidden md:inline whitespace-nowrap">
                      {localBank} · {localCat}
                    </span>
                    <button
                      type="button"
                      onClick={() => toggleSelectRow(row.product_id)}
                      aria-label={s.clearSelection}
                      className="ms-1 text-slate-400 hover:text-[#111827] cursor-pointer"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </span>
                );
              })}
            </div>

            <div className="flex items-center gap-2 shrink-0">
              <button
                type="button"
                onClick={() => setCompareModalOpen(true)}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white text-xs font-semibold transition-colors whitespace-nowrap shrink-0 cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942]"
              >
                <Scale className="w-3.5 h-3.5" />
                <span>
                  {s.compareSelected} ({selectedRows.length}/{MAX_COMPARE})
                </span>
              </button>
              <button
                type="button"
                onClick={() => setSelectedIds([])}
                className="px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700 whitespace-nowrap shrink-0 cursor-pointer"
              >
                {s.clearSelection}
              </button>
            </div>
          </div>
        )}

        {/* Data Table Container */}
        <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
          {selectedReferenceBank ? (
            <div className="p-6 sm:p-8">
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4 pb-5 border-b border-slate-200">
                <div className="max-w-2xl">
                  <div className="flex items-center gap-2 text-xs text-[#0F766E] font-medium mb-1">
                    <Building2 className="w-4 h-4 shrink-0" />
                    <span>{selectedReferenceBank.bankType}</span>
                  </div>
                  <h3 className="font-display text-xl sm:text-2xl font-semibold text-[#0F2942]">
                    {s.notExtractedTitle(selectedReferenceBank.bankName)}
                  </h3>
                  <p className="mt-1.5 text-xs sm:text-sm text-slate-600 leading-relaxed">
                    {s.notExtractedSubtitle}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2 shrink-0">
                  <button
                    type="button"
                    onClick={() =>
                      onAskAi(
                        `${selectedReferenceBank.bankName}: ${s.colRate}, ${s.colFee}, ${s.eligibilityTitle}, ${s.documentsTitle}`
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white text-xs font-semibold whitespace-nowrap cursor-pointer transition-colors"
                  >
                    <MessageSquare className="w-3.5 h-3.5" />
                    <span>{s.askAiAboutBank(selectedReferenceBank.bankName)}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setBankFilter('all')}
                    className="px-3.5 py-2 rounded-lg bg-white hover:bg-slate-50 border border-slate-300 text-xs font-medium text-slate-700 whitespace-nowrap cursor-pointer transition-colors"
                  >
                    {s.showAllBanks}
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4 mt-5 text-xs">
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500">{s.colRate}</div>
                  <div className="mt-1 text-base font-semibold tabular-nums text-[#B45309]">
                    {selectedReferenceBank.interestRateRange}
                  </div>
                </div>
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500">{REF_BANK_LABELS[currentLanguage]?.minCibil || REF_BANK_LABELS.en.minCibil}</div>
                  <div className="mt-1 text-base font-semibold tabular-nums text-[#047857]">
                    {selectedReferenceBank.minCibil}+
                  </div>
                </div>
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500">{s.colFee}</div>
                  <div className="mt-1 text-sm font-semibold text-[#0F2942]">
                    {selectedReferenceBank.processingFee}
                  </div>
                </div>
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500">{REF_BANK_LABELS[currentLanguage]?.approvalSpeed || REF_BANK_LABELS.en.approvalSpeed}</div>
                  <div className="mt-1 text-sm font-semibold text-[#0F2942]">
                    {selectedReferenceBank.approvalSpeed}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 mt-4 text-xs">
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500 mb-1">{REF_BANK_LABELS[currentLanguage]?.prepayment || REF_BANK_LABELS.en.prepayment}</div>
                  <div className="text-slate-700">{selectedReferenceBank.prepaymentCharges}</div>
                </div>
                <div className="p-4 rounded-lg bg-[#F8F9FA] border border-slate-200">
                  <div className="text-slate-500 mb-1">{REF_BANK_LABELS[currentLanguage]?.highlight || REF_BANK_LABELS.en.highlight}</div>
                  <div className="text-slate-700">{selectedReferenceBank.specialFeature}</div>
                </div>
              </div>
            </div>
          ) : error ? (
            <div className="p-10 text-center">
              <p className="text-sm text-[#B91C1C] mb-3">{error}</p>
              <button
                type="button"
                onClick={loadCatalog}
                className="px-4 py-2 rounded-lg bg-[#0F2942] text-white text-xs font-semibold hover:bg-[#173A5C] cursor-pointer transition-colors"
              >
                {s.retry}
              </button>
            </div>
          ) : loading ? (
            <div className="divide-y divide-slate-200">
              {Array.from({ length: 8 }).map((_, idx) => (
                <div key={idx} className="px-4 py-3.5 flex items-center gap-4">
                  <div className="h-4 bg-slate-200 rounded w-1/3" />
                  <div className="h-4 bg-slate-200 rounded w-20 ms-auto" />
                  <div className="h-4 bg-slate-200 rounded w-24" />
                  <div className="h-4 bg-slate-200 rounded w-20" />
                  <div className="h-4 bg-slate-200 rounded w-16" />
                </div>
              ))}
            </div>
          ) : filteredAndSorted.length === 0 ? (
            <div className="p-12 text-center">
              <p className="text-sm font-semibold text-[#0F2942]">{s.emptyTitle}</p>
              <p className="text-xs text-slate-500 mt-1">{s.emptySubtitle}</p>
              <button
                type="button"
                onClick={resetFilters}
                className="mt-4 px-4 py-2 rounded-lg bg-[#0F2942] text-white text-xs font-semibold hover:bg-[#173A5C] cursor-pointer transition-colors"
              >
                {s.resetFilters}
              </button>
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-start border-collapse text-xs sm:text-sm">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-600 text-xs font-medium">
                    <th className="py-3 ps-4 pe-2 w-10 text-center">
                      <span className="sr-only">{s.compareSelected}</span>
                    </th>
                    <th className="py-3 ps-2 pe-3 min-w-[260px]">
                      <button
                        type="button"
                        onClick={() => handleSort('loan_name')}
                        className="inline-flex items-center gap-1.5 hover:text-[#0F2942] cursor-pointer"
                      >
                        <span>{s.colScheme}</span>
                        {renderSortIcon('loan_name')}
                      </button>
                    </th>
                    <th className="py-3 px-3 text-end whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => handleSort('min_rate_pct')}
                        className="inline-flex items-center gap-1.5 hover:text-[#0F2942] cursor-pointer ms-auto"
                      >
                        <span>{s.colRate}</span>
                        {renderSortIcon('min_rate_pct')}
                      </button>
                    </th>
                    <th className="py-3 px-3 text-end whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => handleSort('max_amount_inr')}
                        className="inline-flex items-center gap-1.5 hover:text-[#0F2942] cursor-pointer ms-auto"
                      >
                        <span>{s.colMaxAmt}</span>
                        {renderSortIcon('max_amount_inr')}
                      </button>
                    </th>
                    <th className="py-3 px-3 text-end whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => handleSort('max_months')}
                        className="inline-flex items-center gap-1.5 hover:text-[#0F2942] cursor-pointer ms-auto"
                      >
                        <span>{s.colTenure}</span>
                        {renderSortIcon('max_months')}
                      </button>
                    </th>
                    <th className="py-3 px-3 hidden xl:table-cell max-w-[200px]">
                      {s.colFee}
                    </th>
                    <th className="py-3 px-3 whitespace-nowrap">{s.colStatus}</th>
                    <th className="py-3 ps-3 pe-4 text-end whitespace-nowrap">{s.colDetails}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200">
                  {pageRows.map((row) => {
                    const isExpanded = expandedId === row.product_id;
                    const isSelected = selectedIds.includes(row.product_id);
                    const selectionDisabled = !isSelected && selectedIds.length >= MAX_COMPARE;
                    const st = statusDisplay(row, s);
                    const dossier = getRowDossier(row);
                    const localBank = localizeBankName(row.bank_code, row.bank_name, s);
                    const localCat = s.categories[row.primary_category as LoanCategory] || row.primary_category;
                    const localRateType = localizeRateType(row.rate_type, s);

                    return (
                      <React.Fragment key={row.product_id}>
                        <tr
                          onClick={() => setExpandedId(isExpanded ? null : row.product_id)}
                          className={`cursor-pointer transition-colors ${
                            isSelected
                              ? 'bg-slate-100/80'
                              : isExpanded
                              ? 'bg-slate-50'
                              : 'hover:bg-slate-50/70'
                          }`}
                        >
                          <td
                            className="py-3 ps-4 pe-2 text-center align-top"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              type="checkbox"
                              checked={isSelected}
                              disabled={selectionDisabled}
                              onChange={() => toggleSelectRow(row.product_id)}
                              aria-label={`${s.compareSelected}: ${dossier.loanName}`}
                              className="mt-0.5 w-4 h-4 rounded border-slate-300 accent-[#0F2942] cursor-pointer disabled:opacity-30 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0F2942]"
                            />
                          </td>
                          <td className="py-3 ps-2 pe-3">
                            <div className="font-semibold text-[#0F2942] leading-snug">
                              {dossier.loanName}
                            </div>
                            <div className="mt-0.5 text-xs text-slate-500 flex items-center gap-1.5 flex-wrap">
                              <span>{localBank}</span>
                              <span aria-hidden="true" className="text-slate-300">·</span>
                              <span>{localCat}</span>
                              {localRateType && (
                                <>
                                  <span aria-hidden="true" className="text-slate-300">·</span>
                                  <span>{localRateType}</span>
                                </>
                              )}
                            </div>
                          </td>

                          <td className="py-3 px-3 text-end whitespace-nowrap align-top">
                            <div className="tabular-nums font-semibold text-[#B45309]">
                              {formatRate(row.min_rate_pct, row.max_rate_pct)}
                            </div>
                            {row.benchmark && (
                              <div className="text-xs text-slate-500 mt-0.5 truncate max-w-[140px] ms-auto">
                                {row.benchmark}
                              </div>
                            )}
                          </td>

                          <td className="py-3 px-3 text-end whitespace-nowrap align-top tabular-nums text-slate-700">
                            {formatInrCompact(row.max_amount_inr)}
                          </td>

                          <td className="py-3 px-3 text-end whitespace-nowrap align-top tabular-nums text-slate-700">
                            {formatTenure(row.max_months, s)}
                          </td>

                          <td
                            className="py-3 px-3 hidden xl:table-cell align-top text-xs text-slate-600 max-w-[200px] truncate"
                            title={dossier.feeText !== '—' ? dossier.feeText : undefined}
                          >
                            {dossier.feeText}
                          </td>

                          <td className={`py-3 px-3 whitespace-nowrap align-top text-xs font-medium ${st.className}`}>
                            {st.label}
                          </td>

                          <td className="py-3 ps-3 pe-4 text-end whitespace-nowrap align-top">
                            <div className="inline-flex items-center gap-2">
                              {row.source_url && (
                                <a
                                  href={row.source_url}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  onClick={(e) => e.stopPropagation()}
                                  aria-label={s.openSourceTitle}
                                  title={s.openSourceTitle}
                                  className="p-1 rounded text-slate-400 hover:text-[#0F766E] transition-colors"
                                >
                                  <ExternalLink className="w-3.5 h-3.5" />
                                </a>
                              )}
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setExpandedId(isExpanded ? null : row.product_id);
                                }}
                                aria-label={s.colDetails}
                                className="p-1 rounded text-slate-400 hover:text-[#0F2942] transition-colors cursor-pointer"
                              >
                                {isExpanded ? (
                                  <ChevronUp className="w-4 h-4" />
                                ) : (
                                  <ChevronDown className="w-4 h-4" />
                                )}
                              </button>
                            </div>
                          </td>
                        </tr>

                        {isExpanded && (
                          <tr className="bg-[#F8F9FA]">
                            <td colSpan={8} className="px-4 sm:px-6 py-5 border-t border-slate-200">
                              {dossier.isTranslating && (
                                <div className="mb-3 text-xs text-[#0F766E]">
                                  {s.translatingNote}
                                </div>
                              )}
                              <div className="grid grid-cols-1 md:grid-cols-3 gap-6 text-xs">
                                <div>
                                  <div className="font-semibold text-[#0F2942] mb-2 flex items-center gap-2 flex-wrap">
                                    <span>{s.eligibilityTitle}</span>
                                    {dossier.usingDefaultElig && (
                                      <span className="text-xs font-normal text-slate-500">
                                        · {s.defaultNote}
                                      </span>
                                    )}
                                  </div>
                                  <ul className="space-y-1.5 text-slate-700 leading-relaxed list-disc ps-4">
                                    {dossier.eligibility.slice(0, 6).map((item, i) => (
                                      <li key={i}>{item}</li>
                                    ))}
                                  </ul>
                                </div>

                                <div>
                                  <div className="font-semibold text-[#0F2942] mb-2 flex items-center gap-2 flex-wrap">
                                    <span>
                                      {s.documentsTitle} ({dossier.documents.length})
                                    </span>
                                    {dossier.usingDefaultDocs && (
                                      <span className="text-xs font-normal text-slate-500">
                                        · {s.defaultNote}
                                      </span>
                                    )}
                                  </div>
                                  <ul className="space-y-1.5 text-slate-700 leading-relaxed list-disc ps-4">
                                    {dossier.documents.slice(0, 8).map((doc, i) => (
                                      <li key={i}>{doc}</li>
                                    ))}
                                  </ul>
                                </div>

                                <div className="space-y-3">
                                  <div>
                                    <div className="font-semibold text-[#0F2942] mb-1.5">
                                      {s.metadataTitle}
                                    </div>
                                    <dl className="space-y-1.5 text-slate-600">
                                      <div className="flex justify-between gap-2">
                                        <dt className="text-slate-500">{s.colFee}</dt>
                                        <dd
                                          className="text-end text-slate-800 truncate max-w-[180px]"
                                          title={dossier.feeText !== '—' ? dossier.feeText : undefined}
                                        >
                                          {dossier.feeText}
                                        </dd>
                                      </div>
                                      <div className="flex justify-between gap-2">
                                        <dt className="text-slate-500">{s.collateralLabel}</dt>
                                        <dd className="text-slate-800">
                                          {row.collateral_required === null
                                            ? '—'
                                            : row.collateral_required
                                            ? s.required
                                            : s.notRequired}
                                        </dd>
                                      </div>
                                      <div className="flex justify-between gap-2">
                                        <dt className="text-slate-500">{s.missingFieldsLabel}</dt>
                                        <dd className="text-slate-800 tabular-nums">
                                          {row.missing_fields.length === 0
                                            ? s.none
                                            : row.missing_fields.length}
                                        </dd>
                                      </div>
                                      {row.verified_at && (
                                        <div className="flex justify-between gap-2">
                                          <dt className="text-slate-500">{s.lastVerifiedLabel}</dt>
                                          <dd className="text-slate-800 tabular-nums">
                                            {new Date(row.verified_at).toLocaleDateString('en-IN')}
                                          </dd>
                                        </div>
                                      )}
                                    </dl>
                                  </div>

                                  <div className="flex flex-wrap items-center gap-2 pt-3 border-t border-slate-200">
                                    {row.min_rate_pct && row.min_rate_pct > 0 && (
                                      <button
                                        type="button"
                                        onClick={() =>
                                          onCalculateEmi({
                                            category: (row.primary_category as LoanCategory) || 'home',
                                            amount: row.max_amount_inr
                                              ? Math.min(row.max_amount_inr, 2500000)
                                              : 1000000,
                                            rate: row.min_rate_pct!,
                                            tenureYears: row.max_months
                                              ? Math.max(1, Math.min(30, Math.round(row.max_months / 12)))
                                              : 5,
                                          })
                                        }
                                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white font-semibold text-xs transition-colors cursor-pointer"
                                      >
                                        <Calculator className="w-3.5 h-3.5" />
                                        <span>{s.calculateEmi}</span>
                                      </button>
                                    )}
                                    <button
                                      type="button"
                                      onClick={() =>
                                        onAskAi(
                                          `${localBank} — ${dossier.loanName}: ${s.eligibilityTitle}, ${s.colRate}, ${s.colFee}`
                                        )
                                      }
                                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 border border-slate-300 text-slate-700 font-medium text-xs transition-colors cursor-pointer"
                                    >
                                      <MessageSquare className="w-3.5 h-3.5 text-[#0F766E]" />
                                      <span>{s.askAi}</span>
                                    </button>
                                  </div>
                                </div>
                              </div>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}

          {/* Pagination Bar */}
          {!loading && !error && filteredAndSorted.length > 0 && (
            <div className="px-4 py-3 border-t border-slate-200 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs text-slate-600">
              <div className="tabular-nums">
                {s.showingRange(
                  startIdx + 1,
                  Math.min(startIdx + pageSize, filteredAndSorted.length),
                  filteredAndSorted.length
                )}
              </div>

              <div className="flex items-center gap-3">
                <select
                  value={pageSize}
                  onChange={(e) => setPageSize(Number(e.target.value))}
                  aria-label="Rows per page"
                  className="px-2 py-1 rounded bg-white border border-slate-300 text-xs text-slate-700 focus:outline-none focus:border-[#0F2942] cursor-pointer"
                >
                  {[15, 30, 50].map((n) => (
                    <option key={n} value={n}>
                      {s.rowsPerPage(n)}
                    </option>
                  ))}
                </select>

                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={safePage <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    aria-label="Previous page"
                    className="p-1.5 rounded bg-white border border-slate-300 text-slate-700 hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                  </button>
                  <span className="px-2 tabular-nums text-slate-700">
                    {safePage} / {totalPages}
                  </span>
                  <button
                    type="button"
                    disabled={safePage >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    aria-label="Next page"
                    className="p-1.5 rounded bg-white border border-slate-300 text-slate-700 hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
                  >
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Category-Aware Side-by-Side Loan Comparison Modal */}
      {compareModalOpen && selectedRows.length > 0 && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="loan-compare-modal-title"
          onClick={() => setCompareModalOpen(false)}
        >
          <div
            className="w-full max-w-6xl max-h-[90vh] flex flex-col rounded-xl border border-slate-200 bg-white text-[#111827] shadow-xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Modal Header */}
            <div className="px-5 sm:px-6 py-4 border-b border-slate-200 bg-[#F8F9FA] flex items-center justify-between gap-3 shrink-0">
              <div className="flex items-center gap-2.5 min-w-0">
                <Scale className="w-5 h-5 text-[#0F2942] shrink-0" />
                <h3
                  id="loan-compare-modal-title"
                  className="font-display text-lg sm:text-xl font-semibold text-[#0F2942] truncate"
                >
                  {s.compareModalTitle}
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setCompareModalOpen(false)}
                aria-label={s.closeLabel}
                className="p-1.5 rounded-lg text-slate-400 hover:text-[#111827] hover:bg-slate-200/70 transition-colors cursor-pointer"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {/* Modal Body */}
            <div className="p-5 sm:p-6 overflow-y-auto flex-1">
              <div
                className={`grid grid-cols-1 gap-4 ${
                  selectedRows.length === 1
                    ? 'md:grid-cols-1 max-w-xl mx-auto'
                    : selectedRows.length === 2
                    ? 'md:grid-cols-2'
                    : 'lg:grid-cols-3'
                }`}
              >
                {selectedRows.map((row) => {
                  const dossier = getRowDossier(row);
                  const localBank = localizeBankName(row.bank_code, row.bank_name, s);
                  const localCat =
                    s.categories[row.primary_category as LoanCategory] || row.primary_category;
                  const localRateType = localizeRateType(row.rate_type, s);
                  const isLowestRate =
                    lowestComparedRate !== null &&
                    row.min_rate_pct !== null &&
                    row.min_rate_pct === lowestComparedRate;

                  return (
                    <div
                      key={row.product_id}
                      className="rounded-xl border border-slate-200 bg-[#F8F9FA] p-4 sm:p-5 flex flex-col gap-4"
                    >
                      {/* Scheme Identity + Category */}
                      <div className="border-b border-slate-200 pb-3">
                        <div className="text-xs font-medium text-[#0F766E] flex items-center gap-1.5 flex-wrap">
                          <span>{localCat}</span>
                          <span aria-hidden="true" className="text-slate-300">·</span>
                          <span className="text-slate-600">{localBank}</span>
                        </div>
                        <h4 className="mt-1 text-sm sm:text-base font-semibold text-[#0F2942] leading-snug">
                          {dossier.loanName}
                        </h4>
                      </div>

                      {/* Key Metrics */}
                      <dl className="grid grid-cols-2 gap-x-3 gap-y-3 text-xs">
                        <div>
                          <dt className="text-slate-500">{s.colRate}</dt>
                          <dd className="mt-0.5 tabular-nums font-semibold text-[#B45309]">
                            {formatRate(row.min_rate_pct, row.max_rate_pct)}
                          </dd>
                          {isLowestRate && (
                            <div className="mt-0.5 text-xs font-medium text-[#047857]">
                              {s.lowestRateLabel}
                            </div>
                          )}
                        </div>
                        <div>
                          <dt className="text-slate-500">{s.colMaxAmt}</dt>
                          <dd className="mt-0.5 tabular-nums font-semibold text-[#0F2942]">
                            {formatInrCompact(row.max_amount_inr)}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">{s.colTenure}</dt>
                          <dd className="mt-0.5 tabular-nums text-slate-700">
                            {formatTenure(row.max_months, s)}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">{s.collateralLabel}</dt>
                          <dd className="mt-0.5 text-slate-700">
                            {row.collateral_required === null
                              ? '—'
                              : row.collateral_required
                              ? s.required
                              : s.notRequired}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">{s.rateTypeLabel}</dt>
                          <dd className="mt-0.5 text-slate-700">{localRateType || '—'}</dd>
                        </div>
                        <div>
                          <dt className="text-slate-500">{s.benchmarkLabel}</dt>
                          <dd className="mt-0.5 text-slate-700 break-words">
                            {row.benchmark || '—'}
                          </dd>
                        </div>
                        <div className="col-span-2">
                          <dt className="text-slate-500">{s.colFee}</dt>
                          <dd className="mt-0.5 text-slate-700 leading-relaxed">{dossier.feeText}</dd>
                        </div>
                      </dl>

                      {/* Eligibility */}
                      <div className="border-t border-slate-200 pt-3 text-xs">
                        <div className="font-semibold text-[#0F2942] mb-1.5 flex items-center gap-1.5 flex-wrap">
                          <span>{s.eligibilityTitle}</span>
                          {dossier.usingDefaultElig && (
                            <span className="text-xs font-normal text-slate-500">
                              · {s.defaultNote}
                            </span>
                          )}
                        </div>
                        <ul className="space-y-1 text-slate-700 leading-relaxed list-disc ps-4">
                          {dossier.eligibility.slice(0, 4).map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      </div>

                      {/* Required Documents */}
                      <div className="border-t border-slate-200 pt-3 text-xs">
                        <div className="font-semibold text-[#0F2942] mb-1.5 flex items-center gap-1.5 flex-wrap">
                          <span>{s.documentsTitle}</span>
                          {dossier.usingDefaultDocs && (
                            <span className="text-xs font-normal text-slate-500">
                              · {s.defaultNote}
                            </span>
                          )}
                        </div>
                        <ul className="space-y-1 text-slate-700 leading-relaxed list-disc ps-4">
                          {dossier.documents.slice(0, 5).map((doc, i) => (
                            <li key={i}>{doc}</li>
                          ))}
                        </ul>
                      </div>

                      {/* Card Footer */}
                      <div className="mt-auto pt-3 border-t border-slate-200 flex items-center justify-between gap-2">
                        {row.min_rate_pct && row.min_rate_pct > 0 ? (
                          <button
                            type="button"
                            onClick={() => {
                              setCompareModalOpen(false);
                              onCalculateEmi({
                                category: (row.primary_category as LoanCategory) || 'home',
                                amount: row.max_amount_inr
                                  ? Math.min(row.max_amount_inr, 2500000)
                                  : 1000000,
                                rate: row.min_rate_pct!,
                                tenureYears: row.max_months
                                  ? Math.max(1, Math.min(30, Math.round(row.max_months / 12)))
                                  : 5,
                              });
                            }}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white text-xs font-semibold whitespace-nowrap cursor-pointer transition-colors"
                          >
                            <Calculator className="w-3.5 h-3.5" />
                            <span>{s.calculateEmi}</span>
                          </button>
                        ) : (
                          <span />
                        )}
                        {row.source_url && (
                          <a
                            href={row.source_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={s.openSourceTitle}
                            className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-[#0F766E] whitespace-nowrap"
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                          </a>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Modal Footer */}
            <div className="px-5 sm:px-6 py-4 border-t border-slate-200 bg-[#F8F9FA] flex flex-wrap items-center justify-between gap-3 shrink-0">
              <button
                type="button"
                onClick={() => {
                  const summaryText = selectedRows
                    .map((r) => {
                      const d = getRowDossier(r);
                      const bank = localizeBankName(r.bank_code, r.bank_name, s);
                      const cat =
                        s.categories[r.primary_category as LoanCategory] || r.primary_category;
                      return `${d.loanName} (${bank}, ${cat}, ${formatRate(r.min_rate_pct, r.max_rate_pct)})`;
                    })
                    .join(' vs ');
                  setCompareModalOpen(false);
                  onAskAi(`${s.compareModalTitle}: ${summaryText}`);
                }}
                className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#0F2942] hover:bg-[#173A5C] text-white text-xs sm:text-sm font-semibold whitespace-nowrap cursor-pointer transition-colors"
              >
                <MessageSquare className="w-4 h-4" />
                <span>{s.askAiCompare}</span>
              </button>
              <button
                type="button"
                onClick={() => setCompareModalOpen(false)}
                className="px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs sm:text-sm font-medium text-slate-700 whitespace-nowrap cursor-pointer transition-colors"
              >
                {s.closeLabel}
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
};
