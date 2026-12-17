"""URL canonicalization and product deduplication across CredVaniAI's 11 loan categories."""

from __future__ import annotations

import re
from typing import Callable, Dict, FrozenSet, List, Optional, Tuple
from urllib.parse import urlparse, urlunparse

from app.scraper.config import CANARA_BASE_URL, CANONICAL_PATH_ALIASES, CHARGE_PAGE_URLS, RATE_PAGE_URLS
from app.scraper.models import LoanProductRecord

DEFAULT_CANONICAL_HOSTS: FrozenSet[str] = frozenset({"canarabank.com", "www.canarabank.com", "canarabank.bank.in"})


def canonicalize_url(
    url: str,
    base_url: str = CANARA_BASE_URL,
    canonical_hosts: Optional[FrozenSet[str]] = None,
    path_aliases: Optional[Dict[str, str]] = None,
) -> str:
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    hosts = canonical_hosts if canonical_hosts is not None else DEFAULT_CANONICAL_HOSTS
    aliases = path_aliases if path_aliases is not None else CANONICAL_PATH_ALIASES
    if host in hosts:
        scheme = "https"
        netloc = urlparse(base_url).netloc
    else:
        scheme = parsed.scheme or "https"
        netloc = parsed.netloc.lower()

    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    lower_path = path.lower()
    if lower_path in aliases:
        path = aliases[lower_path]

    return urlunparse((scheme, netloc, path, "", parsed.query, ""))


def _normalize_loan_key(name: str, strip_prefix_pattern: str = r"^(canara\s+bank\s+|yes\s+bank\s+)") -> str:
    cleaned = re.sub(r"\s+", " ", name).strip().lower()
    cleaned = re.sub(strip_prefix_pattern, "", cleaned)
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned).strip()
    return cleaned


