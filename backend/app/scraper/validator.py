"""Validation, rate-conflict detection, and completeness auditing for scraped Canara Bank records."""

from __future__ import annotations

from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple

from app.scraper.dedup import canonicalize_url
from app.scraper.html_parser import extract_gst_details
from app.scraper.http_client import validate_application_url
from app.scraper.models import LoanProductRecord, ScraperOutput

ALLOWED_APPLICATION_STATUSES = {
    "online_application_available",
    "branch_application_required",
    "not_disclosed",
    "not_found",
    "not_applicable",
}
ALLOWED_AGE_STATUSES = {"verified", "not_found", "not_disclosed", "not_applicable"}
ALLOWED_COMPLETENESS_STATUSES = {"complete", "partial", "incomplete"}
ALLOWED_CATEGORY_SEARCH_STATUSES = {
    "searched_with_products",
    "searched_zero_products",
    "inaccessible",
    "not_listed",
}


def _resolve_bank_url_policy(
    bank_hint: Optional[str],
    allowed_hosts: Optional[FrozenSet[str]],
    allowed_suffixes: Optional[Tuple[str, ...]],
) -> Tuple[Optional[FrozenSet[str]], Optional[Tuple[str, ...]], Callable[[str], str]]:
    if allowed_hosts is not None:
        return allowed_hosts, allowed_suffixes, canonicalize_url
    low = (bank_hint or "").lower()
    if "sbi" in low or "state bank" in low:
        from app.scraper.sbi_config import (
            SBI_ALLOWED_HOSTS,
            SBI_ALLOWED_SUFFIXES,
            SBI_BASE_URL,
            SBI_CANONICAL_HOSTS,
            SBI_CANONICAL_PATH_ALIASES,
        )

        return (
            SBI_ALLOWED_HOSTS,
            allowed_suffixes if allowed_suffixes is not None else SBI_ALLOWED_SUFFIXES,
            lambda u: canonicalize_url(
                u,
                base_url=SBI_BASE_URL,
                canonical_hosts=SBI_CANONICAL_HOSTS,
                path_aliases=SBI_CANONICAL_PATH_ALIASES,
            ),
        )
    if "icici" in low:
        from app.scraper.icici_config import (
            ICICI_ALLOWED_HOSTS,
            ICICI_ALLOWED_SUFFIXES,
            ICICI_BASE_URL,
            ICICI_CANONICAL_HOSTS,
            ICICI_CANONICAL_PATH_ALIASES,
        )

        return (
            ICICI_ALLOWED_HOSTS,
            allowed_suffixes if allowed_suffixes is not None else ICICI_ALLOWED_SUFFIXES,
            lambda u: canonicalize_url(
                u,
                base_url=ICICI_BASE_URL,
                canonical_hosts=ICICI_CANONICAL_HOSTS,
                path_aliases=ICICI_CANONICAL_PATH_ALIASES,
            ),
        )
    if "hdfc" in low:
        from app.scraper.hdfc_config import (
            HDFC_ALLOWED_HOSTS,
            HDFC_ALLOWED_SUFFIXES,
        )
        from app.scraper.hdfc_parser import hdfc_canonicalize_url

        return (
            HDFC_ALLOWED_HOSTS,
            allowed_suffixes if allowed_suffixes is not None else HDFC_ALLOWED_SUFFIXES,
            hdfc_canonicalize_url,
        )
    if "axis" in low:
        from app.scraper.axis_config import (
            AXIS_ALLOWED_HOSTS,
            AXIS_ALLOWED_SUFFIXES,
        )
        from app.scraper.axis_parser import axis_canonicalize_url

        return (
            AXIS_ALLOWED_HOSTS,
            allowed_suffixes if allowed_suffixes is not None else AXIS_ALLOWED_SUFFIXES,
            axis_canonicalize_url,
        )
    if "union bank" in low or "unionbank" in low:
        from app.scraper.union_bank_config import (
            UBI_ALLOWED_HOSTS,
            UBI_ALLOWED_SUFFIXES,
        )
        from app.scraper.union_bank_parser import ubi_canonicalize_url

        return (
            UBI_ALLOWED_HOSTS,
            allowed_suffixes if allowed_suffixes is not None else UBI_ALLOWED_SUFFIXES,
            ubi_canonicalize_url,
        )
    return None, allowed_suffixes, canonicalize_url


