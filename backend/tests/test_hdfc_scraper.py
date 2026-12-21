"""Unit and integration tests for the HDFC Bank BeautifulSoup & PDF scraper."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.hdfc_config import (
    HDFC_ALLOWED_HOSTS,
    HDFC_ALLOWED_SUFFIXES,
    HDFC_BASE_URL,
)
from app.scraper.hdfc_parser import (
    HdfcRateAndChargeRegistry,
    HdfcRateEntry,
    enrich_hdfc_product,
    extract_pagination_links,
    hdfc_canonicalize_url,
    is_hdfc_boilerplate_url,
    is_hdfc_subpage_url,
    is_hdfc_waf_or_captcha,
    merge_hdfc_subpage_into_product,
    parse_hdfc_product_html,
    parse_hdfc_rate_page_html,
    resolve_hdfc_parent_product_url,
    validate_hdfc_application_url,
)
from app.scraper.hdfc_pipeline import (
    HdfcScraper,
    RobotsTxtPolicy,
    classify_hdfc_url_categories,
    deduplicate_hdfc_products,
    save_error_log_json,
    save_output_json,
)
from app.scraper.http_client import CanaraHttpClient, is_allowed_host
from app.scraper.models import ScraperOutput
from app.scraper.validator import validate_loan_record, validate_scraper_output

SAMPLE_HDFC_HOME_HTML = """
<!doctype html>
<html>
<head><title>Home Loan - Apply Housing Loan Online upto ₹10 Crore* | HDFC Bank</title></head>
<body>
  <header class="mega-menu">
    <a href="https://applycarloan.hdfc.bank.in/DiAL/#/loans">Car Loan Apply</a>
    <a href="/calculators/home-loan-emi">EMI Calculator</a>
  </header>
  <div class="root container responsivegrid">
    <h1>Home Loans</h1>
    <p>Effective from 01 December 2026</p>
    <a href="https://connect.hdfc.bank.in/homeloans/apply?cust_source=INTERNET">Apply Now</a>
    <a href="javascript:void(0)">Quick Apply</a>
    <form><input type="text" placeholder="Mobile Number" /></form>
    <h2>Overview</h2>
    <p>Affordable housing finance for purchasing, constructing, or renovating a residential property with flexible repayment options.</p>
    <div class="cmp-accordion__item">
      <button class="cmp-accordion__button"><span class="cmp-accordion__title">Eligibility Criteria</span></button>
      <div class="cmp-accordion__panel">
        <ul>
          <li>Salaried and self-employed resident Indians.</li>
          <li>Age: 21 years to 65 years at loan maturity.</li>
          <li>Minimum Monthly Income: Rs. 25,000 per month.</li>
          <li>CIBIL Score: 700 and above preferred.</li>
        </ul>
      </div>
    </div>
    <div class="cmp-accordion__item">
      <button class="cmp-accordion__button"><span class="cmp-accordion__title">Loan Amount &amp; Interest Rate</span></button>
      <div class="cmp-accordion__panel">
        <ul>
          <li>Minimum Loan Amount: Rs. 5 Lakh</li>
          <li>Maximum Loan Amount: Rs. 10 Crore</li>
          <li>Interest Rate: 8.05% to 14.05% p.a. linked to Repo Rate 6.00%.</li>
          <li>Women borrowers get 0.05% concession on applicable ROI.</li>
          <li>LTV / Margin: Up to 90% LTV for loans up to Rs. 30 Lakh.</li>
        </ul>
      </div>
    </div>
    <div class="cmp-accordion__item">
      <button class="cmp-accordion__button"><span class="cmp-accordion__title">Fees and Charges</span></button>
      <div class="cmp-accordion__panel">
        <ul>
          <li>Processing Fee: 0.50% of loan amount or Rs. 3,000 plus applicable GST.</li>
          <li>Foreclosure Charges: Nil for floating rate home loans to individual borrowers.</li>
          <li>Prepayment: Zero part-payment charges on floating rate individual loans.</li>
          <li>Tenure: Repayment tenure up to 30 years.</li>
          <li>Tax benefit under Section 80C and Section 24(b) of Income Tax Act.</li>
        </ul>
      </div>
    </div>
    <div class="cmp-accordion__item">
      <button class="cmp-accordion__button"><span class="cmp-accordion__title">Documentation</span></button>
      <div class="cmp-accordion__panel">
        <ul>
          <li>PAN Card and Aadhaar Card</li>
          <li>Last 3 months Salary Slips and 6 months Bank Statements</li>
          <li>Property Title Deed and Approved Building Plan</li>
        </ul>
      </div>
    </div>
    <div class="cmp-accordion__item">
      <button class="cmp-accordion__button"><span class="cmp-accordion__title">How to Apply</span></button>
      <div class="cmp-accordion__panel">
        <p>Submit online application form with KYC and income documents for digital sanction.</p>
      </div>
    </div>
  </div>
  <footer><a href="/blogs/home-loan">Home Loan Blog</a></footer>
