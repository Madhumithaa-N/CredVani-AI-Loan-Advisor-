"""Unit, regression, and integration tests for the ICICI Bank BeautifulSoup & PDF scraper."""

from __future__ import annotations

import sys
import zlib
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES
from app.scraper.dedup import merge_duplicate_products_with_stats
from app.scraper.http_client import CanaraHttpClient, is_allowed_host
from app.scraper.icici_config import (
    ICICI_ALLOWED_HOSTS,
    ICICI_ALLOWED_SUFFIXES,
    ICICI_BASE_URL,
    ICICI_NOT_LISTED_CATEGORIES,
)
from app.scraper.icici_parser import (
    IciciRateAndChargeRegistry,
    IciciRateEntry,
    enrich_icici_product,
    icici_canonicalize_url,
    is_icici_boilerplate_url,
    is_icici_subpage_url,
    is_icici_waf_or_captcha,
    merge_icici_subpage_into_product,
    parse_icici_credit_card_mitc_pdf,
    parse_icici_product_html,
    parse_icici_rate_page_html,
    resolve_parent_product_url,
    validate_icici_application_url,
)
from app.scraper.icici_pipeline import (
    ICICI_SHARED_RATE_CHARGE_URLS,
    IciciScraper,
    save_output_json,
)
from app.scraper.models import ScraperOutput
from app.scraper.pipeline import _assemble_scraper_output
from app.scraper.validator import validate_loan_record, validate_scraper_output


