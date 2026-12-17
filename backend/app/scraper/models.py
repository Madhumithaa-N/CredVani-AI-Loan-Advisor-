"""Pydantic models for Canara Bank scraped loan products (strict null-preserving & validated schema)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgeLimits(BaseModel):
    min_age_years: Optional[int] = None
    max_age_years: Optional[int] = None
    age_at_loan_maturity: Optional[int] = None
    category_age_conditions: List[Dict[str, Any]] = Field(default_factory=list)
    raw_text: Optional[str] = None
    data_status: str = "not_found"  # "verified" | "not_found" | "not_disclosed" | "not_applicable"
    source_url: Optional[str] = None


class IncomeLimits(BaseModel):
    min_monthly_income_inr: Optional[float] = None
    min_annual_income_inr: Optional[float] = None
    max_annual_income_inr: Optional[float] = None
    raw_text: Optional[str] = None


class LoanAmountRange(BaseModel):
    min_amount_inr: Optional[float] = None
    max_amount_inr: Optional[float] = None
    no_upper_limit: Optional[bool] = None
    income_based_multiplier: Optional[str] = None
    margin_requirement: Optional[str] = None
    special_purpose_limits: List[Dict[str, Any]] = Field(default_factory=list)
    raw_text: Optional[str] = None


class InterestRateInfo(BaseModel):
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None  # "Floating" | "Fixed" | "Floating / Fixed"
    benchmark: Optional[str] = None
    spread_pct: Optional[str] = None
    women_concession_pct: Optional[float] = None
    category_concessions: List[str] = Field(default_factory=list)
    effective_date: Optional[str] = None
    raw_text: Optional[str] = None
    rate_slabs: List[Dict[str, Any]] = Field(default_factory=list)
    conflicts: List[Dict[str, Any]] = Field(default_factory=list)


class RepaymentTenure(BaseModel):
    min_months: Optional[int] = None
    max_months: Optional[int] = None
    moratorium_period: Optional[str] = None
    repayment_frequency: Optional[str] = None
    prepayment_rules: Optional[str] = None
    foreclosure_charges: Optional[str] = None
    raw_text: Optional[str] = None


class ChargesInfo(BaseModel):
    processing_fees: Optional[str] = None
    documentation_charges: Optional[str] = None
    administrative_charges: Optional[str] = None
    penal_charges: Optional[str] = None
    other_charges: Optional[str] = None
    gst_applicable: Optional[bool] = None
    gst_note: Optional[str] = None
    raw_text: Optional[str] = None


class DocumentsBreakdown(BaseModel):
    identity_proof: List[str] = Field(default_factory=list)
    address_proof: List[str] = Field(default_factory=list)
    income_proof: List[str] = Field(default_factory=list)
    bank_statements: List[str] = Field(default_factory=list)
    property_or_collateral_docs: List[str] = Field(default_factory=list)
    other_documents: List[str] = Field(default_factory=list)


class CollateralInfo(BaseModel):
    is_collateral_required: Optional[bool] = None
    collateral_free_limit_inr: Optional[float] = None
    primary_security: Optional[str] = None
    collateral_security: Optional[str] = None
    guarantor_requirement: Optional[str] = None
    raw_text: Optional[str] = None


class SpecialFeaturesInfo(BaseModel):
    women_concessions: List[str] = Field(default_factory=list)
    student_concessions: List[str] = Field(default_factory=list)
    disability_benefits: List[str] = Field(default_factory=list)
    government_subsidies: List[str] = Field(default_factory=list)
    special_conditions: List[str] = Field(default_factory=list)
    tax_benefits: List[str] = Field(default_factory=list)
    insurance_requirements: Optional[str] = None
    insurance_charges: Optional[str] = None
    terms_and_conditions: List[str] = Field(default_factory=list)


class ApplicationDetails(BaseModel):
    application_status: str = "not_disclosed"  # "online_application_available" | "branch_application_required" | "not_disclosed" | "not_found" | "not_applicable"
    official_application_url: Optional[str] = None
    alternate_application_urls: List[str] = Field(default_factory=list)
    invalid_application_links: List[Dict[str, str]] = Field(default_factory=list)
    application_procedure: List[str] = Field(default_factory=list)
    branch_and_contact: Dict[str, Any] = Field(default_factory=dict)


class LoanProductRecord(BaseModel):
    product_id: str
    bank: str = "canara_bank"
    bank_name: str = "Canara Bank"
    loan_name: str
    primary_category: str
    category_tags: List[str] = Field(default_factory=list)
    description: Optional[str] = None
    loan_purpose: Optional[str] = None
    target_customers: Optional[List[str]] = None
    eligibility_criteria: Optional[List[str]] = None
    employment_types: Optional[List[str]] = None
    credit_score_requirement: Optional[str] = None
    experience_requirement: Optional[str] = None
    age_limits: AgeLimits = Field(default_factory=AgeLimits)
    income_limits: IncomeLimits = Field(default_factory=IncomeLimits)
    loan_amount: LoanAmountRange = Field(default_factory=LoanAmountRange)
    interest_rate: InterestRateInfo = Field(default_factory=InterestRateInfo)
    repayment_tenure: RepaymentTenure = Field(default_factory=RepaymentTenure)
    processing_fees: Optional[str] = None
    charges: ChargesInfo = Field(default_factory=ChargesInfo)
    special_benefits: Optional[List[str]] = None
    special_features: SpecialFeaturesInfo = Field(default_factory=SpecialFeaturesInfo)
    collateral_requirements: CollateralInfo = Field(default_factory=CollateralInfo)
    required_documents: Optional[List[str]] = None
    documents_breakdown: DocumentsBreakdown = Field(default_factory=DocumentsBreakdown)
    application_links: List[str] = Field(default_factory=list)
    application_info: ApplicationDetails = Field(default_factory=ApplicationDetails)
    source_urls: List[str] = Field(default_factory=list)
    source_pdfs: List[str] = Field(default_factory=list)
    field_sources: Dict[str, str] = Field(default_factory=dict)
    field_status: Dict[str, str] = Field(default_factory=dict)  # verified | not_applicable | not_disclosed | not_found | online_application_available | branch_application_required
    extraction_method: str = "requests_bs4"
    is_js_rendered: bool = False
    data_completeness_status: str = "incomplete"  # complete | partial | incomplete
    strict_db_sync_eligible: bool = False  # min_rate_pct != None and max_amount_inr != None (does NOT imply record is complete)
    missing_fields: List[str] = Field(default_factory=list)
    validation_warnings: List[str] = Field(default_factory=list)
    published_effective_date: Optional[str] = None
    verified_at: str = Field(default_factory=utc_now_iso)

    def compute_missing_fields(self) -> List[str]:
        missing: List[str] = []
        status_map: Dict[str, str] = {}

        if self.description:
            status_map["description"] = "verified"
        else:
            missing.append("description")
            status_map["description"] = "not_disclosed"

        if self.eligibility_criteria:
            status_map["eligibility_criteria"] = "verified"
        else:
            missing.append("eligibility_criteria")
            status_map["eligibility_criteria"] = "not_disclosed"

        has_verified_age = (
            self.age_limits.min_age_years is not None
            or self.age_limits.max_age_years is not None
            or self.age_limits.age_at_loan_maturity is not None
            or bool(self.age_limits.raw_text)
        )
        default_age_source = self.field_sources.get("age_limits") or (self.source_urls[0] if self.source_urls else None)
        if has_verified_age:
            self.age_limits.data_status = "verified"
            if not self.age_limits.source_url:
                self.age_limits.source_url = default_age_source
            status_map["age_limits"] = "verified"
        else:
            # Institutional/group/corporate credit facilities where individual borrower age norms do not apply
            institutional_keywords = (
                "shg",
                "jlg",
                "micro finance",
                "micro credit group",
                "treds",
                "letter of credit",
                "export finance",
                "packing credit",
                "working capital finance",
                "term loans",
                "quasi equity",
                "reimbursement of investment",
                "cluster",
                "fpo",
            )
            low_name = self.loan_name.lower()
            if any(k in low_name for k in institutional_keywords):
                self.age_limits.data_status = "not_applicable"
                self.age_limits.source_url = self.age_limits.source_url or default_age_source
                status_map["age_limits"] = "not_applicable"
            elif self.eligibility_criteria or self.description:
                # Official product source was retrieved and has product/eligibility text, but does not disclose age limits
                self.age_limits.data_status = "not_disclosed"
                self.age_limits.source_url = self.age_limits.source_url or default_age_source
                missing.append("age_limits")
                status_map["age_limits"] = "not_disclosed"
            else:
                self.age_limits.data_status = "not_found"
                self.age_limits.source_url = self.age_limits.source_url or default_age_source
                missing.append("age_limits")
                status_map["age_limits"] = "not_found"

        if (
            self.income_limits.min_monthly_income_inr is not None
            or self.income_limits.min_annual_income_inr is not None
            or self.income_limits.max_annual_income_inr is not None
            or self.income_limits.raw_text
        ):
            status_map["income_limits"] = "verified"
        else:
            if self.primary_category in {"education", "gold"}:
                status_map["income_limits"] = "not_applicable"
            else:
                missing.append("income_limits")
                status_map["income_limits"] = "not_disclosed"

        if (
            self.loan_amount.min_amount_inr is not None
            or self.loan_amount.max_amount_inr is not None
            or self.loan_amount.no_upper_limit is not None
            or self.loan_amount.income_based_multiplier
            or bool(self.loan_amount.special_purpose_limits)
            or self.loan_amount.raw_text
        ):
            status_map["loan_amount"] = "verified"
        else:
            missing.append("loan_amount")
            status_map["loan_amount"] = "not_disclosed"

        if (
            self.interest_rate.min_rate_pct is not None
            or self.interest_rate.max_rate_pct is not None
            or self.interest_rate.rate_slabs
            or self.interest_rate.raw_text
        ):
            status_map["interest_rate"] = "verified"
        else:
            missing.append("interest_rate")
            status_map["interest_rate"] = "not_disclosed"

        if (
            self.repayment_tenure.min_months is not None
            or self.repayment_tenure.max_months is not None
            or self.repayment_tenure.raw_text
        ):
            status_map["repayment_tenure"] = "verified"
        else:
            if self.primary_category == "credit_line" and "credit card" in self.loan_name.lower():
                status_map["repayment_tenure"] = "not_applicable"
            else:
                missing.append("repayment_tenure")
                status_map["repayment_tenure"] = "not_disclosed"

        if self.processing_fees or self.charges.processing_fees or self.charges.raw_text:
            status_map["processing_fees"] = "verified"
        else:
            missing.append("processing_fees")
            status_map["processing_fees"] = "not_disclosed"

        if (
            self.collateral_requirements.is_collateral_required is not None
            or self.collateral_requirements.primary_security
            or self.collateral_requirements.collateral_security
            or self.collateral_requirements.raw_text
        ):
            status_map["collateral_requirements"] = "verified"
        else:
            status_map["collateral_requirements"] = "not_disclosed"

        if self.special_benefits:
            status_map["special_benefits"] = "verified"
        else:
            missing.append("special_benefits")
            status_map["special_benefits"] = "not_disclosed"

        if self.required_documents:
            status_map["required_documents"] = "verified"
        else:
            missing.append("required_documents")
            status_map["required_documents"] = "not_disclosed"

        # Explicit 5-state application_links status without treating every missing online URL as missing_fields
        low_name_app = self.loan_name.lower()
        inst_app_keywords = (
            "micro finance institutions",
            "treds",
            "letter of credit",
            "export finance",
            "packing credit",
            "quasi equity",
            "reimbursement of investment",
        )
        branch_corpus = " ".join(
            [
                " ".join(self.application_info.application_procedure or []),
                " ".join(self.required_documents or []),
                self.description or "",
                self.loan_purpose or "",
                " ".join(self.eligibility_criteria or []),
                " ".join(self.special_benefits or []),
            ]
        ).lower()
        has_branch_origination = bool(self.application_info.application_procedure) or any(
            kw in branch_corpus
            for kw in (
                "nearest branch",
                "base branch",
                "controlling office",
                "regional office",
                "submit at branch",
                "apply at branch",
                "application form",
                "duly filled",
                "branch",
            )
        )

        if self.application_links:
            app_status = "online_application_available"
        elif self.application_info.invalid_application_links:
            app_status = "not_found"
            missing.append("application_links")
        elif any(k in low_name_app for k in inst_app_keywords):
            app_status = "not_applicable"
        elif has_branch_origination:
            app_status = "branch_application_required"
        else:
            app_status = "not_disclosed"

        self.application_info.application_status = app_status
        status_map["application_links"] = app_status

        self.field_status = status_map
        self.missing_fields = missing
        self.strict_db_sync_eligible = (
            self.interest_rate.min_rate_pct is not None
            and self.loan_amount.max_amount_inr is not None
        )
        if not missing:
            self.data_completeness_status = "complete"
        elif len(missing) <= 4:
            self.data_completeness_status = "partial"
        else:
            self.data_completeness_status = "incomplete"
        return missing


class ScrapeErrorRecord(BaseModel):
    url: str
    stage: str
    status_code: Optional[int] = None
    error: str
    timestamp: str = Field(default_factory=utc_now_iso)


class CategoryReportEntry(BaseModel):
    category: str
    label: str
    products_tagged_in_category: int = 0
    primary_category_count: int = 0
    status: str = "missing"  # "covered" | "limited" | "missing"
    search_status: str = "searched_zero_products"  # "searched_with_products" | "searched_zero_products" | "inaccessible" | "not_listed"
    attempted_urls_count: int = 0
    accessible_urls_count: int = 0
    inaccessible_urls_count: int = 0
    accessible_urls: List[str] = Field(default_factory=list)
    inaccessible_urls: List[str] = Field(default_factory=list)
    product_names: List[str] = Field(default_factory=list)
    missing_fields_count: Dict[str, int] = Field(default_factory=dict)
    note: Optional[str] = None

    @property
    def product_count(self) -> int:
        return self.products_tagged_in_category

    @property
    def primary_count(self) -> int:
        return self.primary_category_count


class IncompleteRecordEntry(BaseModel):
    product_id: str
    loan_name: str
    primary_category: str
    data_completeness_status: str = "incomplete"
    missing_fields: List[str] = Field(default_factory=list)
    source_urls: List[str] = Field(default_factory=list)


class IncompleteRecordsSummary(BaseModel):
    total_incomplete: int = 0
    partial_count: int = 0
    complete_count: int = 0
    by_missing_field: Dict[str, int] = Field(default_factory=dict)
    by_category_missing: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    records: List[IncompleteRecordEntry] = Field(default_factory=list)


class ValidationReport(BaseModel):
    total_products_extracted: int = 0
    total_unique_products: int = 0
    total_category_product_tags: int = 0
    total_verified_complete: int = 0
    total_partial: int = 0
    total_incomplete: int = 0
    strict_db_sync_candidates_count: int = 0
    strict_db_sync_candidate_ids: List[str] = Field(default_factory=list)
    application_status_counts: Dict[str, int] = Field(default_factory=dict)
    missing_fields_by_category: Dict[str, Dict[str, int]] = Field(default_factory=dict)
    invalid_application_links: List[Dict[str, str]] = Field(default_factory=list)
    duplicate_records_merged: int = 0
    conflicting_interest_rates: List[Dict[str, Any]] = Field(default_factory=list)
    inaccessible_sources_count: int = 0
    unique_attempted_urls_count: int = 0
    unique_accessible_urls_count: int = 0
    unique_inaccessible_urls_count: int = 0
    category_tagged_inaccessible_urls_sum: int = 0
    url_count_reconciliation_note: Optional[str] = None
    searched_categories: List[str] = Field(default_factory=list)
    zero_product_categories: List[str] = Field(default_factory=list)
    inaccessible_categories: List[str] = Field(default_factory=list)
    not_listed_categories: List[str] = Field(default_factory=list)
    verified_age_limits_count: int = 0
    not_applicable_age_limits_count: int = 0
    missing_age_limits_count: int = 0
    missing_age_limits_products: List[Dict[str, Any]] = Field(default_factory=list)
    incomplete_eligibility_products: List[Dict[str, Any]] = Field(default_factory=list)
    dataset_validation_errors: List[str] = Field(default_factory=list)


class ScraperOutput(BaseModel):
    bank: str = "Canara Bank"
    base_url: str = "https://www.canarabank.bank.in"
    generated_at: str = Field(default_factory=utc_now_iso)
    total_products: int = 0
    total_unique_products: int = 0
    total_category_product_tags: int = 0
    categories_covered: Dict[str, int] = Field(default_factory=dict)
    category_report: Dict[str, CategoryReportEntry] = Field(default_factory=dict)
    missing_categories: List[str] = Field(default_factory=list)
    searched_categories: List[str] = Field(default_factory=list)
    zero_product_categories: List[str] = Field(default_factory=list)
    inaccessible_categories: List[str] = Field(default_factory=list)
    not_listed_categories: List[str] = Field(default_factory=list)
    category_notes: Dict[str, str] = Field(default_factory=dict)
    incomplete_records_summary: IncompleteRecordsSummary = Field(default_factory=IncompleteRecordsSummary)
    validation_report: ValidationReport = Field(default_factory=ValidationReport)
    rate_benchmarks: Dict[str, Any] = Field(default_factory=dict)
    rate_sources: List[str] = Field(default_factory=list)
    errors: List[ScrapeErrorRecord] = Field(default_factory=list)
    products: List[LoanProductRecord] = Field(default_factory=list)