</body>
</html>
"""


def test_hdfc_host_allowlist_canonicalization_boilerplate_and_waf() -> None:
    assert is_allowed_host("https://www.hdfc.bank.in/personal-loan", HDFC_ALLOWED_HOSTS, HDFC_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://homeloans.hdfc.bank.in/housing-loans/home-loans", HDFC_ALLOWED_HOSTS, HDFC_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://www.hdfcbank.com/personal-loan", HDFC_ALLOWED_HOSTS, HDFC_ALLOWED_SUFFIXES)
    assert not is_allowed_host("https://www.fake-hdfc-loans.example/apply", HDFC_ALLOWED_HOSTS, HDFC_ALLOWED_SUFFIXES)

    # Canonicalization maps legacy hdfcbank.com -> www.hdfc.bank.in and strips UTM/marketing params
    c1 = hdfc_canonicalize_url("https://www.hdfcbank.com/personal-loan/?utm_source=ads&mc_id=123")
    c2 = hdfc_canonicalize_url("https://www.hdfc.bank.in/personal-loan")
    assert c1 == c2 == "https://www.hdfc.bank.in/personal-loan"

    # Pagination query parameter is preserved
    assert "page=2" in hdfc_canonicalize_url("https://www.hdfc.bank.in/loans?utm_source=x&page=2")

    # Home loan alias canonicalizes to homeloans.hdfc.bank.in
    assert (
        hdfc_canonicalize_url("https://www.hdfc.bank.in/home-loan")
        == "https://homeloans.hdfc.bank.in/housing-loans/home-loans"
    )

    # Boilerplate & SEO clones filtered
    assert is_hdfc_boilerplate_url("https://www.hdfc.bank.in/personal-loan/delhi")
    assert is_hdfc_boilerplate_url("https://homeloans.hdfc.bank.in/housing-loans/home-loans/home-loans-in-mumbai")
    assert is_hdfc_boilerplate_url("https://homeloans.hdfc.bank.in/housing-loans/home-loans/50-lakh-home-loan-emi")
    assert is_hdfc_boilerplate_url("https://www.hdfc.bank.in/blogs/personal-loan/tips")

    # Subpage resolution
    assert is_hdfc_subpage_url("https://www.hdfc.bank.in/personal-loan/interest-rates-and-charges")
    assert (
        resolve_hdfc_parent_product_url("https://www.hdfc.bank.in/personal-loan/eligibility-criteria")
        == "https://www.hdfc.bank.in/personal-loan"
    )

    # Application URL validator
    assert validate_hdfc_application_url("https://connect.hdfc.bank.in/homeloans/apply")[0] is True
    assert validate_hdfc_application_url("https://www.hdfc.bank.in/calculators/emi-calculator")[0] is False
    assert validate_hdfc_application_url("https://www.hdfc.bank.in/loans")[0] is False

    # WAF detection
    waf_html = "<html><body><h1>Access Denied</h1><p>You don't have permission to access this resource. Reference #18.xyz.</p></body></html>"
    assert is_hdfc_waf_or_captcha(waf_html) is True
    assert parse_hdfc_product_html(waf_html, "https://www.hdfc.bank.in/personal-loan", ["personal"], "2026-12-21T00:00:00Z") is None


def test_hdfc_pagination_link_extraction() -> None:
    html = """
    <html><body>
      <div class="pagination">
        <a rel="next" href="/msme-banking?page=2">Next</a>
        <a href="/msme-banking?page=3">3</a>
        <a href="/blogs/msme?page=2">Blog</a>
      </div>
    </body></html>
    """
    links = extract_pagination_links(html, "https://www.hdfc.bank.in/msme-banking")
    assert "https://www.hdfc.bank.in/msme-banking?page=2" in links
    assert "https://www.hdfc.bank.in/msme-banking?page=3" in links
    assert not any("/blogs/" in u for u in links)


def test_hdfc_product_html_parsing_all_8_groups_and_chrome_stripping() -> None:
    rec = parse_hdfc_product_html(
        html=SAMPLE_HDFC_HOME_HTML,
        url="https://homeloans.hdfc.bank.in/housing-loans/home-loans",
        categories=["home"],
        verified_at="2026-12-21T00:00:00Z",
    )
    assert rec is not None
    assert rec.bank == "hdfc_bank"
    assert rec.bank_name == "HDFC Bank"
    assert rec.loan_name == "Home Loans"

    # Mega-menu car loan apply link must NOT leak into Home Loans
    assert rec.application_links == ["https://connect.hdfc.bank.in/homeloans/apply"]
    assert not any("applycarloan" in u for u in rec.application_links)
    assert rec.application_info.application_status == "online_application_available"
    assert any(d["reason"] == "non_http_action" for d in rec.application_info.invalid_application_links)

    # Financial details
    assert rec.loan_amount.min_amount_inr == 500_000.0
    assert rec.loan_amount.max_amount_inr == 100_000_000.0
    assert rec.interest_rate.min_rate_pct == 8.05
    assert rec.interest_rate.max_rate_pct == 14.05
    assert rec.interest_rate.women_concession_pct == 0.05
    assert rec.interest_rate.benchmark and "Repo Rate" in rec.interest_rate.benchmark
    assert rec.repayment_tenure.max_months == 360
    assert rec.repayment_tenure.foreclosure_charges is not None
    assert rec.repayment_tenure.prepayment_rules is not None
    assert rec.processing_fees and "0.50%" in rec.processing_fees
    assert rec.charges.gst_applicable is True

    # Eligibility
    assert rec.age_limits.min_age_years == 21
    assert rec.age_limits.max_age_years == 65
    assert rec.income_limits.min_monthly_income_inr == 25_000.0
    assert rec.credit_score_requirement and "700" in rec.credit_score_requirement

    # Docs, benefits, source tracking
    assert rec.required_documents and any("PAN" in d for d in rec.required_documents)
    assert rec.special_benefits and any("Section 80C" in b for b in rec.special_benefits)
    assert rec.published_effective_date == "01 December 2026"
    assert rec.verified_at == "2026-12-21T00:00:00Z"
    assert rec.strict_db_sync_eligible is True
    validate_loan_record(rec, allowed_hosts=HDFC_ALLOWED_HOSTS, allowed_suffixes=HDFC_ALLOWED_SUFFIXES)


def test_hdfc_strict_null_preservation_for_missing_fields() -> None:
    sparse_html = """
    <html><body><div class="cmp-container">
      <h1>Kisan Shakti Loan</h1>
      <p>Short-term working capital financing for farmers. Visit your nearest HDFC Bank branch to apply.</p>
    </div></body></html>
    """
    rec = parse_hdfc_product_html(
        html=sparse_html,
        url="https://www.hdfc.bank.in/agri-banking/rural-loans/kisan-shakti-loan",
        categories=["agriculture"],
        verified_at="2026-12-21T00:00:00Z",
    )
    assert rec is not None
    assert rec.interest_rate.min_rate_pct is None
    assert rec.interest_rate.max_rate_pct is None
    assert rec.loan_amount.min_amount_inr is None
    assert rec.loan_amount.max_amount_inr is None
    assert rec.repayment_tenure.max_months is None
    assert rec.age_limits.min_age_years is None
    assert rec.age_limits.max_age_years is None
    assert rec.income_limits.min_monthly_income_inr is None
    assert rec.processing_fees is None
    assert rec.application_info.application_status == "branch_application_required"
    assert rec.strict_db_sync_eligible is False


def test_hdfc_rate_page_parser_excludes_mean_and_preserves_onwards_null() -> None:
    rate_html = """
    <html><body><div class="cmp-container">
      <p>Effective from 10 December 2026</p>
      <p>1 Year MCLR: 8.95%</p>
      <table>
        <tr><th>Category</th><th>Minimum</th><th>Maximum</th><th>Mean Rate</th></tr>
        <tr><td>Personal Loan</td><td>10.50%</td><td>24.00%</td><td>12.80%</td></tr>
        <tr><td>Processing Fee</td><td>1.50%</td><td>2.50%</td><td>2.00%</td></tr>
      </table>
    </div></body></html>
    """
    entry, _, mclr_pct, _ = parse_hdfc_rate_page_html(
        rate_html,
        "https://www.hdfc.bank.in/personal-loan/interest-rates-and-charges",
        "personal_loan_rates",
    )
    assert entry is not None
    assert mclr_pct == 8.95
    assert entry.min_rate_pct == 10.50
    assert entry.max_rate_pct == 24.00
    assert len(entry.slabs) == 1
    assert entry.slabs[0]["mean_rate_pct"] == 12.80

    # Single "onwards" rate must NOT fabricate a max_rate_pct
    onwards_html = """
    <html><body><div class="cmp-container">
      <table>
        <tr><th>Loan Type</th><th>Interest Rate</th></tr>
        <tr><td>New Car Loan</td><td>9.10% onwards</td></tr>
      </table>
    </div></body></html>
    """
    car_entry, _, _, _ = parse_hdfc_rate_page_html(
        onwards_html,
        "https://www.hdfc.bank.in/car-loan/interest-rates-and-charges",
        "car_loan_rates",
    )
    assert car_entry is not None
    assert car_entry.min_rate_pct == 9.10
    assert car_entry.max_rate_pct is None


def test_hdfc_subpage_merge_and_dedup_by_name_and_category() -> None:
    rec = parse_hdfc_product_html(
        "<html><body><div class='cmp-container'><h1>Personal Loan</h1><p>Unsecured loan for salaried professionals. Interest rate: 10.85% to 21.00% p.a.</p></div></body></html>",
        "https://www.hdfc.bank.in/personal-loan",
        ["personal"],
        "2026-12-21T00:00:00Z",
    )
    assert rec is not None
    sub_rates = """
    <html><body><div class="cmp-container">
      <p>Effective from 15 December 2026</p>
      <table>
        <tr><th>Slab</th><th>Interest Rate</th></tr>
        <tr><td>Standard</td><td>10.50% - 24.00%</td></tr>
      </table>
      <p>Processing Fee: Up to Rs. 6,500 + applicable GST.</p>
    </div></body></html>
    """
    conflicts: list = []
    merge_hdfc_subpage_into_product(
        rec,
        sub_rates,
        "https://www.hdfc.bank.in/personal-loan/interest-rates-and-charges",
        all_conflicts=conflicts,
    )
    assert rec.interest_rate.min_rate_pct == 10.50
    assert rec.interest_rate.max_rate_pct == 24.00
    assert len(conflicts) == 1
    assert rec.processing_fees and "6,500" in rec.processing_fees

    # Dedup merges same (name, category) but preserves same name across distinct categories
    home_topup = parse_hdfc_product_html(
        "<html><body><div class='cmp-container'><h1>Top-Up Loan</h1><p>Additional financing on your existing home loan.</p></div></body></html>",
        "https://homeloans.hdfc.bank.in/housing-loans/top-up-loans",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    home_topup_dup = parse_hdfc_product_html(
        "<html><body><div class='cmp-container'><h1>HDFC Bank Top-Up Loan</h1><p>Top-up facility with flexible tenure up to 15 years.</p></div></body></html>",
        "https://www.hdfc.bank.in/home-loan-top-up",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    gold_topup = parse_hdfc_product_html(
        "<html><body><div class='cmp-container'><h1>Top-Up Loan</h1><p>Instant top-up facility on your existing gold loan.</p></div></body></html>",
        "https://www.hdfc.bank.in/gold-loan/top-up-loan",
        ["gold"],
        "2026-12-21T00:00:00Z",
    )
    assert home_topup and home_topup_dup and gold_topup
    deduped, merged = deduplicate_hdfc_products([home_topup, home_topup_dup, gold_topup])
    assert merged == 1
    assert len(deduped) == 2
    assert {p.primary_category for p in deduped} == {"home", "gold"}


def test_hdfc_category_classification_and_lap_priority() -> None:
    assert "lap" in classify_hdfc_url_categories("https://homeloans.hdfc.bank.in/non-housing-loans/loan-against-property")
    assert "home" not in classify_hdfc_url_categories("https://homeloans.hdfc.bank.in/non-housing-loans/loan-against-property")
    assert classify_hdfc_url_categories("https://www.hdfc.bank.in/agri-banking/rural-loans/tractor-loan")[0] == "agriculture"
    assert classify_hdfc_url_categories("https://www.hdfc.bank.in/gold-loan")[0] == "gold"


def test_hdfc_robots_txt_error_log_and_pipeline_roundtrip(tmp_path: Path) -> None:
    robots_policy = RobotsTxtPolicy()
    robots_policy.load_from_text(
        "www.hdfc.bank.in",
        "User-agent: *\nDisallow: /personal-loan/blocked-test\nCrawl-delay: 0.1\n",
    )
    assert robots_policy.can_fetch("https://www.hdfc.bank.in/personal-loan") is True
    assert robots_policy.can_fetch("https://www.hdfc.bank.in/personal-loan/blocked-test") is False
    assert robots_policy.get_crawl_delay("https://www.hdfc.bank.in/personal-loan") == 0.1

    sitemap_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://homeloans.hdfc.bank.in/housing-loans/home-loans</loc></url>
      <url><loc>https://www.hdfc.bank.in/personal-loan/delhi</loc></url>
    </urlset>
    """

    def _mock_get(url, timeout=20, allow_redirects=True, headers=None, **kwargs):
        resp = MagicMock()
        resp.url = url
        if url.endswith("/robots.txt"):
            txt = "User-agent: *\nAllow: /\n"
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/plain"}, txt, txt.encode()
        elif url.endswith("sitemap.xml"):
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "application/xml"}, sitemap_xml, sitemap_xml.encode()
        elif url == "https://homeloans.hdfc.bank.in/housing-loans/home-loans":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, SAMPLE_HDFC_HOME_HTML, SAMPLE_HDFC_HOME_HTML.encode()
        else:
            resp.status_code, resp.headers, resp.text, resp.content = 404, {"Content-Type": "text/html"}, "", b""
        return resp

    mock_session = MagicMock()
    mock_session.get.side_effect = _mock_get
    client = CanaraHttpClient(
        delay_seconds=0,
        max_retries=0,
        captcha_retry_seconds=0,
        warmup_session=False,
        session=mock_session,
        base_url=HDFC_BASE_URL,
        allowed_hosts=HDFC_ALLOWED_HOSTS,
        allowed_suffixes=HDFC_ALLOWED_SUFFIXES,
    )
    scraper = HdfcScraper(
        client=client,
        categories_filter=["home"],
        discover_from_sitemap=True,
        discover_from_navigation=False,
        respect_robots_txt=True,
        fetch_subpages=False,
        fetch_product_pdfs=False,
        rate_registry=HdfcRateAndChargeRegistry(repo_rate_pct=6.0),
    )
    output = scraper.run()

    assert output.bank == "HDFC Bank"
    assert any(p.loan_name == "Home Loans" for p in output.products)
    assert not any("delhi" in u.lower() for p in output.products for u in p.source_urls)
    assert set(output.category_report.keys()) == set(CREDVANIAI_CATEGORIES)
    assert output.validation_report.dataset_validation_errors == []

    # Save validated JSON + separate error log JSON and verify round-trip
    out_file = tmp_path / "hdfc_loans.json"
    err_file = tmp_path / "hdfc_scrape_errors.json"
    save_output_json(output, out_file)
    save_error_log_json(scraper.errors, err_file)

    reloaded = ScraperOutput.model_validate_json(out_file.read_text(encoding="utf-8"))
    assert reloaded.bank == "HDFC Bank"
    assert validate_scraper_output(reloaded) == []

    err_payload = json.loads(err_file.read_text(encoding="utf-8"))
    assert err_payload["bank"] == "HDFC Bank"
    assert err_payload["total_errors"] == len(scraper.errors)
    assert isinstance(err_payload["failed_urls"], list)