def _build_minimal_pdf(pages_text: list[str]) -> bytes:
    """Create a valid multi-page PDF with zlib-compressed content streams for unit tests."""
    objects: list[bytes] = []
    num_pages = len(pages_text)
    page_obj_ids = [4 + i * 2 for i in range(num_pages)]

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids).encode("ascii")
    objects.append(b"<< /Type /Pages /Kids [ " + kids + b" ] /Count " + str(num_pages).encode("ascii") + b" >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    for idx, page_txt in enumerate(pages_text):
        p_id = page_obj_ids[idx]
        c_id = p_id + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {c_id} 0 R >>".encode("ascii")
        )
        lines = [ln.strip() for ln in page_txt.splitlines() if ln.strip()]
        stream_cmds = ["BT", "/F1 11 Tf", "50 740 Td"]
        for li, ln in enumerate(lines):
            escaped = ln.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            if li > 0:
                stream_cmds.append("0 -16 Td")
            stream_cmds.append(f"({escaped}) Tj")
        stream_cmds.append("ET")
        compressed = zlib.compress("\n".join(stream_cmds).encode("latin-1", errors="replace"))
        objects.append(
            f"<< /Length {len(compressed)} /Filter /FlateDecode >>\nstream\n".encode("ascii")
            + compressed
            + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        out.extend(body)
        out.extend(b"\nendobj\n")

    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


SAMPLE_ICICI_HOME_HTML = """
<!doctype html>
<html>
<head><title>ICICI Bank Home Loan - Apply for Housing Loan</title></head>
<body>
  <header><a href="/emi-calculator">EMI Calculator</a></header>
  <div class="modal"><p>Close Modal Enter Your Details Card Holder's Name Select Card Type</p></div>
  <main id="main-content">
    <h1>ICICI Bank Home Loan</h1>
    <p>SAVE 2,454</p>
    <a href="https://loans.icici.bank.in/home-loan-online">Apply Now</a>
    <a href="/emi-calculator">Calculate EMI</a>
    <a href="javascript:void(0)">Quick Apply</a>
    <form>
      <label>Select Card Type</label>
      <input type="text" name="card_holder_name" placeholder="Card Holder's Name" />
    </form>
    <h2>Overview</h2>
    <p>Get affordable ICICI Bank Home Loan with quick approval, flexible repayment tenure up to 30 years, and digital sanction.</p>
    <ul>
      <li>Minimum Loan Amount: Rs. 5 Lakh</li>
      <li>Maximum Loan Amount: Rs. 10 Crore</li>
      <li>Age Criteria: Salaried individuals aged 21 years to 65 years at loan maturity.</li>
      <li>Minimum Monthly Income: Rs. 25,000 per month for salaried applicants.</li>
      <li>Zero prepayment / foreclosure charges on floating rate home loans for individual borrowers.</li>
      <li>Tax benefit under Section 80C and Section 24(b) of the Income Tax Act.</li>
    </ul>
    <h2>Documents Required</h2>
    <ul>
      <li>PAN Card and Aadhaar Card</li>
      <li>Last 3 months Salary Slips and 6 months Bank Statements</li>
      <li>Property Title Deed and Approved Building Plan</li>
    </ul>
  </main>
  <footer><a href="/about-us/annual-report.pdf">Annual Report</a></footer>
</body>
</html>
"""


def test_icici_host_allowlist_canonicalization_boilerplate_and_waf_rejection() -> None:
    assert is_allowed_host("https://www.icici.bank.in/personal-banking/loans/home-loan", ICICI_ALLOWED_HOSTS, ICICI_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://www.icicibank.com/personal-banking/loans/personal-loan", ICICI_ALLOWED_HOSTS, ICICI_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://buy.icici.bank.in/ucj/personal", ICICI_ALLOWED_HOSTS, ICICI_ALLOWED_SUFFIXES)
    assert not is_allowed_host("https://www.fakeiciciloans.in/apply", ICICI_ALLOWED_HOSTS, ICICI_ALLOWED_SUFFIXES)

    # Canonicalization maps icicibank.com aliases -> www.icici.bank.in canonical path
    u1 = icici_canonicalize_url("https://www.icicibank.com/business-banking/finance/business-term-loan?utm_source=test")
    u2 = icici_canonicalize_url("https://www.icici.bank.in/business-banking/business-loans/term-loan")
    assert u1 == u2

    # Subpage detection & parent resolution
    assert is_icici_subpage_url("https://www.icici.bank.in/personal-banking/loans/home-loan/interest-rates")
    assert (
        resolve_parent_product_url("https://www.icici.bank.in/personal-banking/loans/home-loan/interest-rates")
        == "https://www.icici.bank.in/personal-banking/loans/home-loan"
    )
    assert (
        resolve_parent_product_url("https://www.icici.bank.in/personal-banking/loans/personal-loan/personal-loan-interest-rates")
        == "https://www.icici.bank.in/personal-banking/loans/personal-loan"
    )

    # SEO city/amount clones & calculators excluded
    assert is_icici_boilerplate_url("https://www.icici.bank.in/personal-banking/loans/personal-loan/delhi")
    assert is_icici_boilerplate_url("https://www.icici.bank.in/personal-banking/loans/personal-loan/5-lakh-personal-loan")
    assert is_icici_boilerplate_url("https://www.icici.bank.in/emi-calculator")

    # Application URL validator
    assert validate_icici_application_url("https://loans.icici.bank.in/home-loan-online")[0] is True
    assert validate_icici_application_url("https://www.icici.bank.in/emi-calculator")[0] is False
    assert validate_icici_application_url("https://www.icici.bank.in/personal-banking/loans")[0] is False

    # WAF / Access Denied rejected
    waf_html = "<html><body><h1>Access Denied</h1><p>You don't have permission to access this resource. Reference #18.abc123.</p></body></html>"
    assert is_icici_waf_or_captcha(waf_html) is True
    assert parse_icici_product_html(waf_html, "https://www.icici.bank.in/personal-banking/loans/home-loan", ["home"], "2026-12-18T00:00:00Z") is None


def test_icici_html_modal_stripping_save_noise_and_subpage_merge() -> None:
    rec = parse_icici_product_html(
        html=SAMPLE_ICICI_HOME_HTML,
        url="https://www.icicibank.com/personal-banking/loans/home-loan",
        categories=["home"],
        verified_at="2026-12-18T00:00:00Z",
    )
    assert rec is not None
    assert rec.bank == "icici_bank"
    assert rec.bank_name == "ICICI Bank"
    assert rec.loan_name == "ICICI Bank Home Loan"
    assert rec.source_urls == ["https://www.icici.bank.in/personal-banking/loans/home-loan"]

    # Modal/form & "SAVE 2,454" UI noise stripped
    assert "Card Holder's Name" not in (rec.description or "")
    assert "SAVE 2,454" not in (rec.description or "")

    assert rec.loan_amount.min_amount_inr == 500_000.0
    assert rec.loan_amount.max_amount_inr == 100_000_000.0
    assert rec.age_limits.min_age_years == 21
    assert rec.age_limits.max_age_years == 65
    assert rec.income_limits.min_monthly_income_inr == 25_000.0
    assert rec.repayment_tenure.max_months == 360
    assert rec.application_links == ["https://loans.icici.bank.in/home-loan-online"]
    assert any(d["reason"] == "non_http_action" for d in rec.application_info.invalid_application_links)
    assert rec.special_benefits is not None and any("Section 80C" in b for b in rec.special_benefits)

    # Merge official /home-loan/interest-rates and /home-loan/penal-and-service-charges subpages
    sub_rates_html = """
    <html><body><main id="main-content">
      <p>Repo rate effective 05 December 2026 – 6.00%</p>
      <table>
        <tr><th>Loan Slab</th><th>Salaried</th><th>Self - Employed</th></tr>
        <tr><td>Up to ₹35 lakh</td><td>9.25% - 10.15%</td><td>9.40% - 10.30%</td></tr>
        <tr><td>Above ₹75 lakh</td><td>9.60% - 10.40%</td><td>9.75% - 10.55%</td></tr>
      </table>
    </main></body></html>
    """
    sub_charges_html = """
    <html><body><main id="main-content">
      <p>Processing Fee: 0.50% to 1.00% of loan amount + applicable GST.</p>
      <p>Existing penal interest: 24% p.a. on overdue EMI.</p>
      <p>Applicable penal charges: 5% p.a. on overdue instalment + GST (RBI circular).</p>
    </main></body></html>
    """
    merge_icici_subpage_into_product(rec, sub_rates_html, "https://www.icici.bank.in/personal-banking/loans/home-loan/interest-rates")
    merge_icici_subpage_into_product(rec, sub_charges_html, "https://www.icici.bank.in/personal-banking/loans/home-loan/penal-and-service-charges")

    assert rec.interest_rate.min_rate_pct == 9.25
    assert rec.interest_rate.max_rate_pct == 10.55
    assert rec.interest_rate.benchmark == "Repo Rate (6.00%)"
    assert rec.interest_rate.effective_date == "05 December 2026"
    # Rate slab amount "₹35 lakh" must NOT overwrite Home Loan ₹10 Crore max_amount_inr
    assert rec.loan_amount.max_amount_inr == 100_000_000.0
    # RBI Circular penal charges must win and exclude legacy "Existing penal interest: 24%"
    assert rec.charges.penal_charges and "5%" in rec.charges.penal_charges
    assert "Existing penal interest" not in rec.charges.penal_charges
    assert rec.charges.gst_applicable is True

    validate_loan_record(rec, allowed_hosts=ICICI_ALLOWED_HOSTS, allowed_suffixes=ICICI_ALLOWED_SUFFIXES)
    assert rec.strict_db_sync_eligible is True


def test_icici_regression_mean_rate_exclusion_mclr_spread_and_outdated_conflict() -> None:
    """Ensure Minimum|Maximum|Mean tables exclude Mean, extract MCLR+Spread, and resolve newer date schedules."""
    personal_rate_html = """
    <html><body><main id="main-content">
      <p>Effective from 01 December 2026</p>
      <table>
        <tr><th>Benchmark</th><th>Spread (B)</th><th>Effective Rate (A+B)</th></tr>
        <tr><td>ICICI Bank MCLR – 1 Year | 8.55%</td><td>1.70% to 7.95%</td><td>10.25% - 16.50%</td></tr>
      </table>
      <table>
        <tr><th>Quarter</th><th>Minimum</th><th>Maximum</th><th>Mean Rate</th></tr>
        <tr><td>Q2 FY26</td><td>10.25%</td><td>16.50%</td><td>11.98%</td></tr>
      </table>
    </main></body></html>
    """
    entry, _, mclr_pct = parse_icici_rate_page_html(
        personal_rate_html,
        "https://www.icici.bank.in/personal-banking/loans/personal-loan/personal-loan-interest-rates",
        "personal_loan_rates",
    )
    assert entry is not None
    assert mclr_pct == 8.55
    assert entry.min_rate_pct == 10.25
    assert entry.max_rate_pct == 16.50
    assert entry.spread_pct == "1.70% to 7.95%"
    assert entry.benchmark == "1-Year MCLR (8.55%)"

    # Outdated product page (01.06.2025) loses to newer official rate schedule (01.12.2026) with conflict recorded
    old_pl_html = """
    <html><body><main id="main-content">
      <h1>ICICI Bank Personal Loan</h1>
      <p>Rate of Interest w.e.f. 01.06.2025: 10.85% to 16.25% p.a. Loan amount up to Rs. 50 Lakh.</p>
    </main></body></html>
    """
    pl_rec = parse_icici_product_html(
        old_pl_html,
        "https://www.icici.bank.in/personal-banking/loans/personal-loan",
        ["personal"],
        "2026-12-18T00:00:00Z",
    )
    assert pl_rec is not None
    reg = IciciRateAndChargeRegistry(mclr_1yr_pct=8.55, scheme_rates={"personal_loan_rates": entry})
    conflicts: list = []
    enrich_icici_product(pl_rec, reg, conflicts)
    assert pl_rec.interest_rate.min_rate_pct == 10.25
    assert pl_rec.interest_rate.max_rate_pct == 16.50
    assert pl_rec.interest_rate.effective_date == "01 December 2026"
    assert len(conflicts) == 1

    # Gold loan Minimum | Maximum | Mean table ignores Mean 10.96% and picks 8.75% / 9.00% - 16.00%
    gold_rate_html = """
    <html><body><main id="main-content">
      <table>
        <tr><th>Category</th><th>Minimum Rate</th><th>Maximum Rate</th><th>Mean ROI</th></tr>
        <tr><td>Gold Loan Quarterly Q2</td><td>9.00%</td><td>16.00%</td><td>10.96%</td></tr>
      </table>
    </main></body></html>
    """
    gold_entry, _, _ = parse_icici_rate_page_html(
        gold_rate_html,
        "https://www.icici.bank.in/personal-banking/loans/gold-loan/interest-rate-and-charges",
        "gold_loan_rates",
    )
    assert gold_entry is not None
    assert gold_entry.min_rate_pct == 9.00
    assert gold_entry.max_rate_pct == 16.00
    assert gold_entry.slabs[0]["mean_rate_pct"] == 10.96


def test_icici_regression_loan_amount_traps_credit_card_mitc_and_branch_status() -> None:
    """Verify NTB/collateral-free limits, MUDRA caps, MITC garbled-line filtering, and branch origination."""
    gold_html = """
    <html><body><main id="main-content">
      <h1>ICICI Bank Gold Loan</h1>
      <p>Get instant loan against gold jewellery up to Rs. 3 Crore for Metro customers.</p>
      <ul>
        <li>New to Bank (NTB) Non-Metro minimum loan amount: Rs. 2 Lakh; Metro minimum: Rs. 3 Lakh.</li>
        <li>Minimum loan amount: Rs. 50,000. Maximum loan amount: Rs. 3 Crore.</li>
        <li>Collateral-free limit not applicable; pledge of gold ornaments mandatory.</li>
        <li>Minimum Salary Rs. 15,000 per month is not needed; no income proof required.</li>
        <li>Processing Fee up to Rs. 25,000 + applicable GST.</li>
      </ul>
    </main></body></html>
    """
    gold_rec = parse_icici_product_html(
        gold_html,
        "https://www.icici.bank.in/personal-banking/loans/gold-loan",
        ["gold"],
        "2026-12-18T00:00:00Z",
    )
    assert gold_rec is not None
    assert gold_rec.loan_amount.min_amount_inr == 50_000.0
    assert gold_rec.loan_amount.max_amount_inr == 30_000_000.0
    assert len(gold_rec.loan_amount.special_purpose_limits) >= 1

    # Credit Card MITC PDF skips custom-font garbled lines and parses valid revolving rates
    mitc_pdf = _build_minimal_pdf(
        [
            "ICICI Bank Credit Cards MITC Last Updated On: Dec 15th, 2026",
            "Finance Charges (Interest Rate): 3.75% per month (45.00% per annum) on standard cards.",
            "1838 Reserve Credit Card: 1.67% per month (20.00% per annum).",
            "\u00e4\u00f6\u00fc\u00df\u00b5\u00c6\u00d8\u00e5\u00f8\u00fe garbled font stream",
        ]
    )
    kfs = parse_icici_credit_card_mitc_pdf(
        mitc_pdf,
        "https://www.icici.bank.in/content/dam/icicibank/india/managed-assets/revamp-page-images/docs/pdf/mitc_cc.pdf",
    )
    assert kfs["min_rate_pct"] == 20.0
    assert kfs["max_rate_pct"] == 45.0
    assert kfs["effective_date"] == "Dec 15th, 2026"

    cc_html = """
    <html><body><main id="main-content">
      <h1>ICICI Bank Coral Credit Card</h1>
      <p>Reward credit card with complimentary railway and airport lounge access and fuel surcharge waiver.</p>
      <a href="https://buy.icici.bank.in/ucj/cc">Apply Now</a>
    </main></body></html>
    """
    cc_rec = parse_icici_product_html(
        cc_html,
        "https://www.icici.bank.in/personal-banking/cards/credit-card/coral-credit-card",
        ["credit_line"],
        "2026-12-18T00:00:00Z",
    )
    assert cc_rec is not None
    reg = IciciRateAndChargeRegistry(credit_card_kfs=kfs)
    enrich_icici_product(cc_rec, reg, [])
    assert cc_rec.interest_rate.min_rate_pct == 45.0
    assert cc_rec.charges.gst_applicable is True

    # Tractor Loan with nearest-branch procedure and no online URL -> branch_application_required
    tractor_html = """
    <html><body><main id="main-content">
      <h1>ICICI Bank Tractor Loan</h1>
      <p>Finance for new tractor purchase with interest rate 11.50% to 14.50% p.a. and repayment tenure up to 60 months.</p>
      <p>How to apply: Visit your nearest ICICI Bank branch or authorised dealership with KYC documents.</p>
    </main></body></html>
    """
    tractor_rec = parse_icici_product_html(
        tractor_html,
        "https://www.icici.bank.in/personal-banking/loans/tractor-loan",
        ["agriculture", "vehicle"],
        "2026-12-18T00:00:00Z",
    )
    assert tractor_rec is not None
    assert tractor_rec.application_info.application_status == "branch_application_required"


def test_icici_pipeline_sitemap_subpages_pdf_disability_dedup_and_validation(tmp_path: Path) -> None:
    sitemap_index = """<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://www.icici.bank.in/loans-sitemap.xml</loc></sitemap>
    </sitemapindex>
    """
    loans_sitemap = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://www.icici.bank.in/personal-banking/loans/home-loan</loc></url>
      <url><loc>https://www.icici.bank.in/personal-banking/loans/home-loan/interest-rates</loc></url>
      <url><loc>https://www.icici.bank.in/personal-banking/loans/personal-loan/delhi</loc></url>
      <url><loc>https://www.icici.bank.in/personal-banking/loans/government-sponsored-loans</loc></url>
    </urlset>
    """
    gss_html = """
    <html><body><main id="main-content">
      <h1>Government Sponsored Schemes Loans</h1>
      <p>ICICI Bank offers credit under Central and State Government Sponsored Schemes for micro enterprises and small entrepreneurs.</p>
      <a href="/content/dam/icicibank/india/managed-assets/docs/pdf/gss-scheme-list3.pdf">Download Scheme List</a>
    </main></body></html>
    """
    gss_pdf = _build_minimal_pdf(
        [
            "ICICI Bank Government Sponsored Schemes Master List",
            "Samaj Kalyan Scheme for Physically Disabled Persons - Madhya Pradesh",
            "Mukhya Mantri Vishesh Yogyajan Swarojgar Yojana (Physically Disabled / Divyang)",
            "Udyogini Scheme and Indira Mahila Shakti Udyam Protsahan Yojana for Women",
        ]
    )
    home_rates_html = """
    <html><body><main id="main-content">
      <p>Repo rate effective 05 December 2026 – 6.00%</p>
      <table>
        <tr><th>Loan Slab</th><th>Salaried</th></tr>
        <tr><td>Up to Rs. 35 lakh</td><td>9.25% - 10.15%</td></tr>
      </table>
    </main></body></html>
    """

    def _mock_get(url, timeout=15, allow_redirects=True, headers=None, **kwargs):
        resp = MagicMock()
        resp.url = url
        if url == "https://www.icici.bank.in/sitemap-index.xml":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "application/xml"}, sitemap_index, sitemap_index.encode()
        elif url == "https://www.icici.bank.in/loans-sitemap.xml":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "application/xml"}, loans_sitemap, loans_sitemap.encode()
        elif url == "https://www.icici.bank.in/personal-banking/loans/home-loan":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, SAMPLE_ICICI_HOME_HTML, SAMPLE_ICICI_HOME_HTML.encode()
        elif url == "https://www.icici.bank.in/personal-banking/loans/home-loan/interest-rates":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, home_rates_html, home_rates_html.encode()
        elif url == "https://www.icici.bank.in/personal-banking/loans/government-sponsored-loans":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, gss_html, gss_html.encode()
        elif url == "https://www.icici.bank.in/content/dam/icicibank/india/managed-assets/docs/pdf/gss-scheme-list3.pdf":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "application/pdf"}, "", gss_pdf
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
        base_url=ICICI_BASE_URL,
        allowed_hosts=ICICI_ALLOWED_HOSTS,
        allowed_suffixes=ICICI_ALLOWED_SUFFIXES,
    )
    scraper = IciciScraper(
        client=client,
        categories_filter=["home", "business", "women", "disability"],
        discover_from_sitemap=True,
        discover_from_navigation=False,
        fetch_product_pdfs=True,
        rate_registry=IciciRateAndChargeRegistry(repo_rate_pct=6.00),
    )
    out = scraper.run()

    names = {p.loan_name for p in out.products}
    assert "ICICI Bank Home Loan" in names
    assert "Government Sponsored Schemes Loans" in names
    # SEO city clone /personal-loan/delhi must NOT become a product
    assert not any("delhi" in u.lower() for p in out.products for u in p.source_urls)

    home_rec = next(p for p in out.products if p.loan_name == "ICICI Bank Home Loan")
    assert home_rec.interest_rate.min_rate_pct == 9.25
    assert home_rec.strict_db_sync_eligible is True

    gss_rec = next(p for p in out.products if p.loan_name == "Government Sponsored Schemes Loans")
    assert "disability" in gss_rec.category_tags
    assert "women" in gss_rec.category_tags
    assert out.category_report["disability"].search_status == "searched_with_products"
    assert out.validation_report.dataset_validation_errors == []

    # Verify JSON round-trip & generic validator auto-policy resolution
    out_file = tmp_path / "icici_loans.json"
    save_output_json(out, out_file)
    reloaded = ScraperOutput.model_validate_json(out_file.read_text(encoding="utf-8"))
    assert reloaded.bank == "ICICI Bank"
    assert validate_scraper_output(reloaded) == []

    # Also confirm deduplication across icicibank.com and icici.bank.in URLs
    p1 = parse_icici_product_html(SAMPLE_ICICI_HOME_HTML, "https://www.icicibank.com/personal-banking/loans/home-loan", ["home"], "2026-12-18T00:00:00Z")
    p2 = parse_icici_product_html(SAMPLE_ICICI_HOME_HTML, "https://www.icici.bank.in/personal-banking/loans/home-loan", ["home", "women"], "2026-12-18T00:00:00Z")
    assert p1 is not None and p2 is not None
    deduped, merged = merge_duplicate_products_with_stats(
        [p1, p2],
        canonicalize_fn=icici_canonicalize_url,
        shared_rate_urls=ICICI_SHARED_RATE_CHARGE_URLS,
        strip_prefix_pattern=r"^(icici\s+bank\s+|icici\s+)",
    )
    assert merged == 1 and len(deduped) == 1
    assert set(deduped[0].category_tags) == {"home", "women"}
    assert set(out.category_report.keys()) == set(CREDVANIAI_CATEGORIES)
    assert len(ICICI_NOT_LISTED_CATEGORIES) == 0


def test_icici_regression_eclgs_exclusion_repo_spread_and_tenure_isolation() -> None:
    """Prevent ECLGS 9.25% footnote, 5% penal table rows, Repo+spread, and 21-yr age from polluting rates/tenure."""
    pl_rates_html = """
    <html><body><main id="main-content">
      <table>
        <tr><th>ICICI Bank MCLR – 1 Year (A)</th><th>Spread (B)</th><th>Effective Rate of Interest (A+B)</th></tr>
        <tr><td>8.55%</td><td>1.70% to 7.95%</td><td>10.25% to 16.50%</td></tr>
      </table>
      <p>Note: The above excludes subsidies, government schemes and loans disbursed under the Emergency Credit Line Guarantee Scheme (ECLGS) at the mandated interest rate of 9.25%.</p>
    </main></body></html>
    """
    pl_entry, _, mclr_pct = parse_icici_rate_page_html(
        pl_rates_html,
        "https://www.icici.bank.in/personal-banking/loans/personal-loan/personal-loan-interest-rates",
        "personal_loan_rates",
    )
    assert pl_entry is not None
    assert mclr_pct == 8.55
    assert pl_entry.min_rate_pct == 10.25
    assert pl_entry.max_rate_pct == 16.50

    tw_rates_html = """
    <html><body><main id="main-content">
      <p>ICICI Bank's Bike Loan interest rates in India generally range from 10.25%* to 26.10%* per annum.</p>
      <table>
        <tr><th>Item</th><th>Existing</th><th>Applicable</th></tr>
        <tr><td>ii. | Penal charges for late payment</td><td>24% per annum | 5% per annum</td></tr>
      </table>
    </main></body></html>
    """
    tw_entry, _, _ = parse_icici_rate_page_html(
        tw_rates_html,
        "https://www.icici.bank.in/personal-banking/loans/two-wheeler-loan/interest-rate",
        "two_wheeler_rates",
    )
    assert tw_entry is not None
    assert tw_entry.min_rate_pct == 10.25
    assert tw_entry.max_rate_pct == 26.10

    nri_edu_html = """
    <html><body><main id="main-content">
      <h1>NRI Education Loan</h1>
      <p>Rate of Interest Secured loan: Starts at 3.25%* + Repo Rate Unsecured loan: Starts at 5%* + Repo Rate.</p>
      <p>Avail a loan ranging from Rs. 50,000 to Rs. 50 lakh for overseas higher studies. Applicant age Minimum: 18 Years Maximum: 35 years.</p>
    </main></body></html>
    """
    edu_rec = parse_icici_product_html(
        nri_edu_html,
        "https://www.icici.bank.in/nri-banking/loans/educational-loan",
        ["education"],
        "2026-12-18T00:00:00Z",
    )
    assert edu_rec is not None
    assert edu_rec.interest_rate.min_rate_pct is None
    assert edu_rec.interest_rate.spread_pct == "+3.25% to +5.00% over Benchmark"
    assert edu_rec.loan_amount.min_amount_inr == 50_000.0
    assert edu_rec.loan_amount.max_amount_inr == 5_000_000.0
    assert edu_rec.repayment_tenure.max_months is None

    cc_html = """
    <html><body><main id="main-content">
      <h1>ICICI Bank Emeralde Credit Card</h1>
      <p>Premium lifestyle credit card. Minimum age criteria: 21 years for primary cardholders.</p>
    </main></body></html>
    """
    cc_rec = parse_icici_product_html(
        cc_html,
        "https://www.icici.bank.in/personal-banking/cards/credit-card/emeralde-credit-card",
        ["credit_line"],
        "2026-12-18T00:00:00Z",
    )
    assert cc_rec is not None
    assert cc_rec.repayment_tenure.max_months is None
    assert cc_rec.field_status.get("repayment_tenure") == "not_applicable"


def test_icici_regression_lap_priority_service_charge_isolation_income_trap_and_onwards() -> None:
    """Guard against LAP->Home rate bleed, service-charge 5% penal overwrite, 8.50% sticky banner, income traps, and onwards-cap fabrication."""
    from app.scraper.icici_pipeline import classify_icici_url_categories

    # 1. LAP under /home-loan/loan-against-property must classify as lap (not home) and match lap_rates (11.10-13.00%)
    lap_cats = classify_icici_url_categories("https://www.icici.bank.in/personal-banking/loans/home-loan/loan-against-property")
    assert lap_cats == ["lap"]
    pl_bt_cats = classify_icici_url_categories("https://www.icici.bank.in/personal-banking/loans/personal-loan/personal-loan-balance-transfer")
    assert pl_bt_cats == ["personal"]

    lap_rec = parse_icici_product_html(
        "<html><body><main id='main-content'><h1>Mortgage Loan - Apply Loan Against Property Up to 5 Cr*</h1><p>Loan against residential or commercial property.</p></main></body></html>",
        "https://www.icici.bank.in/personal-banking/loans/home-loan/loan-against-property",
        lap_cats,
        "2026-12-18T00:00:00Z",
    )
    assert lap_rec is not None
    reg = IciciRateAndChargeRegistry(
        scheme_rates={
            "home_loan_rates": IciciRateEntry(product_key="home_loan_rates", min_rate_pct=8.50, max_rate_pct=13.00),
            "lap_rates": IciciRateEntry(product_key="lap_rates", min_rate_pct=11.10, max_rate_pct=13.00, source_url="https://www.icici.bank.in/personal-banking/loans/home-loan/loan-against-property/interest-rates"),
        }
    )
    enrich_icici_product(lap_rec, reg, [])
    assert lap_rec.interest_rate.min_rate_pct == 11.10
    assert lap_rec.interest_rate.max_rate_pct == 13.00

    # 2. Service-charge subpage containing "5% per annum will be charged on the overdue EMI" must NEVER overwrite Personal Loan ROI
    pl_rec = parse_icici_product_html(
        "<html><body><main id='main-content'><h1>Personal Loan</h1><p>ICICI Bank Personal Loan offers quick digital sanction and flexible repayment tenure. Interest rate: Between 10.25% and 16.50% per annum.</p><p>Fixed interest rates starting@8.50%</p></main></body></html>",
        "https://www.icici.bank.in/personal-banking/loans/personal-loan",
        ["personal"],
        "2026-12-18T00:00:00Z",
    )
    assert pl_rec is not None
    # Sticky promo "Fixed interest rates starting@8.50%" ignored on non-home pages
    assert pl_rec.interest_rate.min_rate_pct == 10.25
    assert pl_rec.interest_rate.max_rate_pct == 16.50

    sc_html = """
    <html><body><main id="main-content">
      <p>Effective 31 December 2025: 5% per annum will be charged on the overdue EMI until repayment.</p>
      <p>Processing Fee: Up to 2.00% of loan amount plus GST.</p>
    </main></body></html>
    """
    sc_conflicts: list = []
    merge_icici_subpage_into_product(
        pl_rec,
        sc_html,
        "https://www.icici.bank.in/personal-banking/loans/personal-loan/service-charges",
        all_conflicts=sc_conflicts,
    )
    assert pl_rec.interest_rate.min_rate_pct == 10.25
    assert pl_rec.interest_rate.max_rate_pct == 16.50
    assert sc_conflicts == []

    # 3. "Must earn minimum ₹1.75 lakh per annum" must NOT become loan_amount, calculator "6 Months" stripped
    used_car_html = """
    <html><body><main id="main-content">
      <h1>Pre-owned Car Loan</h1>
      <p>Choose a repayment tenure starting from 12 months up to 84 months.</p>
      <p>Eligibility: Must earn minimum ₹1.75 lakh per annum.</p>
      <div class="emi-calculator">Duration | 6 Months 6M | Monthly EMI | Total Payable : ₹0</div>
    </main></body></html>
    """
    uc_rec = parse_icici_product_html(
        used_car_html,
        "https://www.icici.bank.in/personal-banking/loans/car-loan/pre-owned-car-loans",
        ["vehicle"],
        "2026-12-18T00:00:00Z",
    )
    assert uc_rec is not None
    assert uc_rec.loan_amount.min_amount_inr is None
    assert uc_rec.income_limits.min_annual_income_inr == 175_000.0
    assert uc_rec.repayment_tenure.min_months == 12
    assert uc_rec.repayment_tenure.max_months == 84

    # 4. Table row "New Car Loans | 8.95% onwards" must preserve max_rate_pct=None (no fabricated ceiling)
    car_entry, _, _ = parse_icici_rate_page_html(
        "<html><body><main id='main-content'><table><tr><th>Type</th><th>Interest Rate</th></tr><tr><td>New Car Loans</td><td>8.95% onwards</td></tr></table></main></body></html>",
        "https://www.icici.bank.in/personal-banking/loans/car-loan/interest-rate",
        "car_loan_rates",
    )
    assert car_entry is not None
    assert car_entry.min_rate_pct == 8.95
    assert car_entry.max_rate_pct is None

    # 5. Table rows with "15% margin" or non-% "Loan Amount | Rs. 3 Lakh | Rs. 30 Lakh" must NOT enter rate_slabs
    edu_margin_html = """
    <html><body><main id="main-content">
      <table>
        <tr><th>Parameter</th><th>Minimum</th><th>Maximum</th><th>Mean</th></tr>
        <tr><td>Loan Amount</td><td>3</td><td>300</td><td>45</td></tr>
        <tr><td>Interest Rate</td><td>9.50%</td><td>14.25%</td><td>11.26%</td></tr>
      </table>
      <table>
        <tr><th>Feature</th><th>Details</th></tr>
        <tr><td>Margin</td><td>15% margin for institutes in other categories</td></tr>
      </table>
    </main></body></html>
    """
    edu_entry, _, _ = parse_icici_rate_page_html(
        edu_margin_html,
        "https://www.icici.bank.in/personal-banking/loans/education-loan/interest-rates",
        "education_loan_rates",
    )
    assert edu_entry is not None
    assert edu_entry.min_rate_pct == 9.50
    assert edu_entry.max_rate_pct == 14.25
    assert all("margin" not in str(s).lower() and s["tier"] != "Loan Amount" for s in edu_entry.slabs)


