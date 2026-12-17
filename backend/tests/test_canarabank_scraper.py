"""Unit and integration tests for the Canara Bank BeautifulSoup & PDF scraper."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.dedup import canonicalize_url, merge_duplicate_products
from app.scraper.html_parser import (
    parse_age_limits,
    parse_canara_product_html,
    parse_income_limits,
    parse_loan_amount,
    parse_repayment_tenure,
)
from app.scraper.http_client import (
    CanaraHttpClient,
    is_allowed_host,
    is_captcha_challenge,
    is_js_rendered_shell,
    validate_application_url,
)
from app.scraper.pdf_parser import extract_pdf_content, parse_agri_roi_pdf
from app.scraper.pipeline import CanaraBankScraper, save_output_json
from app.scraper.rate_extractor import (
    CanaraRateRegistry,
    match_rate_for_product,
    parse_retail_fixed_html,
    parse_retail_rllr_html,
)
from app.scraper.validator import (
    record_rate_conflict_if_any,
    validate_loan_record,
    validate_scraper_output,
)

SAMPLE_TAB_HTML = """
<!doctype html>
<html>
  <head><title>Canara Budget | Personal Loan</title></head>
  <body>
    <header><nav class="canara-navigation"><a href="/housing-loan">Housing Loan</a><a href="/documents/d/guest/cap-1">CAP</a></nav></header>
    <main>
      <div class="static-tabs-section">
        <h1 class="page-title">Canara Budget</h1>
        <ul role="tablist">
          <li><button role="tab" aria-controls="panel-apply"><a href="https://portal.digiloans.canarabank.bank.in/LoanPortal">APPLY ONLINE</a></button></li>
          <li><button role="tab" aria-controls="panel-benefits">BENEFITS</button></li>
          <li><button role="tab" aria-controls="panel-purpose">PURPOSE</button></li>
          <li><button role="tab" aria-controls="panel-features">FEATURES</button></li>
          <li><button role="tab" aria-controls="panel-elig">ELIGIBILITY</button></li>
          <li><button role="tab" aria-controls="panel-docs">REQUIRED DOCUMENTS</button></li>
          <li><button role="tab" aria-controls="panel-faqs">FAQs</button></li>
        </ul>
        <div id="panel-apply" role="tabpanel">
          <a href="https://portal.digiloans.canarabank.bank.in/LoanPortal">Apply Now</a>
          <a href="https://portal.digiloans.canarabank.bank.in/internetBanking/portal?source=CP&urn=ABC123456789&productCode=104">Sample Portal</a>
        </div>
        <div id="panel-benefits" role="tabpanel"><ul><li>No pre-payment penalty.</li><li>Quick approval.</li></ul></div>
        <div id="panel-purpose" role="tabpanel"><p>To meet any personal/domestic needs of the proposed borrower.</p></div>
        <div id="panel-features" role="tabpanel">
          <p>Quantum: Maximum Rs. 50.00 Lakh.</p>
          <p>Margin: Nil.</p>
          <p>Processing Charges: 0.50% of the Loan amount (Min Rs. 1,000, Max Rs. 5,000).</p>
          <p>Repayment Tenure: Up to 84 months in monthly EMI.</p>
          <p>Security: No collateral security required.</p>
        </div>
        <div id="panel-elig" role="tabpanel">
          <p>Confirmed salaried employees aged 21 to 60 years with 2 years of confirmed service. Minimum Net Take Home Pay should not be less than Rs. 10,000/- per month.</p>
        </div>
        <div id="panel-docs" role="tabpanel">
          <ul><li>KYC documents (Aadhaar / PAN).</li><li>Latest 6 months salary slips and Form 16.</li><li>Last 6 months bank statement.</li></ul>
          <a href="/documents/d/guest/personalloan-1">Download Form</a>
        </div>
        <div id="panel-faqs" role="tabpanel">
          <p>No prepayment penalty for closure after 12 months.</p>
        </div>
      </div>
    </main>
    <footer><a href="/UploadedFiles/Pdf/The ESG Statement - FINAL Updated25052023.pdf">ESG</a></footer>
  </body>
</html>
"""

SAMPLE_STREE_SHAKTI_TABLE_HTML = """
<!doctype html>
<html>
  <head><title>Canara stree shakti</title></head>
  <body>
    <div class="content-bg">
      <table>
        <tr><th>Particulars</th><th>Scheme guidelines</th></tr>
        <tr><td>Name of Scheme</td><td>Canara Stree Shakti</td></tr>
        <tr><td>Purpose of Loan</td><td>To finance individual Women SHG entrepreneurs under DAY NRLM.</td></tr>
        <tr><td>Eligibility</td><td>Women Member from matured DAY NRLM SHGs with 2 years record.</td></tr>
        <tr><td>Quantum of loan</td><td>Minimum: Above Rs. 50,000/- Maximum: Rs. 5,00,000/-</td></tr>
        <tr><td>Repayment Period</td><td>Term Loan: 5 Years including 3 months repayment holiday</td></tr>
        <tr><td>Documents to be obtained</td><td>Simplified loan application form and KYC document.</td></tr>
      </table>
    </div>
  </body>
