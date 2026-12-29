"""Pydantic v2 models matching CredVaniAI's existing bank loan JSON schema."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RateSlab(BaseModel):
    model_config = ConfigDict(extra="allow")

    tier: Optional[str] = None
    description: Optional[str] = None
    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    spread: Optional[str] = None


class InterestRateInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    min_rate_pct: Optional[float] = None
    max_rate_pct: Optional[float] = None
    rate_type: Optional[str] = None
    benchmark: Optional[str] = None
    benchmark_rate_pct: Optional[float] = None
    spread_pct: Optional[str] = None
    women_concession_pct: Optional[float] = None
    category_concessions: List[str] = Field(default_factory=list)
    effective_date: Optional[str] = None
    raw_text: Optional[str] = None
    rate_slabs: List[RateSlab] = Field(default_factory=list)
    conflicts: List[Dict[str, Any]] = Field(default_factory=list)

    @field_validator("min_rate_pct", "max_rate_pct", "benchmark_rate_pct", "women_concession_pct")
    @classmethod
    def validate_rate_bounds(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if v <= 0 or v > 60:
            return None
        return round(float(v), 2)


class LoanAmountInfo(BaseModel):
    min_amount_inr: Optional[float] = None
    max_amount_inr: Optional[float] = None
    no_upper_limit: Optional[bool] = None
    income_based_multiplier: Optional[str] = None
    margin_requirement: Optional[str] = None
    special_purpose_limits: List[str] = Field(default_factory=list)
    raw_text: Optional[str] = None

    @field_validator("min_amount_inr", "max_amount_inr")
    @classmethod
    def validate_amount_positive(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if v < 0:
            return None
        return round(float(v), 2)


class RepaymentTenureInfo(BaseModel):
    min_months: Optional[int] = None
    max_months: Optional[int] = None
    moratorium_period: Optional[str] = None
    repayment_frequency: Optional[str] = None
    repayment_options: Optional[str] = None
    prepayment_rules: Optional[str] = None
    foreclosure_charges: Optional[str] = None
    raw_text: Optional[str] = None

    @field_validator("min_months", "max_months")
    @classmethod
    def validate_tenure_bounds(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        if v <= 0 or v > 600:
            return None
        return int(v)


class CategoryAgeCondition(BaseModel):
    applicant_category: str
    min_age_years: Optional[int] = None
    max_age_years: Optional[int] = None
    age_at_loan_maturity: Optional[int] = None
    condition_text: str


class AgeLimits(BaseModel):
    min_age_years: Optional[int] = None
    max_age_years: Optional[int] = None
    age_at_loan_maturity: Optional[int] = None
    category_age_conditions: List[CategoryAgeCondition] = Field(default_factory=list)
    raw_text: Optional[str] = None
    data_status: str = "not_disclosed"
    source_url: Optional[str] = None

    @field_validator("min_age_years", "max_age_years", "age_at_loan_maturity")
    @classmethod
    def validate_age_bounds(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return None
        if v < 15 or v > 100:
            return None
        return int(v)


class IncomeLimits(BaseModel):
    min_monthly_income_inr: Optional[float] = None
    min_annual_income_inr: Optional[float] = None
    max_annual_income_inr: Optional[float] = None
    raw_text: Optional[str] = None

    @field_validator("min_monthly_income_inr", "min_annual_income_inr", "max_annual_income_inr")
    @classmethod
    def validate_income(cls, v: Optional[float]) -> Optional[float]:
        if v is None:
            return None
        if v <= 0:
            return None
        return round(float(v), 2)


class ChargesInfo(BaseModel):
    processing_fees: Optional[str] = None
    documentation_charges: Optional[str] = None
    administrative_charges: Optional[str] = None
    penal_charges: Optional[str] = None
    other_charges: Optional[str] = None
    gst_applicable: Optional[bool] = None
    gst_note: Optional[str] = None
    raw_text: Optional[str] = None


class SpecialFeatures(BaseModel):
    women_concessions: List[str] = Field(default_factory=list)
    student_concessions: List[str] = Field(default_factory=list)
    disability_benefits: List[str] = Field(default_factory=list)
    government_subsidies: List[str] = Field(default_factory=list)
    special_conditions: List[str] = Field(default_factory=list)
    tax_benefits: List[str] = Field(default_factory=list)
    insurance_requirements: List[str] = Field(default_factory=list)
    insurance_charges: Optional[str] = None
    terms_and_conditions: List[str] = Field(default_factory=list)


class CollateralRequirements(BaseModel):
    is_collateral_required: Optional[bool] = None
    collateral_free_limit_inr: Optional[float] = None
    primary_security: Optional[str] = None
    collateral_security: Optional[str] = None
    guarantor_requirement: Optional[str] = None
    raw_text: Optional[str] = None


class DocumentsBreakdown(BaseModel):
    identity_proof: List[str] = Field(default_factory=list)
    address_proof: List[str] = Field(default_factory=list)
    income_proof: List[str] = Field(default_factory=list)
    bank_statements: List[str] = Field(default_factory=list)
    property_or_collateral_docs: List[str] = Field(default_factory=list)
    other_documents: List[str] = Field(default_factory=list)


class ApplicationInfo(BaseModel):
    application_status: str = "branch_or_not_disclosed"
    official_application_url: Optional[str] = None
    alternate_application_urls: List[str] = Field(default_factory=list)
    invalid_application_links: List[Dict[str, str]] = Field(default_factory=list)
    application_procedure: List[str] = Field(default_factory=list)
    branch_and_contact: Dict[str, Any] = Field(default_factory=dict)


class LoanProduct(BaseModel):
    """Canonical CredVaniAI loan product record — never fabricates missing fields."""

    product_id: str
    bank: str = "indian_overseas_bank"
    bank_name: str = "Indian Overseas Bank"
    loan_name: str
    primary_category: str
    category_tags: List[str] = Field(default_factory=list)

    description: Optional[str] = None
    loan_purpose: Optional[str] = None
    target_customers: List[str] = Field(default_factory=list)

    eligibility_criteria: List[str] = Field(default_factory=list)
    employment_types: List[str] = Field(default_factory=list)
    credit_score_requirement: Optional[str] = None
    experience_requirement: Optional[str] = None
    age_limits: AgeLimits = Field(default_factory=AgeLimits)
    income_limits: IncomeLimits = Field(default_factory=IncomeLimits)

    loan_amount: LoanAmountInfo = Field(default_factory=LoanAmountInfo)
    interest_rate: InterestRateInfo = Field(default_factory=InterestRateInfo)
    repayment_tenure: RepaymentTenureInfo = Field(default_factory=RepaymentTenureInfo)
    processing_fees: Optional[str] = None
    charges: ChargesInfo = Field(default_factory=ChargesInfo)

    special_benefits: List[str] = Field(default_factory=list)
    special_features: SpecialFeatures = Field(default_factory=SpecialFeatures)
    collateral_requirements: CollateralRequirements = Field(default_factory=CollateralRequirements)

    required_documents: List[str] = Field(default_factory=list)
    documents_breakdown: DocumentsBreakdown = Field(default_factory=DocumentsBreakdown)

    application_links: List[str] = Field(default_factory=list)
    application_info: ApplicationInfo = Field(default_factory=ApplicationInfo)

    source_urls: List[str] = Field(default_factory=list)
    source_pdfs: List[str] = Field(default_factory=list)
    field_sources: Dict[str, str] = Field(default_factory=dict)
    field_status: Dict[str, str] = Field(default_factory=dict)

    extraction_method: str = "html_bs4"
    is_js_rendered: bool = False
    data_completeness_status: str = "incomplete"
    strict_db_sync_eligible: bool = False
    missing_fields: List[str] = Field(default_factory=list)
    validation_warnings: List[str] = Field(default_factory=list)
    published_effective_date: Optional[str] = None
    last_updated_date: Optional[str] = None
    verified_at: str


class ScrapeErrorRecord(BaseModel):
    url: str
    stage: str
    status_code: Optional[int] = None
    error: str
    timestamp: str


class BankLoanDataset(BaseModel):
    """Top-level dataset structure matching CredVaniAI's backend/data/*.json snapshots."""

    bank: str = "Indian Overseas Bank"
    base_url: str = "https://www.iob.bank.in"
    generated_at: str
    total_products: int
    total_unique_products: int
    total_category_product_tags: int
    categories_covered: Dict[str, int]
    category_report: Dict[str, Any]
    missing_categories: List[str]
    searched_categories: List[str]
    zero_product_categories: List[str]
    inaccessible_categories: List[str]
    not_listed_categories: List[str]
    category_notes: Dict[str, str]
    incomplete_records_summary: Dict[str, Any]
    validation_report: Dict[str, Any]
    rate_benchmarks: Dict[str, Any]
    rate_sources: List[str]
    errors: List[ScrapeErrorRecord]
    products: List[LoanProduct]
