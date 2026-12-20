import React, { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronDown, ExternalLink, ShieldCheck } from 'lucide-react';

export const FaqSection: React.FC = () => {
  const { t } = useTranslation();
  const [openIdx, setOpenIdx] = useState<number | null>(0);

  const faqs = [
    { q: t('faq1Q'), a: t('faq1A') },
    { q: t('faq2Q'), a: t('faq2A') },
    { q: t('faq3Q'), a: t('faq3A') },
    { q: t('faq4Q'), a: t('faq4A') },
  ];

  const officialSchemes = [
    { name: 'NHFDC Divyangjan', url: 'https://www.nhfdc.nic.in/' },
    { name: 'Stand-Up India', url: 'https://www.standupmitra.in/' },
    { name: 'Vidya Lakshmi', url: 'https://www.vidyalakshmi.co.in/' },
    { name: 'Udyam / CGTMSE', url: 'https://www.udyamimitra.in/' },
  ];

  return (
    <section
      id="faq-section"
      className="py-16 sm:py-20 bg-white border-b border-slate-200 scroll-mt-16 text-[#111827]"
    >
      <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="mb-10">
          <p className="text-xs font-medium text-[#0F766E] mb-2">
            {t('heroBadge')}
          </p>
          <h2 className="font-display text-3xl sm:text-4xl font-semibold text-[#0F2942] tracking-tight">
            {t('faqTitle')}
          </h2>
          <p className="mt-2 text-sm sm:text-base text-slate-600 leading-relaxed">
            {t('faqSubtitle')}
          </p>
        </div>

        <div className="border-t border-b border-slate-200 divide-y divide-slate-200">
          {faqs.map((item, idx) => {
            const isOpen = openIdx === idx;
            return (
              <div key={idx}>
                <button
                  type="button"
                  onClick={() => setOpenIdx(isOpen ? null : idx)}
                  aria-expanded={isOpen}
                  className="w-full py-5 text-start flex items-center justify-between gap-4 cursor-pointer hover:text-[#0F766E] transition-colors"
                >
                  <span className="text-base font-semibold text-[#0F2942] leading-snug">
                    {item.q}
                  </span>
                  <ChevronDown
                    className={`w-4 h-4 text-slate-500 shrink-0 transition-transform duration-200 ${
                      isOpen ? 'rotate-180 text-[#0F2942]' : ''
                    }`}
                  />
                </button>
                {isOpen && (
                  <div className="pb-5 pr-8 text-sm text-slate-600 leading-relaxed">
                    {item.a}
                  </div>
                )}
              </div>
            );
          })}
        </div>

        {/* Official Verified Scheme Links */}
        <div className="mt-8 flex flex-wrap items-center gap-x-5 gap-y-2.5 text-sm">
          <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500">
            <ShieldCheck className="w-4 h-4 text-[#047857]" />
            <span>{t('officialSourceLabel')}:</span>
          </span>
          {officialSchemes.map((s) => (
            <a
              key={s.url}
              href={s.url}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs font-medium text-[#0F2942] hover:text-[#0F766E] underline decoration-slate-300 underline-offset-4 hover:decoration-[#0F766E] transition-colors"
            >
              <span>{s.name}</span>
              <ExternalLink className="w-3 h-3" />
            </a>
          ))}
        </div>
      </div>
    </section>
  );
};