</html>
"""

SAMPLE_RLLR_HTML = """
<html><body>
  <table>
    <tr><td colspan="10">RLLR OF THE BANK – 8.75%* w.e.f 05.12.2026</td></tr>
    <tr><td>1</td><td>HOUSING LOAN</td></tr>
    <tr><td>CS:1</td><td>8.75</td><td>0.00</td><td>-0.75</td><td>8.00</td><td>0.05</td><td>-0.75</td><td>8.05</td></tr>
    <tr><td>14</td><td>EDUCATION LOANS:</td></tr>
    <tr><td>b. above Rs. 7.50 lakh</td><td>8.75</td><td>1.60</td><td>10.35</td></tr>
  </table>
  <p>*Concession of 0.50% ROI extended to girl students under Education Loans</p>
</body></html>
"""

SAMPLE_FIXED_HTML = """
<html><body>
  <table>
    <tr><td colspan="8">RLLR OF THE BANK – 8.75%* w.e.f 05.12.2026</td></tr>
    <tr><td>18</td><td>Canara Readycash</td><td>8.75</td><td>0.75</td><td>2.70</td><td>12.20</td></tr>
  </table>
</body></html>
"""


def test_host_allowlist_and_js_shell_detection():
    assert is_allowed_host("https://www.canarabank.bank.in/housing-loan")
    assert is_allowed_host("https://canarabank.com/housing-loan")
    assert not is_allowed_host("https://evil.example.com/canarabank")
    assert is_js_rendered_shell('<html><body><div id="root"></div></body></html>')
    assert is_captcha_challenge('<html><body><form name="captcha_form" action="/captcha_resp"></form></body></html>')
    assert not is_js_rendered_shell(SAMPLE_TAB_HTML)

    ok, reason = validate_application_url("https://portal.digiloans.canarabank.bank.in/LoanPortal")
    assert ok and reason is None
    bad_ok, bad_reason = validate_application_url(
        "https://portal.digiloans.canarabank.bank.in/internetBanking/portal?source=CP&urn=ABC123456789&productCode=104"
    )
    assert not bad_ok and "placeholder" in (bad_reason or "")


def test_html_tab_extraction_and_boilerplate_exclusion():
    rec = parse_canara_product_html(
        html=SAMPLE_TAB_HTML,
        url="https://www.canarabank.bank.in/canara-budget",
        categories=["personal"],
        verified_at="2026-12-06T00:00:00+00:00",
    )
    assert rec.loan_name == "Canara Budget"
    assert rec.age_limits.min_age_years == 21
    assert rec.age_limits.max_age_years == 60
    assert rec.income_limits.min_monthly_income_inr == 10000.0
    assert rec.loan_amount.max_amount_inr == 5_000_000.0
    assert rec.repayment_tenure.max_months == 84
    assert rec.repayment_tenure.repayment_frequency == "Monthly (EMI)"
    assert rec.repayment_tenure.prepayment_rules is not None
    assert rec.collateral_requirements.is_collateral_required is False
    assert rec.employment_types and "Salaried" in rec.employment_types
    assert rec.documents_breakdown.identity_proof
    assert rec.documents_breakdown.income_proof
    assert rec.documents_breakdown.bank_statements
    assert "0.50%" in (rec.processing_fees or "")
    # Placeholder urn=ABC123456789 must be rejected from valid application_links and recorded in invalid list
    assert rec.application_links == ["https://portal.digiloans.canarabank.bank.in/LoanPortal"]
    assert any("ABC123456789" in d["url"] for d in rec.application_info.invalid_application_links)
    assert rec.source_pdfs == ["https://www.canarabank.bank.in/documents/d/guest/personalloan-1"]
    assert all("esg" not in p.lower() for p in rec.source_pdfs)
    assert rec.interest_rate.min_rate_pct is None
    assert "interest_rate" in rec.missing_fields


def test_table_layout_extraction_preserves_nulls():
    rec = parse_canara_product_html(
        html=SAMPLE_STREE_SHAKTI_TABLE_HTML,
        url="https://www.canarabank.bank.in/pages/canara-stree-shakti",
        categories=["women", "business"],
        verified_at="2026-12-06T00:00:00+00:00",
    )
    assert rec.loan_amount.min_amount_inr == 50000.0
    assert rec.loan_amount.max_amount_inr == 500000.0
    assert rec.repayment_tenure.max_months == 60
    assert rec.age_limits.min_age_years is None
    assert rec.income_limits.min_monthly_income_inr is None
    assert "age_limits" in rec.missing_fields


def test_rllr_and_fixed_table_parsing_and_product_matching():
    rllr, eff, products = parse_retail_rllr_html(
        SAMPLE_RLLR_HTML,
        "https://www.canarabank.bank.in/rates-of-interest-for-retail-lending-schemes-linked-to-rllr",
    )
    assert rllr == 8.75
    assert eff == "05.12.2026"
    assert products["housing loan"].min_rate_pct == 8.00
    assert products["housing loan"].max_rate_pct == 8.05
    assert products["housing loan"].women_concession_pct == 0.05
    assert products["housing loan"].rate_type == "Floating"
    assert products["education loans"].women_concession_pct == 0.50

    fixed_products = parse_retail_fixed_html(
        SAMPLE_FIXED_HTML,
        "https://www.canarabank.bank.in/pages/interest-for-retail-lending-schemes-linked-to-fixed-rate-of%20interest",
    )
    assert fixed_products["canara readycash"].min_rate_pct == 12.20
    assert fixed_products["canara readycash"].rate_type == "Fixed"

    registry = CanaraRateRegistry(
        rllr_pct=rllr,
        rllr_effective_date=eff,
        retail_rllr_products=products,
        retail_fixed_products=fixed_products,
    )
    matched = match_rate_for_product("Housing Loan", ["home"], registry)
    assert matched is not None
    assert matched.min_rate_pct == 8.00
    matched_fixed = match_rate_for_product("Canara ReadyCash", ["credit_line"], registry)
    assert matched_fixed is not None
    assert matched_fixed.min_rate_pct == 12.20


def test_dedup_merges_categories_and_canonicalizes_aliases():
    url1 = canonicalize_url("https://canarabank.com/canara-mortgages/")
    assert url1 == "https://www.canarabank.bank.in/canara-mortgage"

    r1 = parse_canara_product_html(SAMPLE_TAB_HTML, "https://www.canarabank.bank.in/canara-budget", ["personal"], "2026-12-06T00:00:00+00:00")
    r2 = parse_canara_product_html(SAMPLE_TAB_HTML, "https://canarabank.com/canara-budget/", ["women"], "2026-12-06T00:00:00+00:00")
    merged = merge_duplicate_products([r1, r2])
    assert len(merged) == 1
    assert set(merged[0].category_tags) == {"personal", "women"}
    assert merged[0].source_urls == ["https://www.canarabank.bank.in/canara-budget"]

    p1 = parse_canara_product_html(SAMPLE_STREE_SHAKTI_TABLE_HTML, "https://www.canarabank.bank.in/pages/scheme-a", ["business"], "2026-12-06T00:00:00+00:00", fallback_title="Scheme Alpha")
    p1.loan_name = "Scheme Alpha"
    p1.source_urls.append("https://www.canarabank.bank.in/pages/interest-rates-on-msme-loans")
    p2 = parse_canara_product_html(SAMPLE_STREE_SHAKTI_TABLE_HTML, "https://www.canarabank.bank.in/pages/scheme-b", ["business"], "2026-12-06T00:00:00+00:00", fallback_title="Scheme Beta")
    p2.loan_name = "Scheme Beta"
    p2.source_urls.append("https://www.canarabank.bank.in/pages/interest-rates-on-msme-loans")
    not_merged = merge_duplicate_products([p1, p2])
    assert len(not_merged) == 2


def test_special_purpose_limits_and_validator_conflict_detection():
    # Housing loan repair sub-limit must NOT pollute main loan_amount.max_amount_inr
    hl_amt = parse_loan_amount([
        "Loan for repairs/renovations: Housing Loan can be sanctioned up to Rs.15.00 Lakh to Repairs/Renovations. General housing loan is need-based finance as per project cost."
    ])
    assert hl_amt.max_amount_inr is None
    assert hl_amt.no_upper_limit is True
    assert len(hl_amt.special_purpose_limits) == 1
    assert hl_amt.special_purpose_limits[0]["purpose"] == "Repairs / Renovations"
    assert hl_amt.special_purpose_limits[0]["max_amount_inr"] == 1_500_000.0

    # "Maximum quantum is Rs. 50,000/-" extraction
    krishi_amt = parse_loan_amount(["Quantum | As per Scale of Finance, Maximum quantum is Rs. 50,000/-"])
    assert krishi_amt.max_amount_inr == 50000.0

    # Validator catches implausible bounds and logs rate conflicts
    rec = parse_canara_product_html(SAMPLE_TAB_HTML, "https://www.canarabank.bank.in/canara-budget", ["personal"], "2026-12-06T00:00:00+00:00")
    rec.interest_rate.min_rate_pct = 15.0
    rec.interest_rate.max_rate_pct = 12.0  # inverted!
    warnings = validate_loan_record(rec)
    assert rec.interest_rate.min_rate_pct == 12.0
    assert rec.interest_rate.max_rate_pct == 15.0
    assert warnings

    conflict = record_rate_conflict_if_any(rec, 12.0, 15.0, 10.5, 13.0, "https://www.canarabank.bank.in/pages/rllr", "05.12.2026")
    assert conflict is not None
    assert len(rec.interest_rate.conflicts) == 1


def test_pdf_error_handling_and_indian_unit_helpers():
    bad = extract_pdf_content(b"not a pdf")
    assert bad.error is not None
    assert parse_agri_roi_pdf(b"not a pdf")["slabs"] == []
    assert parse_age_limits("No age published").min_age_years is None
    assert parse_income_limits("Annual family income should not exceed Rs.24000/- p.a.").max_annual_income_inr == 24000.0
    assert parse_income_limits("Individual income does not exceed Rs.50000/- P A").max_annual_income_inr == 50000.0
    assert parse_loan_amount(["No upper limit on loan quantum."]).no_upper_limit is True
    amt_with_margin = parse_loan_amount(["Margin: Term Loan Upto Rs. 2.00 Lakhs - Nil Above Rs. 2.00 Lakhs - 15%"])
    assert amt_with_margin.max_amount_inr is None
    amt_with_security = parse_loan_amount([
        "Security | Loan Quantum Security to be stipulated For Loan upto Rs. 2.00 Lakhs Hypothecation",
        "Quantum | Up to Rs.2.00 lakhs - Nil Above Rs.2.00 lakhs -15-25%",
    ])
    assert amt_with_security.max_amount_inr is None
    assert parse_repayment_tenure(["Repayment up to 30 years or 75 years of age"]).max_months == 360
    range_ten = parse_repayment_tenure(["Repayable within 5 to 9 years by half yearly installments"])
    assert range_ten.min_months == 60
    assert range_ten.max_months == 108
    dup_ten = parse_repayment_tenure(["Valid for 5 years. Max. term of 5 years."])
    assert dup_ten.min_months is None
    assert dup_ten.max_months == 60


def test_pipeline_reports_categories_and_incomplete_records(tmp_path):
    assert len(CREDVANIAI_CATEGORIES) == 11
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.status_code = 404
    mock_resp.url = "https://www.canarabank.bank.in/missing"
    mock_resp.headers = {}
    mock_resp.content = b""
    mock_session.get.return_value = mock_resp

    client = CanaraHttpClient(delay_seconds=0, warmup_session=False, session=mock_session)
    scraper = CanaraBankScraper(
        client=client,
        categories_filter=["home"],
        discover_from_sitemap=False,
        fetch_product_pdfs=False,
    )
    out = scraper.run()
    assert out.total_products == 0
    assert len(out.errors) > 0
    assert len(out.missing_categories) == 11
    assert out.validation_report.inaccessible_sources_count == len(out.errors)

    out_file = tmp_path / "out.json"
    save_output_json(out, out_file)
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["bank"] == "Canara Bank"
    assert loaded["total_products"] == 0
    assert "category_report" in loaded
    assert "validation_report" in loaded
    assert "home" in loaded["inaccessible_categories"]


def test_mandatory_age_limits_patterns_and_status_distinction():
    hl = parse_age_limits(
        "Entry age of the borrower shall be less than 60 years for availing the loan & shall be able to clear the liability before attaining 75 years of age. "
        "If the entry age of the main borrower is 60 years & above, the loan shall be availed jointly with earning spouse/earning legal heirs only.",
        source_url="https://www.canarabank.bank.in/housing-loan",
    )
    assert hl.min_age_years is None
    assert hl.max_age_years == 60
    assert hl.age_at_loan_maturity == 75
    assert hl.data_status == "verified"
    assert hl.source_url == "https://www.canarabank.bank.in/housing-loan"
    assert hl.category_age_conditions

    site = parse_age_limits(
        "Age of applicant should be less than 60 years.\n"
        "10 Years OR maximum period permitted by the allotment agency for construction of house or upto 65 years of the borrower at the time of closure of loan whichever is earlier.",
        source_url="https://www.canarabank.bank.in/canara-site-loan",
    )
    assert site.min_age_years is None
    assert site.max_age_years == 60
    assert site.age_at_loan_maturity == 65
    assert site.data_status == "verified"

    pmay = parse_age_limits(
        "Age of the beneficiaries shall be 21 years to 75 years.\n"
        "The maximum repayment period is 30 years or until the applicant/co-obligant reaches 75 years of age, whichever is earlier.",
        source_url="https://www.canarabank.bank.in/pages/pradhan-mantri-awas-yojana",
    )
    assert pmay.min_age_years == 21
    assert pmay.max_age_years == 75
    assert pmay.age_at_loan_maturity == 75

    heal = parse_age_limits("Age: Minimum entry age 21 years & Maximum entry Age 55 years.")
    assert heal.min_age_years == 21
    assert heal.max_age_years == 55

    solar = parse_age_limits(
        "Age: Minimum entry age 18 years & Maximum entry Age 75 years. "
        "Wherever the age of the applicant is beyond 65 years the loan shall be sanctioned along with the co-obligation of legal heir aged below 60 years."
    )
    assert solar.min_age_years == 18
    assert solar.max_age_years == 75
    assert any(c.get("max_age_years") == 60 for c in solar.category_age_conditions)

    mf = parse_age_limits("Individual over the age of 18 years.")
    assert mf.min_age_years == 18
    assert mf.max_age_years is None

    pension = parse_age_limits(
        "Age at the time of Loan Sanction | Maximum Loan Amount | Repayment Period | Age at the time of full Repayment\n"
        "Below 60 years | 15.00 lakhs | 84 months | Up to 67 years\n"
        "60 - 70 years | 10.00 lakhs | 60 months | Up to 75 years\n"
        "70 - 75 years | 5.00 lakhs | 36 months | Up to 78 years"
    )
    assert pension.min_age_years is None
    assert pension.max_age_years == 75
    assert pension.age_at_loan_maturity == 78
    assert len(pension.category_age_conditions) == 3

    jeevan = parse_age_limits(
        "Owners of residential house/flat, who are residents of India, above 60 years of age.\n"
        "Incase of flats the age of the flat should not be more than 10 year.\n"
        "Couples will be eligible as joint borrowers and in such cases, at least one of them should be above 60 years of age and the spouse/joint borrower should be more than 55 years of age."
    )
    assert jeevan.min_age_years == 60
    assert jeevan.max_age_years is None
    assert any(c.get("min_age_years") == 55 for c in jeevan.category_age_conditions)

    emp = parse_age_limits(
        "Salaried individuals: minimum age 21 years and maximum age 60 years.\n"
        "Self-employed individuals: minimum age 23 years and maximum age 65 years."
    )
    assert emp.min_age_years == 21
    assert len(emp.category_age_conditions) == 2

    # Status distinction: institutional schemes -> not_applicable; disclosed product w/o age -> not_disclosed
    shg_rec = parse_canara_product_html(
        SAMPLE_STREE_SHAKTI_TABLE_HTML.replace("Canara Stree Shakti", "Scheme for Financing through SHGs"),
        "https://www.canarabank.bank.in/pages/Scheme-for-financing-through-shgs",
        ["agriculture"],
        "2026-12-08T00:00:00+00:00",
        fallback_title="Scheme for Financing through SHGs",
    )
    shg_rec.loan_name = "Scheme for Financing through SHGs"
    shg_rec.compute_missing_fields()
    assert shg_rec.age_limits.data_status == "not_applicable"

    retail_no_age = parse_canara_product_html(
        SAMPLE_STREE_SHAKTI_TABLE_HTML,
        "https://www.canarabank.bank.in/pages/canara-stree-shakti",
        ["women"],
        "2026-12-08T00:00:00+00:00",
    )
    assert retail_no_age.age_limits.data_status == "not_disclosed"
    assert "age_limits" in retail_no_age.missing_fields
    validate_loan_record(retail_no_age)
    assert retail_no_age.age_limits.min_age_years is None  # Never fabricated


def test_merge_scraper_outputs_recovers_categories_and_clears_stale_errors():
    from app.scraper.pipeline import _assemble_scraper_output, merge_scraper_outputs

    p_home = parse_canara_product_html(
        SAMPLE_TAB_HTML.replace("Canara Budget", "Housing Loan"),
        "https://www.canarabank.bank.in/housing-loan",
        ["home"],
        "2026-12-09T04:00:00+00:00",
        fallback_title="Housing Loan",
    )
    p_veh = parse_canara_product_html(
        SAMPLE_TAB_HTML.replace("Canara Budget", "Canara Vehicle"),
        "https://www.canarabank.bank.in/canara-vehicle",
        ["vehicle"],
        "2026-12-09T04:10:00+00:00",
        fallback_title="Canara Vehicle",
    )

    existing = _assemble_scraper_output(
        verified_at="2026-12-09T04:00:00+00:00",
        deduped=[p_home],
        duplicates_merged=0,
        attempted_urls_by_cat={"home": ["https://www.canarabank.bank.in/housing-loan"], "vehicle": ["https://www.canarabank.bank.in/canara-vehicle"]},
        accessible_urls_by_cat={"home": ["https://www.canarabank.bank.in/housing-loan"], "vehicle": []},
        inaccessible_urls_by_cat={"home": [], "vehicle": ["https://www.canarabank.bank.in/canara-vehicle"]},
        errors=[
            {"url": "https://www.canarabank.bank.in/canara-vehicle", "stage": "product_html", "status_code": 502, "error": "HTTP 502"},
        ],
        rate_benchmarks={"rllr_pct": 8.75},
        rate_sources=["https://www.canarabank.bank.in/pages/rates-of-interest-for-retail-lending-schemes-linked-to-rllr"],
        all_conflicts=[],
    )
    assert "vehicle" in existing.inaccessible_categories

    update = _assemble_scraper_output(
        verified_at="2026-12-09T04:10:00+00:00",
        deduped=[p_veh, p_home],
        duplicates_merged=0,
        attempted_urls_by_cat={"vehicle": ["https://www.canarabank.bank.in/canara-vehicle"], "home": ["https://www.canarabank.bank.in/housing-loan"]},
        accessible_urls_by_cat={"vehicle": ["https://www.canarabank.bank.in/canara-vehicle"], "home": ["https://www.canarabank.bank.in/housing-loan"]},
        inaccessible_urls_by_cat={"vehicle": [], "home": []},
        errors=[],
        rate_benchmarks={"rllr_pct": 8.75},
        rate_sources=[],
        all_conflicts=[],
        categories_filter={"vehicle"},
    )

    merged = merge_scraper_outputs(existing, update, update_categories_filter=["vehicle"])
    assert merged.total_products == 2
    assert merged.total_unique_products == 2
    assert merged.validation_report.duplicate_records_merged == 1
    assert "vehicle" not in merged.inaccessible_categories
    assert merged.category_report["vehicle"].products_tagged_in_category == 1
    assert merged.category_report["vehicle"].primary_category_count == 1
    assert merged.category_report["vehicle"].inaccessible_urls_count == 0
    assert merged.category_report["vehicle"].attempted_urls_count == 1
    assert merged.errors == []
    assert validate_scraper_output(merged) == []


def test_chrome_stripping_and_charge_exclusion_in_loan_amount():
    chrome_html = """
    <html><head><title>Canara Demo</title></head><body>
      <main>
        <p>Text Size: A+ A</p>
        <h1>Canara Demo Loan</h1>
        <h3>Purpose</h3>
        <p>Working capital loan for retail merchants.</p>
        <h3>Quantum</h3>
        <p>Maximum – 75% of asset value with a maximum of Rs 7.50 Crore.</p>
        <p>Documentation Charges | Rs.100/- per Lakh (Minimum of Rs. 1,000/- &amp; Maximum of Rs. 25,000/-)</p>
        <p>Inspection Charges | Upto Rs.10 lacs – Rs.200 per inspection per borrower</p>
      </main>
      <div class="cp-footer">
        <p>DIVYANGJAN ACCESSIBLE CENTRES (.pdf - 353.41 KB)</p>
      </div>
    </body></html>
    """
    rec = parse_canara_product_html(chrome_html, "https://www.canarabank.bank.in/canara-demo", ["business"], "2026-12-09T05:00:00+00:00")
    assert rec.description != "Text Size: A+ A"
    assert "Working capital loan" in (rec.description or "")
    assert rec.loan_amount.min_amount_inr is None
    assert rec.loan_amount.max_amount_inr == 75_000_000.0
    assert not rec.special_features.disability_benefits

    from app.scraper.rate_extractor import _ingest_rllr_row_numbers, MatchedRateData
    entry = MatchedRateData(rate_type="Floating", benchmark="RLLR (8.75%)")
    _ingest_rllr_row_numbers(entry, ["CS:5 & CS:6", "8.75", "0.00", "3.45", "3.45", "0.00", "3.35", "12.10"], [8.75, 0.0, 3.45, 3.45, 0.0, 3.35, 12.10], None)
    # 3.45 < 5.5 must be rejected as an effective ROI
    assert entry.women_concession_pct is None
    assert all(s["effective_rate_pct"] >= 5.5 for s in entry.slabs)


def test_credit_card_limits_space_url_encoding_and_skip_urls():
    card_html = """
    <html><head><title>Rupay Select Credit Card</title></head><body>
      <main>
        <h1>Rupay Select Credit Card</h1>
        <p>Upto 50 days of interest free credit.</p>
        <table>
          <tr><th>Particulars</th><th>Details</th></tr>
          <tr><td>Credit Card Limit</td><td>Inactivity fee ₹300/- below ₹1,00,000/- per year. Maximum Credit Limit per month : | Rs.50,00,000/- &amp; Minimum limit is Rs.1,00,000/-</td></tr>
          <tr><td>Documents</td><td><a href="/documents/d/guest/Credit Card Manual">Credit Card Manual</a></td></tr>
        </table>
      </main>
    </body></html>
    """
    rec = parse_canara_product_html(card_html, "https://www.canarabank.bank.in/pages/rupay-select-credit-card", ["credit_line"], "2026-12-09T05:30:00+00:00")
    assert rec.loan_amount.min_amount_inr == 100_000.0
    assert rec.loan_amount.max_amount_inr == 5_000_000.0
    assert "https://www.canarabank.bank.in/documents/d/guest/Credit%20Card%20Manual" in rec.source_pdfs

    # special_purpose_limits counts as loan_amount coverage
    rec.loan_amount.min_amount_inr = None
    rec.loan_amount.max_amount_inr = None
    rec.loan_amount.raw_text = None
    rec.loan_amount.special_purpose_limits = [{"purpose": "Debt Swap (per member)", "max_amount_inr": 50000.0, "raw_text": "Rs. 50,000/-"}]
    rec.compute_missing_fields()
    assert "loan_amount" not in rec.missing_fields

    # Collateral slab lines ("For loan up to Rs. 2.00 lakhs ... Mortgage") must not cap max_amount_inr
    collateral_la = parse_loan_amount(
        ["Loan Quantum | For loan up to Rs. 2.00 lakhs | For loans above Rs. 2.00 lakhs | Mortgage of landed properties"]
    )
    assert collateral_la.max_amount_inr is None

    # skip_urls omits canonicalized URLs
    scraper = CanaraBankScraper(
        categories_filter=["home"],
        discover_from_sitemap=False,
        skip_urls=["https://www.canarabank.bank.in/pages/housing-loan"],
    )
    urls = {s.url for s in scraper.discover_sources()}
    assert "https://www.canarabank.bank.in/housing-loan" not in urls


def test_mastercard_sublimit_false_positive_dedup_limits_and_gst():
    mc_html = """
    <html><head><title>Mastercard gold secured credit card</title></head><body>
      <main>
        <h1>Mastercard gold secured credit card</h1>
        <p>Secured credit card against fixed deposit.</p>
        <table>
          <tr><th>Particulars</th><th>Details</th></tr>
          <tr><td>Quantum</td><td>Maximum Credit Limit Per Month ₹ 25,00,000/- | Inactivity Fee (If annual Turnover of Rs.12,000/- is not met) ₹ 150/- | Minimum credit card limit is Rs. 25,000</td></tr>
          <tr><td>Usage</td><td>Card should have been used for a minimum amount of Rs. 2500/- for purchase transactions during the billing month</td></tr>
          <tr><td>Charges</td><td>Late payment fee of Rs 250/- + GST will be charged.</td></tr>
        </table>
      </main>
    </body></html>
    """
    rec = parse_canara_product_html(
        mc_html,
        "https://www.canarabank.bank.in/pages/mastercard-gold-secured-credit-card",
        ["credit_line"],
        "2026-12-09T09:00:00+00:00",
    )
    assert rec.loan_amount.min_amount_inr == 25_000.0
    assert rec.loan_amount.max_amount_inr == 2_500_000.0
    assert rec.loan_amount.special_purpose_limits == []
    assert rec.charges.gst_applicable is True
    assert "GST" in (rec.charges.gst_note or "")

    # Duplicate special-purpose lines should be deduplicated cleanly
    dup_spl = parse_loan_amount([
        "Loan for repairs/renovations: up to Rs. 15.00 Lakh",
        "Repairs/Renovations quantum up to Rs. 15.00 Lakh",
    ])
    assert len(dup_spl.special_purpose_limits) == 1


def test_application_status_five_states_and_strict_db_sync_flag():
    # 1. online_application_available
    rec_online = parse_canara_product_html(
        SAMPLE_TAB_HTML,
        "https://www.canarabank.bank.in/canara-budget",
        ["personal"],
        "2026-12-09T09:00:00+00:00",
    )
    assert rec_online.application_info.application_status == "online_application_available"
    assert "application_links" not in rec_online.missing_fields

    # 2. not_found (only placeholder link found on page)
    broken_html = SAMPLE_TAB_HTML.replace(
        '<a href="https://portal.digiloans.canarabank.bank.in/LoanPortal">APPLY ONLINE</a>',
        "APPLY ONLINE",
    ).replace(
        '<a href="https://portal.digiloans.canarabank.bank.in/LoanPortal">Apply Now</a>',
        "",
    )
    rec_not_found = parse_canara_product_html(
        broken_html,
        "https://www.canarabank.bank.in/canara-heal",
        ["personal"],
        "2026-12-09T09:00:00+00:00",
    )
    assert rec_not_found.application_info.application_status == "not_found"
    assert "application_links" in rec_not_found.missing_fields

    # 3. branch_application_required (explicit branch submission text, NOT counted as missing_fields)
    branch_html = SAMPLE_STREE_SHAKTI_TABLE_HTML.replace(
        "Simplified loan application form and KYC document.",
        "Submit application form at nearest Canara Bank branch with KYC document.",
    )
    rec_branch = parse_canara_product_html(
        branch_html,
        "https://www.canarabank.bank.in/pages/canara-stree-shakti",
        ["women"],
        "2026-12-09T09:00:00+00:00",
    )
    assert rec_branch.application_info.application_status == "branch_application_required"
    assert "application_links" not in rec_branch.missing_fields

    # 4. not_applicable (institutional intermediary facility)
    inst_rec = parse_canara_product_html(
        SAMPLE_STREE_SHAKTI_TABLE_HTML.replace("Canara Stree Shakti", "Scheme for Financing Micro Finance Institutions"),
        "https://www.canarabank.bank.in/pages/mfi-scheme",
        ["agriculture"],
        "2026-12-09T09:00:00+00:00",
        fallback_title="Scheme for Financing Micro Finance Institutions",
    )
    inst_rec.loan_name = "Scheme for Financing Micro Finance Institutions"
    inst_rec.compute_missing_fields()
    assert inst_rec.application_info.application_status == "not_applicable"
    assert "application_links" not in inst_rec.missing_fields

    # 5. not_disclosed (no apply instructions on page, also not flagged as missing online URL failure)
    nd_rec = parse_canara_product_html(
        SAMPLE_STREE_SHAKTI_TABLE_HTML.replace("Simplified loan application form and KYC", "Identity proof and KYC"),
        "https://www.canarabank.bank.in/pages/plain-scheme",
        ["business"],
        "2026-12-09T09:00:00+00:00",
    )
    assert nd_rec.application_info.application_status == "not_disclosed"
    assert "application_links" not in nd_rec.missing_fields

    # strict_db_sync_eligible must remain independent of completeness label ("incomplete"/"partial")
    nd_rec.interest_rate.min_rate_pct = 9.5
    nd_rec.loan_amount.max_amount_inr = 500_000.0
    nd_rec.compute_missing_fields()
    assert nd_rec.strict_db_sync_eligible is True
    assert nd_rec.data_completeness_status != "complete"


def test_dataset_validator_catches_all_integrity_defects():
    from app.scraper.pipeline import _assemble_scraper_output

    p1 = parse_canara_product_html(
        SAMPLE_TAB_HTML,
        "https://www.canarabank.bank.in/housing-loan",
        ["home", "women"],
        "2026-12-09T09:00:00+00:00",
    )
    p1.interest_rate.min_rate_pct = 8.0
    # Shared rate URL appended to source_urls must NOT inflate accessible_urls_count
    p1.source_urls.append("https://www.canarabank.bank.in/rates-of-interest-for-retail-lending-schemes-linked-to-rllr")
    clean_out = _assemble_scraper_output(
        verified_at="2026-12-09T09:00:00+00:00",
        deduped=[p1],
        duplicates_merged=0,
        attempted_urls_by_cat={"home": ["https://www.canarabank.bank.in/housing-loan"], "women": ["https://www.canarabank.bank.in/housing-loan"]},
        accessible_urls_by_cat={"home": ["https://www.canarabank.bank.in/housing-loan"], "women": ["https://www.canarabank.bank.in/housing-loan"]},
        inaccessible_urls_by_cat={},
        errors=[],
        rate_benchmarks={},
        rate_sources=[],
        all_conflicts=[],
    )
    assert clean_out.total_unique_products == 1
    assert clean_out.total_category_product_tags == 2
    assert clean_out.category_report["home"].accessible_urls_count == 1
    assert validate_scraper_output(clean_out) == []

    # Mutate dataset with all 9 required defects and verify validate_scraper_output catches every single one
    broken = clean_out.model_copy(deep=True)
    p_dup = p1.model_copy(deep=True)
    # 1. Duplicate product_id + duplicate primary URL via secondary tag
    broken.products.append(p_dup)
    # 2. Invalid numeric fields (boolean, negative, min > max)
    broken.products[0].interest_rate.min_rate_pct = True  # type: ignore[assignment]
    broken.products[0].loan_amount.min_amount_inr = -50.0
    # 3. Placeholder link retained
    broken.products[0].application_links.append(
        "https://portal.digiloans.canarabank.bank.in/internetBanking/portal?urn=ABC123456789"
    )
    # 4. Missing source metadata
    broken.products[1].source_urls = []
    broken.products[1].verified_at = ""
    # 5. Incorrect completeness classification + DB-sync flag
    broken.products[0].data_completeness_status = "complete"
    broken.products[0].missing_fields = ["age_limits"]
    broken.products[0].strict_db_sync_eligible = not broken.products[0].strict_db_sync_eligible
    # 6. Incorrect null / data_status handling
    broken.products[0].age_limits.data_status = "not_disclosed"
    broken.products[0].age_limits.min_age_years = 21
    # 7 & 8. Incorrect category counts + attempted/accessible URL count mismatch
    broken.category_report["home"].products_tagged_in_category = 99
    broken.category_report["home"].attempted_urls_count = 999
    broken.validation_report.unique_attempted_urls_count = 999

    errs = validate_scraper_output(broken)
    joined = "\n".join(errs)
    assert "Duplicate product_id" in joined
    assert "Invalid min_rate_pct" in joined
    assert "Invalid min_amount_inr" in joined
    assert "placeholder" in joined.lower()
    assert "Missing source_urls" in joined
    assert "Missing verified_at" in joined
    assert "data_completeness_status='complete'" in joined
    assert "strict_db_sync_eligible mismatch" in joined
    assert "non-null numeric age" in joined
    assert "products_tagged_in_category=99" in joined
    assert "URL mismatch" in joined
    assert "Global unique URL mismatch" in joined