def _is_valid_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def validate_loan_record(
    record: LoanProductRecord,
    allowed_hosts: Optional[FrozenSet[str]] = None,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
) -> List[str]:
    """Validate numerical bounds, link hygiene, source metadata, and field integrity on a single LoanProductRecord."""
    warnings: List[str] = list(record.validation_warnings or [])
    seen_warnings = set(warnings)

    def _warn(msg: str) -> None:
        if msg not in seen_warnings:
            seen_warnings.add(msg)
            warnings.append(msg)

    # Deduplicate category tags preserving order and ensuring primary_category is first/present
    clean_tags: List[str] = []
    if record.primary_category:
        clean_tags.append(record.primary_category)
    for t in record.category_tags:
        if t and t not in clean_tags:
            clean_tags.append(t)
    record.category_tags = clean_tags

    # 1. Interest rate validation
    ir = record.interest_rate
    if ir.min_rate_pct is not None and (not _is_valid_number(ir.min_rate_pct) or not (0.0 < ir.min_rate_pct <= 48.0)):
        _warn(f"Suspicious min_rate_pct={ir.min_rate_pct}; cleared to null")
        ir.min_rate_pct = None
    if ir.max_rate_pct is not None and (not _is_valid_number(ir.max_rate_pct) or not (0.0 < ir.max_rate_pct <= 48.0)):
        _warn(f"Suspicious max_rate_pct={ir.max_rate_pct}; cleared to null")
        ir.max_rate_pct = None
    if ir.min_rate_pct is not None and ir.max_rate_pct is not None and ir.min_rate_pct > ir.max_rate_pct:
        _warn(f"Inverted rate bounds {ir.min_rate_pct} > {ir.max_rate_pct}; swapped")
        ir.min_rate_pct, ir.max_rate_pct = ir.max_rate_pct, ir.min_rate_pct

    # 2. Loan amount & special_purpose_limits validation
    amt = record.loan_amount
    if amt.min_amount_inr is not None and (not _is_valid_number(amt.min_amount_inr) or amt.min_amount_inr < 0):
        amt.min_amount_inr = None
        _warn("Invalid/negative min_amount_inr cleared")
    if amt.max_amount_inr is not None and (not _is_valid_number(amt.max_amount_inr) or amt.max_amount_inr < 0):
        amt.max_amount_inr = None
        _warn("Invalid/negative max_amount_inr cleared")

    if amt.special_purpose_limits:
        dedup_spl: List[Dict[str, Any]] = []
        seen_spl: set = set()
        for spl in amt.special_purpose_limits:
            val = spl.get("max_amount_inr")
            purpose = spl.get("purpose")
            if not purpose or not _is_valid_number(val) or float(val) < 0:
                continue
            key = (str(purpose), float(val))
            if key not in seen_spl:
                seen_spl.add(key)
                dedup_spl.append({**spl, "max_amount_inr": float(val)})
        amt.special_purpose_limits = dedup_spl

    if amt.no_upper_limit is True and amt.max_amount_inr is not None:
        _warn("max_amount_inr cleared because no_upper_limit=True")
        amt.max_amount_inr = None

    if (
        amt.min_amount_inr is not None
        and amt.max_amount_inr is not None
        and amt.min_amount_inr > amt.max_amount_inr
    ):
        _warn(f"Inverted amount bounds {amt.min_amount_inr} > {amt.max_amount_inr}; swapped")
        amt.min_amount_inr, amt.max_amount_inr = amt.max_amount_inr, amt.min_amount_inr

    # 3. Age limits validation (preserve nulls, reject unrelated/out-of-range numbers)
    age = record.age_limits
    if age.min_age_years is not None and (not _is_valid_number(age.min_age_years) or not (15 <= age.min_age_years <= 80)):
        _warn(f"Implausible min_age_years={age.min_age_years}; cleared")
        age.min_age_years = None
    if age.max_age_years is not None and (not _is_valid_number(age.max_age_years) or not (18 <= age.max_age_years <= 95)):
        _warn(f"Implausible max_age_years={age.max_age_years}; cleared")
        age.max_age_years = None
    if age.age_at_loan_maturity is not None and (not _is_valid_number(age.age_at_loan_maturity) or not (25 <= age.age_at_loan_maturity <= 95)):
        _warn(f"Implausible age_at_loan_maturity={age.age_at_loan_maturity}; cleared")
        age.age_at_loan_maturity = None
    if age.min_age_years is not None and age.max_age_years is not None and age.min_age_years > age.max_age_years:
        _warn("Inverted age bounds swapped")
        age.min_age_years, age.max_age_years = age.max_age_years, age.min_age_years
    if age.min_age_years is not None and age.age_at_loan_maturity is not None and age.age_at_loan_maturity < age.min_age_years:
        _warn(f"age_at_loan_maturity={age.age_at_loan_maturity} < min_age_years={age.min_age_years}; cleared")
        age.age_at_loan_maturity = None

    # 4. Repayment tenure validation
    ten = record.repayment_tenure
    if ten.min_months is not None and (not _is_valid_number(ten.min_months) or not (1 <= ten.min_months <= 420)):
        _warn(f"Implausible min_months={ten.min_months}; cleared")
        ten.min_months = None
    if ten.max_months is not None and (not _is_valid_number(ten.max_months) or not (1 <= ten.max_months <= 420)):
        _warn(f"Implausible max_months={ten.max_months}; cleared")
        ten.max_months = None
    if ten.min_months is not None and ten.max_months is not None and ten.min_months > ten.max_months:
        ten.min_months, ten.max_months = ten.max_months, ten.min_months
        _warn("Inverted tenure bounds swapped")

    # 5. Refresh GST details on charges
    gst_app, gst_note = extract_gst_details(
        record.processing_fees,
        record.charges.processing_fees,
        record.charges.documentation_charges,
        record.charges.administrative_charges,
        record.charges.penal_charges,
        record.charges.other_charges,
        record.charges.raw_text,
    )
    if gst_app:
        record.charges.gst_applicable = True
        record.charges.gst_note = record.charges.gst_note or gst_note

    # 6. Clean any invalid application links remaining (across application_links & application_info)
    candidate_links: List[str] = list(record.application_links or [])
    if record.application_info.official_application_url:
        candidate_links.append(record.application_info.official_application_url)
    candidate_links.extend(record.application_info.alternate_application_urls or [])

    resolved_hosts, resolved_suffixes, _ = _resolve_bank_url_policy(record.bank, allowed_hosts, allowed_suffixes)
    clean_links: List[str] = []
    seen_inv = {d.get("url") for d in record.application_info.invalid_application_links if d.get("url")}
    for lnk in candidate_links:
        ok, reason = validate_application_url(
            lnk,
            allowed_hosts=resolved_hosts,
            allowed_suffixes=resolved_suffixes,
        )
        if ok:
            if lnk not in clean_links:
                clean_links.append(lnk)
        else:
            if lnk not in seen_inv:
                seen_inv.add(lnk)
                record.application_info.invalid_application_links.append(
                    {"url": lnk, "reason": reason or "invalid_url"}
                )
            _warn(f"Removed invalid application URL ({reason}): {lnk}")

    record.application_links = clean_links
    record.application_info.official_application_url = clean_links[0] if clean_links else None
    record.application_info.alternate_application_urls = clean_links[1:] if len(clean_links) > 1 else []

    # 7. Source metadata audit
    if not record.source_urls:
        _warn("Missing source_urls metadata")
    if not record.verified_at:
        _warn("Missing verified_at timestamp")

    record.validation_warnings = warnings
    record.compute_missing_fields()
    return warnings