def _merge_lists(base: List[str] | None, extra: List[str] | None) -> List[str] | None:
    combined = list(base or []) + list(extra or [])
    if not combined:
        return None
    seen = set()
    out: List[str] = []
    for item in combined:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def merge_duplicate_products_with_stats(
    records: List[LoanProductRecord],
    *,
    canonicalize_fn: Callable[[str], str] = canonicalize_url,
    shared_rate_urls: Optional[FrozenSet[str] | set] = None,
    strip_prefix_pattern: str = r"^(canara\s+bank\s+|yes\s+bank\s+)",
) -> Tuple[List[LoanProductRecord], int]:
    """Deduplicate records while preserving sources, nested structs, and returning merged count."""
    merged: Dict[str, LoanProductRecord] = {}
    url_to_key: Dict[str, str] = {}
    resolved_shared = (
        {canonicalize_fn(u) for u in shared_rate_urls}
        if shared_rate_urls is not None
        else (
            {canonicalize_fn(u) for u in RATE_PAGE_URLS.values()}
            | {canonicalize_fn(u) for u in CHARGE_PAGE_URLS.values()}
        )
    )
    duplicates_merged = 0

    for rec in records:
        canon_urls = [canonicalize_fn(u) for u in rec.source_urls if u]
        identity_urls = [u for u in canon_urls if u not in resolved_shared]
        matched_key = next((url_to_key[u] for u in identity_urls if u in url_to_key), None)
        key = matched_key or _normalize_loan_key(rec.loan_name, strip_prefix_pattern=strip_prefix_pattern)
        if not key and identity_urls:
            key = identity_urls[0]

        if key not in merged:
            rec.category_tags = list(dict.fromkeys(rec.category_tags))
            rec.source_urls = list(dict.fromkeys(canon_urls))
            rec.source_pdfs = list(dict.fromkeys(canonicalize_fn(u) for u in rec.source_pdfs))
            rec.application_links = list(dict.fromkeys(rec.application_links))
            rec.compute_missing_fields()
            merged[key] = rec
            for u in identity_urls:
                url_to_key[u] = key
            continue

        duplicates_merged += 1
        existing = merged[key]
        existing.category_tags = list(dict.fromkeys(existing.category_tags + rec.category_tags))
        existing.source_urls = list(dict.fromkeys(existing.source_urls + canon_urls))
        for u in identity_urls:
            url_to_key[u] = key
        existing.source_pdfs = list(
            dict.fromkeys(existing.source_pdfs + [canonicalize_fn(u) for u in rec.source_pdfs])
        )
        existing.application_links = list(dict.fromkeys(existing.application_links + rec.application_links))

        for k, v in rec.field_sources.items():
            existing.field_sources.setdefault(k, v)

        if not existing.description and rec.description:
            existing.description = rec.description
        if not existing.loan_purpose and rec.loan_purpose:
            existing.loan_purpose = rec.loan_purpose
        if not existing.processing_fees and rec.processing_fees:
            existing.processing_fees = rec.processing_fees
        if not existing.published_effective_date and rec.published_effective_date:
            existing.published_effective_date = rec.published_effective_date
        if not existing.credit_score_requirement and rec.credit_score_requirement:
            existing.credit_score_requirement = rec.credit_score_requirement
        if not existing.experience_requirement and rec.experience_requirement:
            existing.experience_requirement = rec.experience_requirement

        existing.target_customers = _merge_lists(existing.target_customers, rec.target_customers)
        existing.employment_types = _merge_lists(existing.employment_types, rec.employment_types)
        existing.eligibility_criteria = _merge_lists(existing.eligibility_criteria, rec.eligibility_criteria)
        existing.special_benefits = _merge_lists(existing.special_benefits, rec.special_benefits)
        existing.required_documents = _merge_lists(existing.required_documents, rec.required_documents)

        if existing.age_limits.min_age_years is None:
            existing.age_limits.min_age_years = rec.age_limits.min_age_years
        if existing.age_limits.max_age_years is None:
            existing.age_limits.max_age_years = rec.age_limits.max_age_years
        if existing.age_limits.age_at_loan_maturity is None:
            existing.age_limits.age_at_loan_maturity = rec.age_limits.age_at_loan_maturity
        if rec.age_limits.category_age_conditions:
            existing_conds = {
                (c.get("applicant_category"), c.get("condition_text"))
                for c in existing.age_limits.category_age_conditions
            }
            for cond in rec.age_limits.category_age_conditions:
                key_c = (cond.get("applicant_category"), cond.get("condition_text"))
                if key_c not in existing_conds:
                    existing_conds.add(key_c)
                    existing.age_limits.category_age_conditions.append(cond)
        if not existing.age_limits.raw_text:
            existing.age_limits.raw_text = rec.age_limits.raw_text
        if not existing.age_limits.source_url and rec.age_limits.source_url:
            existing.age_limits.source_url = rec.age_limits.source_url
        if existing.age_limits.data_status != "verified" and rec.age_limits.data_status == "verified":
            existing.age_limits.data_status = "verified"
            if rec.age_limits.source_url:
                existing.age_limits.source_url = rec.age_limits.source_url

        if existing.income_limits.min_monthly_income_inr is None:
            existing.income_limits.min_monthly_income_inr = rec.income_limits.min_monthly_income_inr
        if existing.income_limits.min_annual_income_inr is None:
            existing.income_limits.min_annual_income_inr = rec.income_limits.min_annual_income_inr
        if existing.income_limits.max_annual_income_inr is None:
            existing.income_limits.max_annual_income_inr = rec.income_limits.max_annual_income_inr
        if not existing.income_limits.raw_text:
            existing.income_limits.raw_text = rec.income_limits.raw_text

        if existing.loan_amount.min_amount_inr is None:
            existing.loan_amount.min_amount_inr = rec.loan_amount.min_amount_inr
        if existing.loan_amount.max_amount_inr is None:
            existing.loan_amount.max_amount_inr = rec.loan_amount.max_amount_inr
        if existing.loan_amount.no_upper_limit is None:
            existing.loan_amount.no_upper_limit = rec.loan_amount.no_upper_limit
        if not existing.loan_amount.income_based_multiplier:
            existing.loan_amount.income_based_multiplier = rec.loan_amount.income_based_multiplier
        if not existing.loan_amount.margin_requirement:
            existing.loan_amount.margin_requirement = rec.loan_amount.margin_requirement
        if rec.loan_amount.special_purpose_limits and not existing.loan_amount.special_purpose_limits:
            existing.loan_amount.special_purpose_limits = rec.loan_amount.special_purpose_limits
        if not existing.loan_amount.raw_text:
            existing.loan_amount.raw_text = rec.loan_amount.raw_text

        if existing.interest_rate.min_rate_pct is None:
            existing.interest_rate.min_rate_pct = rec.interest_rate.min_rate_pct
        if existing.interest_rate.max_rate_pct is None:
            existing.interest_rate.max_rate_pct = rec.interest_rate.max_rate_pct
        if not existing.interest_rate.rate_type:
            existing.interest_rate.rate_type = rec.interest_rate.rate_type
        if not existing.interest_rate.benchmark:
            existing.interest_rate.benchmark = rec.interest_rate.benchmark
        if not existing.interest_rate.spread_pct:
            existing.interest_rate.spread_pct = rec.interest_rate.spread_pct
        if existing.interest_rate.women_concession_pct is None:
            existing.interest_rate.women_concession_pct = rec.interest_rate.women_concession_pct
        if not existing.interest_rate.raw_text:
            existing.interest_rate.raw_text = rec.interest_rate.raw_text
        if not existing.interest_rate.rate_slabs and rec.interest_rate.rate_slabs:
            existing.interest_rate.rate_slabs = rec.interest_rate.rate_slabs

        if existing.repayment_tenure.min_months is None:
            existing.repayment_tenure.min_months = rec.repayment_tenure.min_months
        if existing.repayment_tenure.max_months is None:
            existing.repayment_tenure.max_months = rec.repayment_tenure.max_months
        if not existing.repayment_tenure.moratorium_period:
            existing.repayment_tenure.moratorium_period = rec.repayment_tenure.moratorium_period
        if not existing.repayment_tenure.repayment_frequency:
            existing.repayment_tenure.repayment_frequency = rec.repayment_tenure.repayment_frequency
        if not existing.repayment_tenure.prepayment_rules:
            existing.repayment_tenure.prepayment_rules = rec.repayment_tenure.prepayment_rules
        if not existing.repayment_tenure.foreclosure_charges:
            existing.repayment_tenure.foreclosure_charges = rec.repayment_tenure.foreclosure_charges
        if not existing.repayment_tenure.raw_text:
            existing.repayment_tenure.raw_text = rec.repayment_tenure.raw_text

        if not existing.charges.processing_fees and rec.charges.processing_fees:
            existing.charges.processing_fees = rec.charges.processing_fees
        if not existing.charges.documentation_charges and rec.charges.documentation_charges:
            existing.charges.documentation_charges = rec.charges.documentation_charges
        if not existing.charges.administrative_charges and rec.charges.administrative_charges:
            existing.charges.administrative_charges = rec.charges.administrative_charges
        if not existing.charges.penal_charges and rec.charges.penal_charges:
            existing.charges.penal_charges = rec.charges.penal_charges
        if not existing.charges.other_charges and rec.charges.other_charges:
            existing.charges.other_charges = rec.charges.other_charges

        if existing.collateral_requirements.is_collateral_required is None:
            existing.collateral_requirements.is_collateral_required = rec.collateral_requirements.is_collateral_required
        if not existing.collateral_requirements.raw_text and rec.collateral_requirements.raw_text:
            existing.collateral_requirements.raw_text = rec.collateral_requirements.raw_text

        existing.application_info.invalid_application_links.extend(rec.application_info.invalid_application_links)
        if "+" not in existing.extraction_method and rec.extraction_method != existing.extraction_method:
            existing.extraction_method = f"{existing.extraction_method}+{rec.extraction_method}"

        existing.compute_missing_fields()

    seen_ids: Dict[str, int] = {}
    out_records = list(merged.values())
    for rec in out_records:
        count = seen_ids.get(rec.product_id, 0) + 1
        seen_ids[rec.product_id] = count
        if count > 1:
            rec.product_id = f"{rec.product_id}-{count}"

    return out_records, duplicates_merged


def merge_duplicate_products(
    records: List[LoanProductRecord],
    *,
    canonicalize_fn: Callable[[str], str] = canonicalize_url,
    shared_rate_urls: Optional[FrozenSet[str] | set] = None,
) -> List[LoanProductRecord]:
    out, _ = merge_duplicate_products_with_stats(
        records,
        canonicalize_fn=canonicalize_fn,
        shared_rate_urls=shared_rate_urls,
    )
    return out