def test_hdfc_live_format_edge_cases() -> None:
    # 1. Policy Repo Rate + spread = RHS range (must use RHS 9.15-18.00 and NOT leak 4% prepayment row or 3.15% Repo)
    lap_html = """
    <html><body><div class="cmp-container">
      <table>
        <tr><th>Particulars</th><th>Charges</th></tr>
        <tr><td>Rack Interest Rate Range</td><td>Policy Repo Rate* + 3.15% to 12.00% = 9.15% to 18.00%</td></tr>
        <tr><td></td><td>*Policy Repo Rate- 6.00%</td></tr>
        <tr><td>2.5% (+ Applicable Taxes) of principal outstanding being prepaid.</td><td>Maximum of 4% (+Applicable Taxes) of the operating limit</td></tr>
      </table>
    </div></body></html>
    """
    lap_entry, repo_pct, _, _ = parse_hdfc_rate_page_html(
        lap_html,
        "https://www.hdfc.bank.in/loan-against-property/interest-rates-and-charges",
        "lap_rates",
    )
    assert lap_entry is not None
    assert repo_pct == 6.0
    assert lap_entry.min_rate_pct == 9.15
    assert lap_entry.max_rate_pct == 18.00

    # 2. IRR table without '%' symbol (Gold Loan format)
    gold_irr_html = """
    <html><body><div class="cmp-container">
      <table>
        <tr><th>Product</th><th>Min IRR</th><th>Max IRR</th><th>Avg IRR</th></tr>
        <tr><td>GOLD LOAN</td><td>9.10</td><td>24.00</td><td>11.22</td></tr>
      </table>
    </div></body></html>
    """
    gold_entry, _, _, _ = parse_hdfc_rate_page_html(
        gold_irr_html,
        "https://www.hdfc.bank.in/gold-loan/interest-rates-and-charges",
        "gold_loan_rates",
    )
    assert gold_entry is not None
    assert gold_entry.min_rate_pct == 9.10
    assert gold_entry.max_rate_pct == 24.00

    # 3. Fee/Charges table containing "Rack Interest Rate" row (Personal Loan format)
    pl_fee_html = """
    <html><body><div class="cmp-container">
      <table>
        <tr><th>Fee</th><th>Amount to be Paid</th></tr>
        <tr><td>Rack Interest Rate</td><td>Salaried: 10.50% - 24.00%</td></tr>
        <tr><td>Processing Fee</td><td>Up to Rs. 6,500 + GST</td></tr>
      </table>
    </div></body></html>
    """
    pl_entry, _, _, _ = parse_hdfc_rate_page_html(
        pl_fee_html,
        "https://www.hdfc.bank.in/personal-loan/interest-rates-and-charges",
        "personal_loan_rates",
    )
    assert pl_entry is not None
    assert pl_entry.min_rate_pct == 10.50
    assert pl_entry.max_rate_pct == 24.00

    # 4. Boilerplate H1 ("Documents Checklist at Disbursement Stage") must fall back to title/slug
    home_html = """
    <html><head><title>Home Extension Loan | HDFC Bank</title></head>
    <body><div class="cmp-container">
      <h1>Documents Checklist at Disbursement Stage</h1>
      <p>Finance renovation or extension of your existing home with flexible tenure up to 20 years.</p>
    </div></body></html>
    """
    ext = parse_hdfc_product_html(
        home_html,
        "https://homeloans.hdfc.bank.in/housing-loans/home-extension-loan",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    assert ext is not None
    assert ext.loan_name == "Home Extension Loan"

    # 5. Spread-only "Policy Repo Rate + 2.40% to 7.70%" must NOT become min_rate_pct=7.70
    nri_html = """
    <html><head><title>NRI Home Loan | HDFC Bank</title></head>
    <body><div class="cmp-container">
      <h1>NRI Home Loan</h1>
      <p>Interest Rate: Policy Repo Rate + 2.40% to 7.70%</p>
    </div></body></html>
    """
    nri = parse_hdfc_product_html(
        nri_html,
        "https://www.hdfc.bank.in/nri-banking/home-loan",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    assert nri is not None
    assert nri.interest_rate.min_rate_pct is None

    # 6. Stand-Up India stray 30/60/90-day 28% snippet must be ignored
    sui_html = """
    <html><body><div class="cmp-container">
      <table>
        <tr><th>Tenure</th><th>Interest Rate</th></tr>
        <tr><td>30 days</td><td>28% interest annually</td></tr>
        <tr><td>60 days</td><td>28% interest annually</td></tr>
      </table>
    </div></body></html>
    """
    sui_entry, _, _, _ = parse_hdfc_rate_page_html(
        sui_html,
        "https://www.hdfc.bank.in/stand-up-india-scheme/interest-rates-and-charges",
        "stand_up_india_rates",
    )
    assert sui_entry is None

    # 7. PMAY subsidy/assistance cap must NOT become loan max_amount_inr
    pmay_html = """
    <html><head><title>Pradhan Mantri Awas Yojana - Urban 2.0</title></head>
    <body><div class="cmp-container">
      <h1>Pradhan Mantri Awas Yojana - Urban 2.0</h1>
      <p>Get interest subsidy assistance of up to Rs. 2.5 Lakh under PMAY-U 2.0.</p>
    </div></body></html>
    """
    pmay = parse_hdfc_product_html(
        pmay_html,
        "https://homeloans.hdfc.bank.in/housing-loans/pradhan-mantri-awas-yojana-urban-2-0",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    assert pmay is not None
    assert pmay.loan_amount.max_amount_inr is None