def validate_scraper_output(
    output: ScraperOutput,
    allowed_hosts: Optional[FrozenSet[str]] = None,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
) -> List[str]:
    """
    Run automated dataset-level integrity checks across all products and reports:
    1. Duplicate product IDs or duplicate primary-identity products via secondary tags
    2. Invalid numeric fields (booleans, negative/out-of-range bounds, min > max)
    3. Category count mismatches (Products Tagged in Category, Primary Category Count, unique total)
    4. Attempted / accessible / inaccessible URL count mismatches
    5. Invalid or placeholder application links / invalid application statuses
    6. Missing source metadata (source_urls / verified_at)
    7. Incorrect completeness or strict DB-sync classifications
    8. Incorrect null / data_status handling
    """
    errors: List[str] = []
    resolved_hosts, resolved_suffixes, resolved_canon = _resolve_bank_url_policy(
        f"{output.bank} {output.base_url}", allowed_hosts, allowed_suffixes
    )

    seen_ids: Dict[str, str] = {}
    seen_primary_urls: Dict[str, str] = {}

    for prod in output.products:
        pid = (prod.product_id or "").strip()
        if not pid:
            errors.append(f"Empty product_id for loan '{prod.loan_name}'")
        elif pid in seen_ids:
            errors.append(f"Duplicate product_id '{pid}' ({seen_ids[pid]} vs {prod.loan_name})")
        else:
            seen_ids[pid] = prod.loan_name

        if not (prod.loan_name or "").strip():
            errors.append(f"Empty loan_name for product_id '{pid}'")

        if len(prod.category_tags) != len(set(prod.category_tags)):
            errors.append(f"Duplicate category_tags inside '{pid}': {prod.category_tags}")
        if prod.primary_category not in prod.category_tags:
            errors.append(f"primary_category '{prod.primary_category}' missing from category_tags in '{pid}'")

        if prod.source_urls:
            canon_primary = resolved_canon(prod.source_urls[0])
            if canon_primary in seen_primary_urls:
                errors.append(
                    f"Duplicate product via secondary tag or shared primary URL '{canon_primary}': "
                    f"'{seen_primary_urls[canon_primary]}' vs '{prod.loan_name}' ({pid})"
                )
            else:
                seen_primary_urls[canon_primary] = prod.loan_name

        # Source metadata check
        if not prod.source_urls:
            errors.append(f"Missing source_urls for '{pid}' ({prod.loan_name})")
        if not prod.verified_at:
            errors.append(f"Missing verified_at timestamp for '{pid}' ({prod.loan_name})")

        # Numeric checks
        ir = prod.interest_rate
        for fname, fval in (("min_rate_pct", ir.min_rate_pct), ("max_rate_pct", ir.max_rate_pct)):
            if fval is not None:
                if not _is_valid_number(fval) or not (0.0 < fval <= 48.0):
                    errors.append(f"Invalid {fname}={fval!r} on '{pid}'")
        if ir.min_rate_pct is not None and ir.max_rate_pct is not None and ir.min_rate_pct > ir.max_rate_pct:
            errors.append(f"min_rate_pct > max_rate_pct on '{pid}'")

        amt = prod.loan_amount
        for fname, fval in (("min_amount_inr", amt.min_amount_inr), ("max_amount_inr", amt.max_amount_inr)):
            if fval is not None:
                if not _is_valid_number(fval) or fval < 0:
                    errors.append(f"Invalid {fname}={fval!r} on '{pid}'")
        if amt.min_amount_inr is not None and amt.max_amount_inr is not None and amt.min_amount_inr > amt.max_amount_inr:
            errors.append(f"min_amount_inr > max_amount_inr on '{pid}'")
        if amt.no_upper_limit is True and amt.max_amount_inr is not None:
            errors.append(f"no_upper_limit=True alongside non-null max_amount_inr on '{pid}'")

        age = prod.age_limits
        if age.data_status not in ALLOWED_AGE_STATUSES:
            errors.append(f"Invalid age_limits.data_status={age.data_status!r} on '{pid}'")
        has_age_val = any(
            [
                age.min_age_years is not None,
                age.max_age_years is not None,
                age.age_at_loan_maturity is not None,
                bool(age.raw_text),
            ]
        )
        if age.data_status == "verified" and not has_age_val:
            errors.append(f"age_limits.data_status='verified' with all age fields null on '{pid}'")
        if age.data_status in {"not_found", "not_disclosed", "not_applicable"} and (
            age.min_age_years is not None or age.max_age_years is not None or age.age_at_loan_maturity is not None
        ):
            errors.append(f"age_limits.data_status={age.data_status!r} with non-null numeric age on '{pid}'")
        if age.min_age_years is not None and (not _is_valid_number(age.min_age_years) or not (15 <= age.min_age_years <= 80)):
            errors.append(f"Invalid min_age_years={age.min_age_years!r} on '{pid}'")
        if age.max_age_years is not None and (not _is_valid_number(age.max_age_years) or not (18 <= age.max_age_years <= 95)):
            errors.append(f"Invalid max_age_years={age.max_age_years!r} on '{pid}'")

        ten = prod.repayment_tenure
        if ten.min_months is not None and (not _is_valid_number(ten.min_months) or not (1 <= ten.min_months <= 420)):
            errors.append(f"Invalid min_months={ten.min_months!r} on '{pid}'")
        if ten.max_months is not None and (not _is_valid_number(ten.max_months) or not (1 <= ten.max_months <= 420)):
            errors.append(f"Invalid max_months={ten.max_months!r} on '{pid}'")
        if ten.min_months is not None and ten.max_months is not None and ten.min_months > ten.max_months:
            errors.append(f"min_months > max_months on '{pid}'")

        # Application links & status checks
        app_status = prod.application_info.application_status
        if app_status not in ALLOWED_APPLICATION_STATUSES:
            errors.append(f"Invalid application_status={app_status!r} on '{pid}'")
        for lnk in list(prod.application_links) + (
            [prod.application_info.official_application_url] if prod.application_info.official_application_url else []
        ) + list(prod.application_info.alternate_application_urls):
            ok, reason = validate_application_url(
                lnk,
                allowed_hosts=resolved_hosts,
                allowed_suffixes=resolved_suffixes,
            )
            if not ok:
                errors.append(f"Invalid/placeholder application link retained on '{pid}': {lnk} ({reason})")
        if prod.application_links and app_status != "online_application_available":
            errors.append(f"application_links present but application_status={app_status!r} on '{pid}'")
        if not prod.application_links and app_status == "online_application_available":
            errors.append(f"application_status='online_application_available' with empty application_links on '{pid}'")

        # Completeness & DB sync check
        if prod.data_completeness_status not in ALLOWED_COMPLETENESS_STATUSES:
            errors.append(f"Invalid data_completeness_status={prod.data_completeness_status!r} on '{pid}'")
        if not prod.missing_fields and prod.data_completeness_status != "complete":
            errors.append(f"Empty missing_fields yet data_completeness_status={prod.data_completeness_status!r} on '{pid}'")
        if prod.missing_fields and prod.data_completeness_status == "complete":
            errors.append(f"Non-empty missing_fields {prod.missing_fields} yet data_completeness_status='complete' on '{pid}'")
        expected_db = ir.min_rate_pct is not None and amt.max_amount_inr is not None
        if prod.strict_db_sync_eligible != expected_db:
            errors.append(f"strict_db_sync_eligible mismatch on '{pid}' (got {prod.strict_db_sync_eligible}, expected {expected_db})")

    # Unique product & category counts consistency
    unique_count = len(output.products)
    if output.total_products != unique_count or output.total_unique_products != unique_count:
        errors.append(
            f"Unique product count mismatch: len(products)={unique_count}, "
            f"total_products={output.total_products}, total_unique_products={output.total_unique_products}"
        )

    sum_primary = sum(e.primary_category_count for e in output.category_report.values())
    sum_tagged = sum(e.products_tagged_in_category for e in output.category_report.values())
    if sum_primary != unique_count:
        errors.append(f"Sum of primary_category_count ({sum_primary}) != unique products ({unique_count})")
    if sum_tagged != output.total_category_product_tags:
        errors.append(
            f"Sum of products_tagged_in_category ({sum_tagged}) != total_category_product_tags ({output.total_category_product_tags})"
        )

    for cat, entry in output.category_report.items():
        actual_tagged = sum(1 for p in output.products if cat in p.category_tags)
        actual_primary = sum(1 for p in output.products if p.primary_category == cat)
        if entry.products_tagged_in_category != actual_tagged:
            errors.append(
                f"Category '{cat}' products_tagged_in_category={entry.products_tagged_in_category} != actual {actual_tagged}"
            )
        if entry.primary_category_count != actual_primary:
            errors.append(
                f"Category '{cat}' primary_category_count={entry.primary_category_count} != actual {actual_primary}"
            )
        if entry.inaccessible_urls_count != len(entry.inaccessible_urls):
            errors.append(
                f"Category '{cat}' inaccessible_urls_count={entry.inaccessible_urls_count} != len(inaccessible_urls)={len(entry.inaccessible_urls)}"
            )
        if entry.search_status not in ALLOWED_CATEGORY_SEARCH_STATUSES:
            errors.append(f"Category '{cat}' invalid search_status={entry.search_status!r}")
        if entry.attempted_urls_count != entry.accessible_urls_count + entry.inaccessible_urls_count:
            errors.append(
                f"Category '{cat}' URL mismatch: attempted ({entry.attempted_urls_count}) != "
                f"accessible ({entry.accessible_urls_count}) + inaccessible ({entry.inaccessible_urls_count})"
            )

    vr = output.validation_report
    expected_not_listed = sorted(
        cat for cat, entry in output.category_report.items() if entry.search_status == "not_listed"
    )
    if sorted(output.not_listed_categories) != expected_not_listed or sorted(vr.not_listed_categories) != expected_not_listed:
        errors.append(
            f"not_listed_categories mismatch: output={output.not_listed_categories}, "
            f"validation_report={vr.not_listed_categories}, expected={expected_not_listed}"
        )
    if vr.unique_attempted_urls_count != vr.unique_accessible_urls_count + vr.unique_inaccessible_urls_count:
        errors.append(
            f"Global unique URL mismatch: attempted ({vr.unique_attempted_urls_count}) != "
            f"accessible ({vr.unique_accessible_urls_count}) + inaccessible ({vr.unique_inaccessible_urls_count})"
        )
    sum_cat_inacc = sum(e.inaccessible_urls_count for e in output.category_report.values())
    if vr.category_tagged_inaccessible_urls_sum != sum_cat_inacc:
        errors.append(
            f"category_tagged_inaccessible_urls_sum={vr.category_tagged_inaccessible_urls_sum} != sum(category inaccessible_urls_count)={sum_cat_inacc}"
        )

    return errors


def record_rate_conflict_if_any(
    record: LoanProductRecord,
    page_min: float | None,
    page_max: float | None,
    table_min: float | None,
    table_max: float | None,
    table_source_url: str | None,
    table_eff_date: str | None,
) -> Dict[str, Any] | None:
    """Detect conflicts between HTML product-page ROI and latest official rate schedule without silent overwrite."""
    if page_min is None or table_min is None:
        return None
    if abs(page_min - table_min) <= 0.15 and (page_max is None or table_max is None or abs(page_max - table_max) <= 0.15):
        return None

    conflict = {
        "product_id": record.product_id,
        "loan_name": record.loan_name,
        "product_page_rate": {"min": page_min, "max": page_max, "source": record.source_urls[0] if record.source_urls else None},
        "rate_schedule_rate": {"min": table_min, "max": table_max, "effective_date": table_eff_date, "source": table_source_url},
        "resolution": "Preferred latest official centralized rate schedule while preserving conflict entry",
    }
    record.interest_rate.conflicts.append(conflict)
    return conflict

