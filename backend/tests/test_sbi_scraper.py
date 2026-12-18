"""Unit and integration tests for the State Bank of India (SBI) BeautifulSoup & PDF scraper."""

from __future__ import annotations

import json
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
from app.scraper.models import ScraperOutput
from app.scraper.pipeline import _assemble_scraper_output
from app.scraper.sbi_config import (
    SBI_ALLOWED_HOSTS,
    SBI_ALLOWED_SUFFIXES,
    SBI_BASE_URL,
    SBI_NOT_LISTED_CATEGORIES,
    SBI_PORTAL_BASE_URL,
)
from app.scraper.sbi_parser import (
    SbiRateAndChargeRegistry,
    SbiRateEntry,
    enrich_sbi_product,
    extract_sbi_rate_card_images,
    is_sbi_waf_or_captcha,
    ocr_sbi_rate_card_image,
    parse_sbi_agri_rates_pdf,
    parse_sbi_credit_card_kfs_pdf,
    parse_sbi_eblr_html,
    parse_sbi_home_card_text,
    parse_sbi_mclr_html,
    parse_sbi_penal_charges_html,
    parse_sbi_processing_fees_html,
    parse_sbi_product_html,
    parse_sbi_scheme_rates_html,
    validate_sbi_application_url,
    sbi_canonicalize_url,
)
from app.scraper.sbi_pipeline import (
    SBI_SHARED_RATE_CHARGE_URLS,
    SbiScraper,
    save_output_json,
)
from app.scraper.validator import validate_loan_record, validate_scraper_output

SAMPLE_SBI_GOLD_HTML = """
<!doctype html>
<html>
<head><title>SBI Personal Gold Loan - Personal Banking</title></head>
<body>
  <header><a href="/web/personal-banking/loans/calculators">EMI Calculator</a></header>
  <div class="middle_inner">
    <div class="loan-list"><a href="/web/personal-banking/loans/auto-loans">Auto Loans</a></div>
    <div class="inner_pg_bg">
      <h1>SBI Personal Gold Loan</h1>
      <a class="apply_more_btn" href="https://onlineapply.sbi.bank.in/personal-banking/gold-loan">Apply Now</a>
      <a href="/web/personal-banking/loans/calculators">EMI Calculator</a>
      <a href="javascript:void(0)">Apply Instant</a>
      <ul class="nav nav-tabs">
        <li><a data-toggle="tab" href="#menu_0">Features</a></li>
        <li><a data-toggle="tab" href="#menu_1">Eligibility</a></li>
        <li><a data-toggle="tab" href="#menu_2">Repayment</a></li>
        <li><a data-toggle="tab" href="#menu_3">Documents Required</a></li>
        <li><a data-toggle="tab" href="#menu_4">Rate of Interest</a></li>
      </ul>
      <div class="tab-content featureDesp featureList">
        <div id="menu_0" class="tab-pane active">
          <p>SBI Gold Loan can be availed by pledge of gold ornaments with minimum paperwork and low interest rates.</p>
          <ul>
            <li>Minimum Loan Amount: Rs. 50,000/-</li>
            <li>Maximum Loan Amount: Rs. 50 Lakhs</li>
            <li>Margin: 25% for Gold Loan (EMI based)</li>
            <li>Security: Pledge of gold ornaments duly verified for quality &amp; quantity.</li>
            <li>Processing Fee: 0.25% of loan amount + applicable GST (Min Rs. 250/- + GST)</li>
          </ul>
        </div>
        <div id="menu_1" class="tab-pane">
          <ul>
            <li>Individuals aged minimum 18 years and maximum 75 years at loan maturity.</li>
            <li>Minimum monthly income: Rs. 15,000 per month (optional steady income source).</li>
            <li>Resident Indian individuals, pensioners, and professionals.</li>
          </ul>
        </div>
        <div id="menu_2" class="tab-pane">
          <ul>
            <li>Maximum repayment tenure: 36 months (Bullet repayment up to 12 months).</li>
            <li>Nil prepayment / foreclosure charges.</li>
          </ul>
        </div>
        <div id="menu_3" class="tab-pane">
          <ul>
            <li>Application form duly filled along with two passport size photographs</li>
            <li>Identity Proof: PAN Card, Aadhaar Card, Passport</li>
            <li>Address Proof: Driving License, Voter ID, Utility Bill</li>
          </ul>
        </div>
        <div id="menu_4" class="tab-pane">
          <p>Effective Interest Rate: 9.20% to 9.85% p.a. linked to MCLR (Floating Rate).</p>
        </div>
      </div>
    </div>
  </div>
  <footer><a href="/documents/136/0/12052026_Equal+Opportunity+Policy+2024-Abbridged+Version.pdf">Policy</a></footer>
</body>
</html>
"""


def _build_minimal_pdf(pages_text: list[str]) -> bytes:
    """Create a valid multi-page PDF with zlib-compressed content streams for tests."""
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


def test_sbi_host_allowlist_canonicalization_waf_and_marketing_rejection() -> None:
    assert is_allowed_host("https://sbi.co.in/web/personal-banking/loans", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://sbi.bank.in/web/business/sme/sme-loans", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://onlineapply.sbi.bank.in/personal-banking/gold-loan", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)
    assert is_allowed_host("https://www.sbicard.com/en/personal/credit-cards.page", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)
    assert not is_allowed_host("https://www.otherbank.in/loans", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)
    assert not is_allowed_host("https://fake-sbi-portal.com/apply", SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)

    # Canonicalize sbi.co.in / sbi.bank.in / bank.sbi onto one canonical host
    u1 = sbi_canonicalize_url("https://sbi.bank.in/web/business/s/sme/sme-loans/finance-to-start-ups-msme-udaan?utm_source=x")
    u2 = sbi_canonicalize_url("https://www.sbi.co.in/web/business/sme/sme-loans/finance-to-start-ups-msme-udaan")
    assert u1 == u2

    # Utility & placeholder rejection
    assert validate_sbi_application_url("https://onlineapply.sbi.bank.in/personal-banking/gold-loan")[0] is True
    assert validate_sbi_application_url("https://sbi.bank.in/web/personal-banking/loans/calculators")[0] is False
    assert validate_sbi_application_url("https://sbi.bank.in/apply?urn=ABC123456789")[0] is False

    # WAF Request Rejected block must be detected & rejected
    waf_html = "<html><body>The requested URL was rejected. Please consult with your administrator.<br>Your support ID is: 14223781706459757079</body></html>"
    assert is_sbi_waf_or_captcha(waf_html) is True
    assert parse_sbi_product_html(waf_html, "https://homeloans.sbi.bank.in/", ["home"], "2026-12-16T00:00:00Z") is None

    # Generic calculator / non-loan marketing page rejected
    calc_html = "<html><head><title>EMI Calculator</title></head><body><main><h1>EMI Calculator</h1><p>Calculate your monthly installment quickly online.</p></main></body></html>"
    assert parse_sbi_product_html(calc_html, "https://sbi.co.in/web/personal-banking/loans/calculators", ["personal"], "2026-12-16T00:00:00Z") is None


def test_sbi_html_tab_extraction_ages_charges_collateral_and_links() -> None:
    rec = parse_sbi_product_html(
        html=SAMPLE_SBI_GOLD_HTML,
        url="https://sbi.bank.in/web/personal-banking/loans/gold-loan/personal-gold-loans",
        categories=["gold"],
        verified_at="2026-12-16T12:00:00Z",
    )
    assert rec is not None
    assert rec.bank == "sbi"
    assert rec.bank_name == "State Bank of India"
    assert rec.loan_name == "SBI Personal Gold Loan"
    assert rec.primary_category == "gold"

    # Global footer policy PDF and sidebar auto-loans link were scoped out
    assert not any("Equal+Opportunity+Policy" in p for p in rec.source_pdfs)
    assert rec.application_links == ["https://onlineapply.sbi.bank.in/personal-banking/gold-loan"]
    assert any(d["reason"] == "non_http_action" for d in rec.application_info.invalid_application_links)

    assert rec.age_limits.data_status == "verified"
    assert rec.age_limits.min_age_years == 18
    assert rec.age_limits.max_age_years == 75
    assert rec.age_limits.age_at_loan_maturity == 75

    assert rec.income_limits.min_monthly_income_inr == 15_000.0
    assert rec.loan_amount.min_amount_inr == 50_000.0
    assert rec.loan_amount.max_amount_inr == 5_000_000.0
    assert rec.repayment_tenure.max_months == 36
    assert rec.interest_rate.min_rate_pct == 9.20
    assert rec.interest_rate.max_rate_pct == 9.85
    assert rec.interest_rate.benchmark == "MCLR"
    assert rec.collateral_requirements.is_collateral_required is True
    assert rec.charges.gst_applicable is True
    assert rec.required_documents is not None and len(rec.required_documents) >= 3

    validate_loan_record(rec, allowed_hosts=SBI_ALLOWED_HOSTS, allowed_suffixes=SBI_ALLOWED_SUFFIXES)
    assert rec.strict_db_sync_eligible is True
    assert rec.application_info.application_status == "online_application_available"


def test_sbi_centralized_rates_fees_penal_and_multipage_pdfs() -> None:
    eblr_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Effective w.e.f. 15.12.2026</p>
      <table>
        <tr><th>Parameter</th><th>Existing Rate</th><th>Revised Rate</th></tr>
        <tr><td>EBLR</td><td>8.15+CRP+BSP</td><td>8.65+CRP+BSP</td></tr>
        <tr><td>RLLR</td><td>7.75+CRP</td><td>8.25+CRP</td></tr>
      </table>
    </div></div></body></html>
    """
    mclr_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <table>
        <tr><th>Tenor</th><th>Revised MCLR (In %)</th></tr>
        <tr><td>Over night</td><td>8.00</td></tr>
        <tr><td>Three Month</td><td>8.50</td></tr>
        <tr><td>One Year</td><td>8.95</td></tr>
        <tr><td>Two Years</td><td>9.00</td></tr>
      </table>
    </div></div></body></html>
    """
    personal_rate_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <table>
        <tr><th>Scheme</th><th>Spread over 2-year MCLR</th><th>Effective Interest Rate</th></tr>
        <tr><td>Xpress Credit (Salaried)</td><td>1.25% - 6.25%</td><td>10.25% - 15.25%</td></tr>
      </table>
    </div></div></body></html>
    """
    fees_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <table>
        <tr><th>Scheme Name</th><th>Processing Fees</th></tr>
        <tr><td>Xpress Credit</td><td>1.50% of the loan amount with a minimum of Rs 1000 +GST and Maximum of Rs 15000 +GST</td></tr>
        <tr><td>SBI Pension Loan</td><td>1% of the loan amount + GST</td></tr>
      </table>
    </div></div></body></html>
    """
    penal_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Penal Interest will not be charged for loans up to Rs 25000. Above Rs.25000/- penal interest charged @2% p.a. on overdue amount plus GST.</p>
    </div></div></body></html>
    """

    eblr = parse_sbi_eblr_html(eblr_html, source_url="https://sbi.co.in/web/interest-rates/external-benchmark-based-lending-rate")
    assert eblr["eblr_pct"] == 8.65
    assert eblr["rllr_pct"] == 8.25

    mclr = parse_sbi_mclr_html(mclr_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/mclr")
    assert mclr["tenors"]["one_year"] == 8.95
    assert mclr["tenors"]["two_years"] == 9.00

    p_rates = parse_sbi_scheme_rates_html(personal_rate_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/personal-loans-schemes")
    assert "xpress credit" in p_rates["entries"]
    assert p_rates["entries"]["xpress credit"].min_rate_pct == 10.25
    assert p_rates["entries"]["xpress credit"].max_rate_pct == 15.25

    agri_pdf = _build_minimal_pdf(
        [
            "State Bank of India - Agriculture Segment Interest Structure w.e.f. 15.01.2026\nKisan Credit Card (KCC) Crop Loan: 7.00% p.a. up to Rs. 3.00 Lakh (EBLR linked)",
            "Tractor Loan: 10.50% to 11.40% p.a. linked to MCLR\nPage 2 Notes",
        ]
    )
    agri_parsed = parse_sbi_agri_rates_pdf(agri_pdf, source_url="https://sbi.co.in/documents/agri.pdf")
    assert agri_parsed["page_count"] == 2
    assert agri_parsed["entries"]["kisan credit card"].min_rate_pct == 7.00
    assert agri_parsed["entries"]["tractor loan"].min_rate_pct == 10.50

    kfs_pdf = _build_minimal_pdf(
        [
            "SBI Card Key Fact Statement (KFS) Effective from 01.01.2026",
            "Finance Charges: Up to 3.75% per month (45.00% per annum) on revolving credit balances.",
            "Interest-free credit period: Up to 50 days subject to full payment.",
            "Joining Fee Rs. 499 + GST. Annual Fee Rs. 499 + GST.",
        ]
    )
    kfs = parse_sbi_credit_card_kfs_pdf(kfs_pdf, source_url="https://www.sbicard.com/sbi-card-en/assets/docs/pdf/kfs/key-fact-statement.pdf")
    assert kfs["min_rate_pct"] == 45.0
    assert kfs["gst_applicable"] is True

    reg = SbiRateAndChargeRegistry(
        eblr_pct=eblr["eblr_pct"],
        rllr_pct=eblr["rllr_pct"],
        mclr_tenors=mclr["tenors"],
        effective_date="15.12.2026",
        scheme_rates={**p_rates["entries"], **agri_parsed["entries"]},
        processing_fees=parse_sbi_processing_fees_html(fees_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/processing-fees"),
        penal_charges=parse_sbi_penal_charges_html(penal_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/penal-interest-other-charges"),
        credit_card_kfs=kfs,
    )

    # Conflict test when HTML page rate differs from official centralized SBI table (>0.15%)
    xpress_html = """
    <html><head><title>SBI Xpress Credit</title></head><body><div class="middle_inner"><div class="inner_pg_bg">
      <h1>SBI Xpress Credit</h1>
      <p>Personal loan for salaried borrowers up to Rs. 35 Lakhs. Rate of Interest: 11.45% to 14.95% p.a. No security, no guarantor.</p>
      <p>Visit nearest SBI branch or apply via YONO.</p>
    </div></div></body></html>
    """
    rec = parse_sbi_product_html(xpress_html, "https://sbi.co.in/web/personal-banking/loans/personal-loans/real-time-xpress-credit", ["personal"], "2026-12-16T00:00:00Z")
    assert rec is not None
    conflicts = []
    enrich_sbi_product(rec, reg, conflicts)
    assert len(conflicts) == 1
    assert rec.interest_rate.min_rate_pct == 10.25
    assert rec.processing_fees and "1.50%" in rec.processing_fees
    assert rec.charges.penal_charges and "2%" in rec.charges.penal_charges
    assert rec.charges.gst_applicable is True
    assert rec.collateral_requirements.is_collateral_required is False
    assert rec.application_info.application_status == "branch_application_required"


def test_sbi_sitemap_navigation_pdf_enrichment_and_playwright_hook() -> None:
    sitemap_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://sbi.co.in/web/business/sme/sme-loans/sme-loan-to-women-entrepreneur-sbi-asmita</loc></url>
      <url><loc>https://sbi.co.in/web/personal-banking/loans/calculators</loc></url>
    </urlset>
    """
    nav_html = """
    <html><body>
      <header><nav><a href="/web/personal-banking/loans/education-loans/scholar-loan-scheme">Scholar Loan</a></nav></header>
      <main><a href="/web/agri-rural/agriculture-banking/crop-loan/kisan-credit-card">KCC</a></main>
    </body></html>
    """
    spa_shell = "<html><body><div id='root'></div><script>window.__BOOT__=1;</script></body></html>"
    scholar_rendered_html = """
    <html><head><title>SBI Scholar Loan Scheme - Personal Banking</title></head><body><main class="inner_pg_bg">
      <h1>SBI Scholar Loan Scheme</h1>
      <p>Education loan for students securing admission in select premier institutions across India with concessional interest rates and quick sanction.</p>
      <p>Eligibility: Resident Indian students enrolled in IITs, IIMs, NITs, AIIMS, and other notified premier colleges across India.</p>
      <p>Processing Fee: Nil. Repayment period up to 15 years after course period plus 1 year moratorium.</p>
      <a href="/documents/26242/scholar_loan_brochure.pdf">Download Scholar Loan Brochure</a>
      <a href="https://pmvidyalaxmi.co.in/">Apply Online via PM Vidyalaxmi</a>
    </main></body></html>
    """
    asmita_html = """
    <html><head><title>SBI Asmita - SME Loan to Women Entrepreneurs</title></head><body><main>
      <h1>SBI Asmita</h1>
      <p>Collateral-free business loan exclusively for women entrepreneurs from Rs. 10 Lakh up to Rs. 5 Crore at EBLR linked interest rate 9.10% p.a.</p>
      <p>Applicant age 21 to 65 years. Visit nearest SBI branch to apply.</p>
    </main></body></html>
    """
    scholar_pdf = _build_minimal_pdf(
        [
            "SBI Scholar Loan Scheme Official Brochure w.e.f. 01.10.2026",
            "Age: Individuals aged minimum 18 years and maximum 35 years.",
            "Loan Amount: Minimum Rs. 1 Lakh to Maximum Rs. 1.50 Crore for IIM/IIT institutes.",
            "Interest Rate: 7.65% to 8.65% p.a. floating linked to EBLR.",
            "Collateral: Tangible collateral security required above Rs. 7.50 Lakh for non-premier lists.",
            "Documents Required: Admission letter, PAN Card, Aadhaar Card, Marksheets.",
        ]
    )

    scholar_url = "https://sbi.co.in/web/personal-banking/loans/education-loans/scholar-loan-scheme"
    asmita_url = "https://sbi.co.in/web/business/sme/sme-loans/sme-loan-to-women-entrepreneur-sbi-asmita"
    pdf_url = "https://sbi.co.in/documents/26242/scholar_loan_brochure.pdf"
    waf_home_url = "https://homeloans.sbi.bank.in/"
    nav_index_url = "https://sbi.bank.in/web/home/sitemap"

    call_counts = {}

    def _mock_get(url, timeout=20, allow_redirects=True, headers=None, **kwargs):
        call_counts[url] = call_counts.get(url, 0) + 1
        resp = MagicMock()
        resp.url = url
        if url == "https://sbi.co.in/sitemap.xml":
            resp.status_code = 200
            resp.headers = {"Content-Type": "application/xml"}
            resp.text = sitemap_xml
            resp.content = sitemap_xml.encode("utf-8")
        elif url == nav_index_url:
            resp.status_code = 200
            resp.headers = {"Content-Type": "text/html"}
            resp.text = nav_html
            resp.content = nav_html.encode("utf-8")
        elif url == scholar_url:
            resp.status_code = 200
            resp.headers = {"Content-Type": "text/html"}
            resp.text = spa_shell
            resp.content = spa_shell.encode("utf-8")
        elif url == asmita_url:
            if call_counts[url] == 1:
                resp.status_code = 502
                resp.headers = {"Content-Type": "text/html"}
                resp.text = "Bad Gateway"
                resp.content = b"Bad Gateway"
            else:
                resp.status_code = 200
                resp.headers = {"Content-Type": "text/html"}
                resp.text = asmita_html
                resp.content = asmita_html.encode("utf-8")
        elif url == pdf_url:
            resp.status_code = 200
            resp.headers = {"Content-Type": "application/pdf"}
            resp.text = ""
            resp.content = scholar_pdf
        elif url == waf_home_url:
            resp.status_code = 200
            resp.headers = {"Content-Type": "text/html"}
            waf = "The requested URL was rejected. Please consult with your administrator. Your support ID is: 99999"
            resp.text = waf
            resp.content = waf.encode("utf-8")
        else:
            resp.status_code = 404
            resp.headers = {"Content-Type": "text/html"}
            resp.text = ""
            resp.content = b""
        return resp

    mock_session = MagicMock()
    mock_session.get.side_effect = _mock_get
    client = CanaraHttpClient(
        delay_seconds=0,
        max_retries=0,
        captcha_retry_seconds=0,
        warmup_session=False,
        session=mock_session,
        base_url=SBI_PORTAL_BASE_URL,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
    )
    scraper = SbiScraper(
        client=client,
        categories_filter=["education", "women", "home"],
        discover_from_sitemap=True,
        discover_from_navigation=True,
        fetch_product_pdfs=True,
        rate_registry=SbiRateAndChargeRegistry(),
        playwright_fetcher=lambda u: scholar_rendered_html if "scholar-loan-scheme" in u else None,
    )
    out = scraper.run()

    # Scholar Loan (via Playwright + linked PDF) and SBI Asmita (recovered on bounded 502 retry)
    names = {p.loan_name for p in out.products}
    assert "SBI Scholar Loan Scheme" in names
    assert "SBI Asmita" in names

    scholar = next(p for p in out.products if p.loan_name == "SBI Scholar Loan Scheme")
    assert scholar.extraction_method == "playwright_bs4+pdf"
    assert scholar.age_limits.min_age_years == 18
    assert scholar.age_limits.max_age_years == 35
    assert scholar.loan_amount.max_amount_inr == 15_000_000.0
    assert scholar.interest_rate.min_rate_pct == 7.65
    assert scholar.collateral_requirements.is_collateral_required is True
    assert scholar.field_sources.get("age_limits") == pdf_url
    assert scholar.application_links == ["https://pmvidyalaxmi.co.in/"]

    # WAF Rejected page was never bypassed and was logged as inaccessible
    assert any("homeloans.sbi.bank.in" in e.url for e in out.errors)
    assert out.validation_report.dataset_validation_errors == []


def test_sbi_dedup_schema_parity_and_json_roundtrip(tmp_path: Path) -> None:
    p1 = parse_sbi_product_html(SAMPLE_SBI_GOLD_HTML, "https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans", ["gold"], "2026-12-16T00:00:00Z")
    p2 = parse_sbi_product_html(SAMPLE_SBI_GOLD_HTML, "https://sbi.bank.in/web/personal-banking/loans/gold-loan/personal-gold-loans", ["gold", "agriculture"], "2026-12-16T00:00:00Z")
    assert p1 is not None and p2 is not None

    deduped, merged_cnt = merge_duplicate_products_with_stats(
        [p1, p2],
        canonicalize_fn=sbi_canonicalize_url,
        shared_rate_urls=SBI_SHARED_RATE_CHARGE_URLS,
    )
    assert merged_cnt == 1
    assert len(deduped) == 1
    assert set(deduped[0].category_tags) == {"gold", "agriculture"}

    out = _assemble_scraper_output(
        verified_at="2026-12-16T00:00:00Z",
        deduped=deduped,
        duplicates_merged=merged_cnt,
        attempted_urls_by_cat={"gold": ["https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans"], "agriculture": ["https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans"]},
        accessible_urls_by_cat={"gold": ["https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans"], "agriculture": ["https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans"]},
        inaccessible_urls_by_cat={},
        errors=[],
        rate_benchmarks={"eblr_pct": 8.65, "rllr_pct": 8.25},
        rate_sources=[],
        all_conflicts=[],
        bank_label="State Bank of India",
        base_url=SBI_BASE_URL,
        shared_rate_charge_urls=SBI_SHARED_RATE_CHARGE_URLS,
        canonicalize_fn=sbi_canonicalize_url,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
        not_listed_categories=SBI_NOT_LISTED_CATEGORIES,
    )
    assert out.validation_report.dataset_validation_errors == []
    assert set(out.category_report.keys()) == set(CREDVANIAI_CATEGORIES)
    assert out.category_report["disability"].search_status == "not_listed"

    out_path = tmp_path / "sbi_loans.json"
    save_output_json(out, out_path)
    reloaded = ScraperOutput.model_validate_json(out_path.read_text(encoding="utf-8"))
    assert reloaded.total_unique_products == 1
    assert reloaded.products[0].bank == "sbi"
    assert validate_scraper_output(reloaded, allowed_hosts=SBI_ALLOWED_HOSTS, allowed_suffixes=SBI_ALLOWED_SUFFIXES) == []


def test_sbi_home_loan_card_ocr_scheme_separation_and_viewer_mapping() -> None:
    sample_home_rates_html = """
    <!doctype html>
    <html><body>
      <div class="col-md-9 middle_inner">
        <div class="tab-content">
          <div class="tab-pane active" id="menu_0">
            <p><img data-fileentryid="46721271" src="/documents/26242/0/CRAD+RATE+15122026.jpg/228c1d0c" /></p>
          </div>
        </div>
        <p><i>Last Updated On : Tuesday, 15-12-2026</i></p>
      </div>
      <div class="rates-panel-wrapper">
        <p>8.00%* p.a. onwards w.e.f. 15.10.2026</p>
        <p>7.50%* p.a. onwards w.e.f. 15.10.2026</p>
      </div>
    </body></html>
    """
    card_imgs = extract_sbi_rate_card_images(sample_home_rates_html, base_url="https://sbi.bank.in")
    assert card_imgs == ["https://sbi.co.in/documents/26242/0/CRAD+RATE+15122026.jpg/228c1d0c"]

    sample_ocr_text = """
    HOME & HOME RELATED LOAN INTEREST RATE*
    Home Loan (TL) 8.00% to 9.30%
    Home Loan Maxgain (OD) 8.50% to 9.80%
    Top Up Loan 8.50% to 11.25%
    Top Up (OD) Loan 9.00% to 11.75%
    Loan Against Property (P-LAP) 9.70% to 11.25%
    Reverse Mortgage Loan (RML) 11.05%
    YONO Insta Home Top up Loan 8.85%
    All Home Loans are linked to External bechmark Rate(EBLR) Prevailing EBLR=8.65%
    Additional premium of 10bps for non salaried customers with CIBIL score of less than 825 on Home Loans and Home Top up Loans
    Interest rate are based on CIBIL Score w.e.f. 15.12.2026
    """
    ocr_out = ocr_sbi_rate_card_image(
        b"fake-img-bytes",
        source_url=card_imgs[0],
        ocr_fn=lambda _b, _u: sample_ocr_text,
    )
    assert ocr_out is not None
    parsed = parse_sbi_home_card_text(
        ocr_out,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current",
        html_fallback=sample_home_rates_html,
    )
    entries = parsed["entries"]
    assert entries["home loan"].min_rate_pct == 8.00
    assert entries["home loan"].max_rate_pct == 9.30
    assert entries["home loan"].benchmark == "EBLR"
    assert entries["home loan"].rate_type == "Floating"
    assert entries["home loan"].effective_date == "15.12.2026"
    assert "7.50%*" in (entries["home loan"].raw_text or "")
    assert entries["home loan maxgain"].min_rate_pct == 8.50 and entries["home loan maxgain"].max_rate_pct == 9.80
    assert entries["home top up loan"].min_rate_pct == 8.50 and entries["home top up loan"].max_rate_pct == 11.25
    assert entries["home top up od"].min_rate_pct == 9.00 and entries["home top up od"].max_rate_pct == 11.75
    assert entries["loan against property (p-lap)"].min_rate_pct == 9.70 and entries["loan against property (p-lap)"].max_rate_pct == 11.25
    assert entries["reverse mortgage loan"].min_rate_pct == 11.05 and entries["reverse mortgage loan"].max_rate_pct == 11.05
    assert entries["insta home top up loan"].min_rate_pct == 8.85 and entries["insta home top up loan"].max_rate_pct == 8.85

    # Starting-rate-only HTML fallback MUST NOT assume starting rate is complete range
    teaser_only = parse_sbi_home_card_text(
        "",
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current",
        html_fallback=sample_home_rates_html,
    )
    assert teaser_only["entries"]["home loan"].min_rate_pct == 7.50
    assert teaser_only["entries"]["home loan"].max_rate_pct is None

    # Enrich Home Loan, Insta Home Top Up Loan, and Loyalty Car Loan without cross-contamination
    home_html = """
    <html><body>
      <div class="col-md-3"><p class="card-title">Home Loan</p>
        <ul class="featureMenu"><li><a data-toggle="pill" href="#menu_0">Features</a></li></ul>
      </div>
      <div class="col-md-9 middle_inner">
        <div id="menu_0" class="tab-pane"><ul><li>Interest Calculation on Daily Reducing Balance</li><li>Low Interest Rates with long repayment tenure up to 30 years and zero prepayment penalty</li></ul></div>
      </div>
    </body></html>
    """
    topup_html = """
    <html><body>
      <div class="col-md-3"><p class="card-title">Insta Home Top up Loan</p>
        <ul class="featureMenu"><li><a data-toggle="pill" href="#menu_0">Features</a></li></ul>
      </div>
      <div class="col-md-9 middle_inner">
        <div id="menu_0" class="tab-pane"><ul><li>Available as Overdraft with low interest rate for existing Home Loan borrowers</li><li>24*7 Availability with digital sanction</li></ul></div>
      </div>
    </body></html>
    """
    loyalty_html = """
    <html><body>
      <div class="col-md-3"><p class="card-title">Loyalty Car Loan Scheme(For existing Home Loan Borrowers)</p>
        <ul class="featureMenu"><li><a data-toggle="pill" href="#menu_0">Features</a></li></ul>
      </div>
      <div class="col-md-9 middle_inner">
        <div id="menu_0" class="tab-pane"><ul><li>Minimum Net Annual Income of the borrower should be Rs. 2.00 Lacs</li><li>Eligibility for existing SBI Home Loan borrowers with repayment tenure up to 84 months and competitive interest rate</li></ul></div>
      </div>
    </body></html>
    """
    reg = SbiRateAndChargeRegistry(
        eblr_pct=8.65,
        effective_date="15.12.2026",
        scheme_rates={
            **entries,
            "loyalty car loan": parse_sbi_scheme_rates_html(
                "<html><body><main><table><tr><th>Scheme</th><th>Effective</th></tr><tr><td>Loyalty Car Loan Scheme</td><td>From 8.60% to 9.55% (MCLR)</td></tr></table></main></body></html>",
                source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/auto-loans",
            )["entries"]["loyalty car loan"],
        },
    )
    home_rec = parse_sbi_product_html(home_html, "https://sbi.co.in/web/yono/home-loan", ["home"], "2026-12-17T00:00:00Z")
    topup_rec = parse_sbi_product_html(topup_html, "https://sbi.co.in/web/yono/insta-home-top-up-loan", ["home"], "2026-12-17T00:00:00Z")
    loyalty_rec = parse_sbi_product_html(loyalty_html, "https://sbi.co.in/web/personal-banking/loans/auto-loans/sbi-loyalty-car-loan-scheme", ["vehicle"], "2026-12-17T00:00:00Z")
    assert home_rec is not None
    assert topup_rec is not None
    assert loyalty_rec is not None

    conflicts: list = []
    enrich_sbi_product(home_rec, reg, conflicts)
    enrich_sbi_product(topup_rec, reg, conflicts)
    enrich_sbi_product(loyalty_rec, reg, conflicts)

    assert home_rec.interest_rate.min_rate_pct == 8.00
    assert home_rec.interest_rate.max_rate_pct == 9.30
    assert home_rec.interest_rate.benchmark == "EBLR"
    assert home_rec.interest_rate.effective_date == "15.12.2026"
    assert any("10bps" in c for c in home_rec.interest_rate.category_concessions)

    assert topup_rec.interest_rate.min_rate_pct == 8.85
    assert topup_rec.interest_rate.max_rate_pct == 8.85
    assert topup_rec.interest_rate.benchmark == "EBLR"

    assert loyalty_rec.interest_rate.min_rate_pct == 8.60
    assert loyalty_rec.interest_rate.max_rate_pct == 9.55
    assert loyalty_rec.interest_rate.benchmark == "MCLR"
    assert loyalty_rec.primary_category == "vehicle"

    # Viewer mapping uses actual Pydantic fields (primary_category / category_tags / interest_rate.benchmark / rate_benchmarks)
    from scripts.view_loans import format_product_summary

    viewer_out = _assemble_scraper_output(
        verified_at="2026-12-17T00:00:00Z",
        deduped=[home_rec, topup_rec, loyalty_rec],
        duplicates_merged=0,
        attempted_urls_by_cat={"home": [home_rec.source_urls[0], topup_rec.source_urls[0]], "vehicle": [loyalty_rec.source_urls[0]]},
        accessible_urls_by_cat={"home": [home_rec.source_urls[0], topup_rec.source_urls[0]], "vehicle": [loyalty_rec.source_urls[0]]},
        inaccessible_urls_by_cat={},
        errors=[],
        rate_benchmarks={"eblr_pct": 8.65, "effective_date": "15.12.2026"},
        rate_sources=[],
        all_conflicts=[],
        bank_label="State Bank of India",
        base_url=SBI_BASE_URL,
        shared_rate_charge_urls=SBI_SHARED_RATE_CHARGE_URLS,
        canonicalize_fn=sbi_canonicalize_url,
        allowed_hosts=SBI_ALLOWED_HOSTS,
        allowed_suffixes=SBI_ALLOWED_SUFFIXES,
        not_listed_categories=SBI_NOT_LISTED_CATEGORIES,
    )
    rendered_view = format_product_summary(viewer_out, category="home")
    assert "Primary Category: home" in rendered_view
    assert "Product Benchmark: EBLR" in rendered_view
    assert "Global Benchmarks: {'eblr_pct': 8.65" in rendered_view
    assert "Loyalty Car Loan" not in rendered_view

    # Ensure date-hyphen-rate strings like "15.10.2026– 8.15%" never leak "26.0" into max_rate_pct
    surya_html = """
    <html><body><main>
      <h1>SBI Surya Ghar – Loan for Solar Roof Top</h1>
      <p>Interest Rate (Floating Interest Rate): EBLR - 2.15% Effective Rate as of 15.10.2026 date: 6.00% | EBLR + 0% - Effective Rate as of 15.10.2026– 8.15%</p>
      <p>Please note that this loan is available at floating rate of interest: (a) 5.75% p.a. up to Rs. 2 lacs; (b) 7.90% p.a. above Rs. 2 lacs and up to Rs. 6 lacs.</p>
    </main></body></html>
    """
    surya_rec = parse_sbi_product_html(
        surya_html,
        "https://sbi.co.in/web/personal-banking/loans/pm-surya-ghar-loan-for-solar-roof-top",
        ["home", "personal"],
        "2026-12-17T00:00:00Z",
    )
    assert surya_rec is not None
    assert surya_rec.interest_rate.min_rate_pct == 5.75
    assert surya_rec.interest_rate.max_rate_pct == 8.15


def test_sbi_regression_outdated_rate_schedules_and_comment_stripping() -> None:
    """Outdated schedules (2018/2020/7% MCLR) must never override current rates, while newer page schedules win."""
    sme_2018_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Interest Rate for SME Loans for Quarter ended 30.06.2018 (1Y MCLR for June'18)</p>
      <table>
        <tr><th>Scheme</th><th>Effective Interest Rate</th></tr>
        <tr><td>CGTMSE</td><td>10.50% - 12.25%</td></tr>
      </table>
    </div></div></body></html>
    """
    parsed_2018 = parse_sbi_scheme_rates_html(
        sme_2018_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/sme-segment",
    )
    assert parsed_2018["is_historical"] is True
    assert parsed_2018["entries"]["cgtmse"].is_historical is True

    sec_legacy_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Effective w.e.f. 15.12.2025</p>
      <table>
        <tr><th>Scheme</th><th>MCLR</th><th>Effective Interest Rate</th></tr>
        <tr><td>Gold Loan (Legacy)</td><td>7.00%</td><td>7.50%</td></tr>
        <tr><td>Gold Loan</td><td>8.75%</td><td>9.20% - 9.85%</td></tr>
      </table>
    </div></div></body></html>
    """
    parsed_sec = parse_sbi_scheme_rates_html(
        sec_legacy_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/loans-against-securities",
    )
    assert parsed_sec["entries"]["gold loan"].is_historical is False
    assert parsed_sec["entries"]["gold loan"].min_rate_pct == 9.20

    # Newer product-page schedule (15.12.2026) preserved over older centralized table (15.12.2025)
    pension_html = """
    <html><head><title>SBI Pension Loan</title></head><body><main>
      <h1>SBI Pension Loan</h1>
      <!-- Promotional old teaser 8.50% must be stripped -->
      <p>Rate of Interest w.e.f. 15.12.2026: 11.55% to 12.05% p.a. fixed. Apply at nearest SBI branch.</p>
    </main></body></html>
    """
    pension_rec = parse_sbi_product_html(
        pension_html,
        "https://sbi.co.in/web/personal-banking/loans/personal-loans/loans-to-pensioners",
        ["personal"],
        "2026-12-17T00:00:00Z",
    )
    assert pension_rec is not None
    assert pension_rec.interest_rate.min_rate_pct == 11.55
    assert pension_rec.interest_rate.max_rate_pct == 12.05
    assert "8.50" not in (pension_rec.interest_rate.raw_text or "")

    older_table = parse_sbi_scheme_rates_html(
        """<html><body><main><p>Effective w.e.f. 15.12.2025</p>
        <table><tr><th>Scheme</th><th>Effective Rate</th></tr>
        <tr><td>SBI Pension Loan</td><td>11.15% - 11.65%</td></tr></table></main></body></html>""",
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/personal-loans-schemes",
    )["entries"]["sbi pension loan"]

    reg = SbiRateAndChargeRegistry(
        scheme_rates={
            "cgtmse": parsed_2018["entries"]["cgtmse"],
            "sbi pension loan": older_table,
        }
    )
    cgtmse_rec = parse_sbi_product_html(
        "<html><body><main><h1>CGTMSE Collateral Free SME Loan</h1><p>Credit guarantee scheme for micro and small enterprises offering collateral-free term loans and working capital eligibility.</p></main></body></html>",
        "https://sbi.co.in/web/business/sme/sme-loans/cgtmse",
        ["business"],
        "2026-12-17T00:00:00Z",
    )
    assert cgtmse_rec is not None
    conflicts: list = []
    enrich_sbi_product(cgtmse_rec, reg, conflicts)
    enrich_sbi_product(pension_rec, reg, conflicts)

    # Historical CGTMSE rate rejected; newer Pension Loan schedule kept with conflict resolution recorded
    assert cgtmse_rec.interest_rate.min_rate_pct is None
    assert pension_rec.interest_rate.min_rate_pct == 11.55
    assert pension_rec.interest_rate.max_rate_pct == 12.05
    assert pension_rec.interest_rate.effective_date == "15.12.2026"
    assert any("kept_newer_product_page_schedule" in str(c.get("resolution", "")) for c in conflicts)


def test_sbi_regression_rate_slabs_benchmarks_spreads_and_cross_contamination() -> None:
    """Verify multi-row edu headers without rowspan, auto Fixed/MCLR metadata, gold spread, agri PDF, and no retail fallback."""
    edu_rates_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Effective w.e.f. 15.12.2025</p>
      <table>
        <tr><th>Scheme / Amount Slab</th><th>Effective Rate (% p.a.)</th></tr>
        <tr><th>Girls Student</th><th>All others</th></tr>
        <tr><td>SBI Student Loan</td><td>Up to Rs. 7.50 Lakh</td><td>9.65</td><td>10.15</td></tr>
        <tr><td>SBI Student Loan</td><td>Above Rs. 7.50 Lakh</td><td>10.15</td><td>10.65</td></tr>
        <tr><td>SBI Scholar Loan</td><td>Premier Institutes</td><td>7.65</td><td>8.40</td></tr>
        <tr><td>Global Ed-vantage</td><td>Above Rs. 7.50 Lakh</td><td>9.65</td><td>10.15</td></tr>
        <tr><td>Shaurya Education Loan</td><td>Defence Personnel</td><td>9.40</td><td>9.90</td></tr>
      </table>
    </div></div></body></html>
    """
    edu = parse_sbi_scheme_rates_html(
        edu_rates_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/education-loan-scheme",
    )["entries"]
    assert edu["sbi student loan"].min_rate_pct == 9.65
    assert edu["sbi student loan"].max_rate_pct == 10.65
    assert edu["sbi student loan"].women_concession_pct == 0.50
    assert edu["sbi scholar loan"].min_rate_pct == 7.65
    assert edu["global ed-vantage"].min_rate_pct == 9.65
    assert edu["shaurya education loan"].min_rate_pct == 9.40

    auto_rates_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Fixed Rate-Interest rate applied at the time of disbursement. Effective Interest Rate with no reset.</p>
      <table>
        <tr><th>Scheme</th><th>(3-month MCLR: 8.50%)</th></tr>
        <tr><th>CIC Score / Category</th><th>Spread</th><th>Effective Interest Rate</th></tr>
        <tr><td>New Car Loan (CIC Score >= 750)</td><td>0.45% - 1.30%</td><td>8.95% - 9.80%</td></tr>
      </table>
    </div></div></body></html>
    """
    auto = parse_sbi_scheme_rates_html(
        auto_rates_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/auto-loans",
    )["entries"]
    assert auto["sbi car loan"].min_rate_pct == 8.95
    assert auto["sbi car loan"].max_rate_pct == 9.80
    assert auto["sbi car loan"].rate_type == "Fixed"

    # Gold Loan MCLR column must NOT pollute spread_pct
    gold_html = """
    <html><body><main>
      <h1>SBI Personal Gold Loan</h1>
      <table>
        <tr><th>Scheme</th><th>1Y MCLR</th><th>Spread</th><th>Effective Interest Rate</th></tr>
        <tr><td>SBI Personal Gold Loan</td><td>8.75%</td><td>0.45% - 1.40%</td><td>9.20% - 10.15%</td></tr>
      </table>
    </main></body></html>
    """
    gold_rec = parse_sbi_product_html(
        gold_html,
        "https://sbi.co.in/web/personal-banking/loans/gold-loan/personal-gold-loans",
        ["gold"],
        "2026-12-17T00:00:00Z",
    )
    assert gold_rec is not None
    assert gold_rec.interest_rate.spread_pct == "0.45% - 1.40%"
    assert "8.75" not in (gold_rec.interest_rate.spread_pct or "")

    # Agri ROI PDF: skip MCLR/EBLR reference rows and separate spreads from effective rates
    agri_pdf = _build_minimal_pdf(
        [
            "SBI AGRI RATE STRUCTURE w.e.f. 15.10.2026\n"
            "MCLR (as on 15.10.2026): 7.85% 8.85% 8.95%\n"
            "EBLR 8.15+CRP | RLLR 7.75+CRP\n"
            "Agri Infra Fund (AIF-Scheme): 1Y MCLR + 3.5% Fix Rate 9.00%\n"
            "Kisan Credit Card (KCC) up to Rs. 3 Lakh: 7.00% p.a. (EBLR linked)"
        ]
    )
    agri = parse_sbi_agri_rates_pdf(agri_pdf, source_url="https://sbi.co.in/documents/agri_rates.pdf")["entries"]
    assert agri["aif-scheme"].min_rate_pct == 9.00
    assert agri["aif-scheme"].max_rate_pct == 9.00
    assert agri["aif-scheme"].spread_pct == "3.5%"

    # Commercial Vehicle & NRI Online OD against Deposit must NOT receive retail Car / Xpress Credit fallbacks
    cv_rec = parse_sbi_product_html(
        "<html><body><main><h1>SBI Commercial Vehicle Loan</h1><p>Term loan finance for commercial transport fleets, trucks, and passenger carriers with flexible repayment tenure.</p></main></body></html>",
        "https://sbi.co.in/web/business/sme/sme-loans/commercial-vehicle-loan",
        ["business", "vehicle"],
        "2026-12-17T00:00:00Z",
    )
    od_rec = parse_sbi_product_html(
        "<html><body><main><h1>NRI Online Overdraft Against Fixed Deposit</h1><p>Overdraft facility against NRE and FCNR term deposits with digital eligibility and flexible repayment.</p></main></body></html>",
        "https://sbi.co.in/web/nri/loans/online-overdraft-against-fixed-deposit",
        ["personal", "credit_lines"],
        "2026-12-17T00:00:00Z",
    )
    assert cv_rec is not None and od_rec is not None
    reg = SbiRateAndChargeRegistry(
        scheme_rates={
            **auto,
            "xpress credit": parse_sbi_scheme_rates_html(
                "<html><body><main><table><tr><th>Scheme</th><th>Effective Rate</th></tr><tr><td>Xpress Credit</td><td>10.25% - 15.25%</td></tr></table></main></body></html>",
                source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/personal-loans-schemes",
            )["entries"]["xpress credit"],
        }
    )
    enrich_sbi_product(cv_rec, reg, [])
    enrich_sbi_product(od_rec, reg, [])
    assert cv_rec.interest_rate.min_rate_pct is None
    assert od_rec.interest_rate.min_rate_pct is None


def test_sbi_regression_loan_amounts_and_income_limits() -> None:
    """Verify Rent Plus, Asmita, Surya Ghar, PMMY Mudra, and LAMF quantum & income rules."""
    rent_plus_html = """
    <html><body><main>
      <h1>SBI Rent Plus</h1>
      <p>Loan against future rent receivables for property owners.</p>
      <ul>
        <li>Minimum Permissible under the scheme: Rs. 50,000/-</li>
        <li>Maximum Permissible under the scheme: in metros Rs. 7.50 Crore</li>
        <li>For example, if net monthly rent is Rs. 15,000, eligible loan amount would be Rs. 101865/-.</li>
      </ul>
    </main></body></html>
    """
    rp = parse_sbi_product_html(rent_plus_html, "https://sbi.co.in/web/business/sme/sme-loans/sbi-rent-plus", ["business", "lap"], "2026-12-17T00:00:00Z")
    assert rp is not None
    assert rp.loan_amount.min_amount_inr == 50_000.0
    assert rp.loan_amount.max_amount_inr == 75_000_000.0

    asmita_html = """
    <html><body><main>
      <h1>SBI Asmita</h1>
      <p>Minimum loan amount above Rs. 10 Lakh and Maximum Rs. 5 Crore for women entrepreneurs.</p>
    </main></body></html>
    """
    asm = parse_sbi_product_html(asmita_html, "https://sbi.co.in/web/business/sme/sme-loans/sbi-asmita", ["business", "women"], "2026-12-17T00:00:00Z")
    assert asm is not None
    assert asm.loan_amount.min_amount_inr == 1_000_000.0
    assert asm.loan_amount.max_amount_inr == 50_000_000.0

    surya_html = """
    <html><body><main>
      <h1>SBI Surya Ghar - Loan for Solar Roof Top</h1>
      <ul>
        <li>Up to 3 KW | Loan Amount: Maximum Loan Amount Rs. 2.00 Lacs</li>
        <li>Above 3 KW up to 10 KW: Maximum Loan Amount Rs. 6.00 Lacs</li>
        <li>To avail loan for more than Rs. 2 lacs and up to Rs. 6 lacs, net annual income should be Rs. 3 lacs and above.</li>
      </ul>
    </main></body></html>
    """
    surya = parse_sbi_product_html(surya_html, "https://sbi.co.in/web/personal-banking/loans/pm-surya-ghar-loan-for-solar-roof-top", ["home", "personal"], "2026-12-17T00:00:00Z")
    assert surya is not None
    assert surya.loan_amount.min_amount_inr is None
    assert surya.loan_amount.max_amount_inr == 600_000.0
    assert surya.income_limits.min_annual_income_inr == 300_000.0
    assert surya.income_limits.max_annual_income_inr is None

    pmmy_html = """
    <html><body><main>
      <h1>Pradhan Mantri Mudra Yojana (PMMY)</h1>
      <ul>
        <li>Shishu: Loans up to Rs. 50,000/-</li>
        <li>Kishor: Loans from Rs. 50,001 to Rs. 5.00 Lakhs</li>
        <li>Tarun: Loans above Rs. 5.00 Lakhs to Rs. 10.00 Lakhs</li>
      </ul>
    </main></body></html>
    """
    pmmy = parse_sbi_product_html(pmmy_html, "https://sbi.co.in/web/business/sme/sme-loans/pmmy", ["business"], "2026-12-17T00:00:00Z")
    assert pmmy is not None
    assert pmmy.loan_amount.min_amount_inr is None
    assert pmmy.loan_amount.max_amount_inr == 1_000_000.0
    shishu = next((d for d in pmmy.loan_amount.special_purpose_limits if d.get("purpose") == "shishu_mudra"), None)
    assert shishu is not None and shishu["max_amount_inr"] == 50_000.0

    lamf_html = """
    <html><body><main>
      <h1>Loan Against Mutual Fund Units (LAMF)</h1>
      <ul>
        <li>Minimum Loan Amount: Rs. 25,000/-</li>
        <li>Equity/Hybrid/ETF MF: Rs. 20 Lakhs (against Equity if availed digitally is Rs. 1 Crore)</li>
        <li>Debt/FMP MF: Rs. 5 Crore</li>
      </ul>
    </main></body></html>
    """
    lamf = parse_sbi_product_html(lamf_html, "https://sbi.co.in/web/personal-banking/loans/loans-against-securities/loan-against-mutual-fund-units", ["credit_lines", "personal"], "2026-12-17T00:00:00Z")
    assert lamf is not None
    assert lamf.loan_amount.min_amount_inr == 25_000.0
    assert lamf.loan_amount.max_amount_inr == 50_000_000.0


def test_sbi_regression_app_status_home_separation_charges_and_benefits() -> None:
    """Verify Insta Top-up online status, domestic vs NRI Home dedup separation, Auto GST/charge isolation, and benefits."""
    insta_html = """
    <html><body><main>
      <h1>Insta Home Top up Loan</h1>
      <p>Instant pre-approved top-up loan completely online via YONO with zero paperwork and no branch visits.</p>
      <p>Processing Fee: 0.75% of Term loan amount + applicable GST.</p>
    </main></body></html>
    """
    insta = parse_sbi_product_html(insta_html, "https://sbi.co.in/web/yono/insta-home-top-up-loan", ["home"], "2026-12-17T00:00:00Z")
    assert insta is not None
    assert insta.application_info.application_status == "online_application_available"
    assert insta.charges.gst_applicable is True
    assert insta.charges.processing_fees and "0.75%" in insta.charges.processing_fees
    assert insta.field_sources.get("special_benefits") == "https://sbi.co.in/web/yono/insta-home-top-up-loan"
    assert insta.special_benefits and any("no branch visit" in b.lower() or "zero paperwork" in b.lower() for b in insta.special_benefits)

    # Separate domestic Home Loan vs NRI Home Loan must remain distinct after dedup
    dom_home = parse_sbi_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Regular domestic home loan for resident Indians with flexible repayment tenure up to 30 years and transparent interest rates.</p></main></body></html>",
        "https://sbi.co.in/web/yono/home-loan",
        ["home"],
        "2026-12-17T00:00:00Z",
    )
    nri_home = parse_sbi_product_html(
        "<html><body><main><h1>NRI Home Loan</h1><p>Home loan tailored for Non-Resident Indians (NRIs) and PIOs to buy residential property in India with easy repayment tenure.</p></main></body></html>",
        "https://sbi.co.in/web/nri/loans/home-loan",
        ["home"],
        "2026-12-17T00:00:00Z",
    )
    assert dom_home is not None and nri_home is not None
    deduped, merged = merge_duplicate_products_with_stats(
        [dom_home, nri_home],
        canonicalize_fn=sbi_canonicalize_url,
        shared_rate_urls=SBI_SHARED_RATE_CHARGE_URLS,
    )
    assert merged == 0 and len(deduped) == 2

    # Auto Loans prepayment/GST must apply ONLY to retail Auto Loans, NOT Surya Ghar or Tractor Loan
    penal_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Penal Interest: 2% p.a. on overdue amount for irregular accounts.</p>
      <p>Auto Loans: Pre-payment / foreclosure charges 3% + applicable GST within 2 years.</p>
    </div></div></body></html>
    """
    penal = parse_sbi_penal_charges_html(penal_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/penal-interest-other-charges")
    assert penal["auto_prepayment_charges"] and "3%" in penal["auto_prepayment_charges"]
    assert penal["auto_gst_applicable"] is True
    assert penal["gst_applicable"] is not True

    reg = SbiRateAndChargeRegistry(penal_charges=penal)
    surya = parse_sbi_product_html(
        """<html><body><main><h1>SBI Surya Ghar - Loan for Solar Roof Top</h1>
        <p>Financing for residential solar rooftop installation under PM Surya Ghar scheme with easy tenure and eligibility.</p>
        <p>7. | Tenor | Pre-payment penalty | NIL pre-payment charges.</p></main></body></html>""",
        "https://sbi.co.in/web/personal-banking/loans/pm-surya-ghar-loan-for-solar-roof-top",
        ["home", "personal"],
        "2026-12-17T00:00:00Z",
    )
    tractor = parse_sbi_product_html(
        "<html><body><main><h1>SBI New Tractor Loan</h1><p>Farm mechanization tractor finance for farmers and agricultural cooperatives with flexible repayment tenure.</p></main></body></html>",
        "https://sbi.co.in/web/agri-rural/agriculture-banking/tractor-loan",
        ["agriculture", "vehicle"],
        "2026-12-17T00:00:00Z",
    )
    car = parse_sbi_product_html(
        "<html><body><main><h1>SBI New Car Loan</h1><p>Passenger car loan for resident individuals purchasing new four-wheelers with convenient repayment tenure.</p></main></body></html>",
        "https://sbi.co.in/web/personal-banking/loans/auto-loans/sbi-new-car-loan-scheme",
        ["vehicle"],
        "2026-12-17T00:00:00Z",
    )
    assert surya is not None and tractor is not None and car is not None
    enrich_sbi_product(surya, reg, [])
    enrich_sbi_product(tractor, reg, [])
    enrich_sbi_product(car, reg, [])

    assert "3%" not in (surya.charges.other_charges or "")
    assert "7." not in (surya.charges.other_charges or "")
    assert surya.charges.gst_applicable is not True
    assert "3%" not in (tractor.charges.other_charges or "")
    assert tractor.charges.gst_applicable is not True
    assert car.charges.other_charges and "3%" in car.charges.other_charges
    assert car.charges.gst_applicable is True

    # Special benefits avoid broken 'incl.' fragments and stay None (not_disclosed) when absent
    shakti = parse_sbi_product_html(
        """<html><body><main><h1>SBI Surya Shakti</h1>
        <p>Financing for solar power projects incl. rooftop installations with easy eligibility and flexible repayment tenure. Zero hidden cost benefit for MSMEs.</p></main></body></html>""",
        "https://sbi.co.in/web/business/sme/sme-loans/sbi-surya-shakti",
        ["business"],
        "2026-12-17T00:00:00Z",
    )
    plain = parse_sbi_product_html(
        "<html><body><main><h1>Plain Working Capital Loan</h1><p>Standard working capital facility for eligible businesses with assessment based on financial statements and tenure.</p></main></body></html>",
        "https://sbi.co.in/web/business/sme/sme-loans/working-capital",
        ["business"],
        "2026-12-17T00:00:00Z",
    )
    assert shakti is not None and plain is not None
    assert shakti.special_benefits is not None
    assert all(b.strip().lower() != "incl." for b in shakti.special_benefits)
    assert plain.special_benefits is None
    assert plain.field_status.get("special_benefits") == "not_disclosed"
    for src_u in surya.field_sources.values():
        assert is_allowed_host(src_u, SBI_ALLOWED_HOSTS, SBI_ALLOWED_SUFFIXES)


def test_sbi_regression_dated_faq_suppression_ebr_inheritance_and_stale_schedule_replacement() -> None:
    """Ensure newer 15.10.2026 slabs beat 15.12.2025 FAQ schedules, EBR/Floating inherit from prose, and 2023/2025 schedules get superseded."""
    # 1. Surya Ghar live FAQ structure: Effective Rate as of 15.10.2026 suppresses explicit As on date (15.12.2025) FAQ rates
    surya_live_html = """
    <html><body><main>
      <h1>SBI Surya Ghar – Loan for Solar Roof Top</h1>
      <p>9. | Processing Fee | NIL</p>
      <p>7. | Tenor | Maximum 120 months including moratorium (No pre-payment penalty).</p>
      <p>Interest Rate (Floating Interest Rate): EBLR - 2.15% Effective Rate as of 15.10.2026 date: 6.00% | EBLR + 0% - Effective Rate as of 15.10.2026– 8.15%</p>
      <p>Q: What is the rate of interest?</p>
      <p>A: As on date (15.12.2025), the interest rate is as follows:</p>
      <p>(a) Upto Rs. 2.00 lacs: 5.75% p.a.</p>
      <p>(b) Above Rs. 2.00 lacs and upto Rs. 6.00 lacs: 7.90% p.a.</p>
    </main></body></html>
    """
    surya_rec = parse_sbi_product_html(
        surya_live_html,
        "https://sbi.co.in/web/personal-banking/loans/pm-surya-ghar-loan-for-solar-roof-top",
        ["home", "personal"],
        "2026-12-17T00:00:00Z",
    )
    assert surya_rec is not None
    assert surya_rec.interest_rate.min_rate_pct == 6.00
    assert surya_rec.interest_rate.max_rate_pct == 8.15
    assert surya_rec.interest_rate.effective_date == "15.10.2026"
    assert surya_rec.interest_rate.spread_pct == "-2.15% to 0%"
    assert len(surya_rec.interest_rate.rate_slabs) >= 2
    assert any("ignored_outdated_schedule" in str(c.get("resolution", "")) for c in surya_rec.interest_rate.conflicts)
    assert surya_rec.processing_fees == "NIL"
    assert surya_rec.charges.other_charges == "No pre-payment penalty"

    # 2. Education EBR + Floating inheritance from prose + Mean ROI exclusion
    edu_live_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>SBI EDUCATION LOAN SCHEMES - RATE OF INTEREST (w.e.f. 15.12.2026)</p>
      <p>The interest rates are linked to External Benchmark rate* (EBR) and will be floating for entire period of loan.</p>
      <p>Mean Rate of Interest (Q2 FY27): 9.26%</p>
      <table>
        <tr><th>Name of Schemes</th><th colspan="2">Rate of Interest per Anum</th></tr>
        <tr><th>Scheme</th><th>Girls Student</th><th>All others</th></tr>
        <tr><td>SBI PM Vidyalaxmi Scheme</td><td>PMVL - Utkarsh</td><td>7.65%</td><td>7.65%</td></tr>
        <tr><td>SBI Scholar Loan Scheme</td><td>List AA</td><td>7.65%</td><td>8.40%</td></tr>
      </table>
    </div></div></body></html>
    """
    edu_parsed = parse_sbi_scheme_rates_html(
        edu_live_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/education-loan-scheme",
    )
    assert edu_parsed["entries"]["sbi pm-vidyalaxmi"].benchmark == "EBR"
    assert edu_parsed["entries"]["sbi pm-vidyalaxmi"].rate_type == "Floating"
    assert edu_parsed["entries"]["sbi scholar loan"].min_rate_pct == 7.65
    assert edu_parsed["entries"]["sbi scholar loan"].max_rate_pct == 8.40

    # 3. Securities rates: strip "One Year MCLR is 8.95%..." and supersede older 2023/2025 page schedules
    sec_live_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <p>Rate Of Interest (w.e.f. 15.10.2026)</p>
      <table>
        <tr><th>Scheme</th><th>1- year MCLR</th><th>Spread over 1 year MCLR</th><th>Effective Interest Rate</th></tr>
        <tr><td>Loan against Mutual Fund Units</td><td>8.85%</td><td>1.25%</td><td>10.20% p.a. One Year MCLR is 8.95% + Spread is 1.25 BPS = 10.20%</td></tr>
        <tr><td>Loan against Sovereign Gold Bond (SGB)</td><td>8.85%</td><td>2.00%</td><td>10.85%</td></tr>
      </table>
    </div></div></body></html>
    """
    sec_parsed = parse_sbi_scheme_rates_html(
        sec_live_html,
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/loan-against-securities-and-consumer-durable-loans",
    )
    assert sec_parsed["entries"]["loan against mutual fund"].min_rate_pct == 10.20
    assert sec_parsed["entries"]["loan against mutual fund"].max_rate_pct == 10.20
    assert sec_parsed["entries"]["loan against mutual fund"].spread_pct == "1.25%"

    sgb_old_html = """
    <html><body><main>
      <h1>Loan against Sovereign Gold Bond</h1>
      <p>Rate of Interest w.e.f. 15.08.2023: 10.95% p.a. fixed. Visit your selected branch.</p>
    </main></body></html>
    """
    sgb_rec = parse_sbi_product_html(
        sgb_old_html,
        "https://sbi.co.in/web/personal-banking/loans/loans-against-securities/loan-against-sovereign-gold-bond",
        ["gold", "personal"],
        "2026-12-17T00:00:00Z",
    )
    assert sgb_rec is not None
    reg = SbiRateAndChargeRegistry(scheme_rates=sec_parsed["entries"])
    conflicts: list = []
    enrich_sbi_product(sgb_rec, reg, conflicts)
    assert sgb_rec.interest_rate.min_rate_pct == 10.85
    assert sgb_rec.interest_rate.effective_date == "15.10.2026"
    assert any("superseded_older_product_page_schedule" in str(c.get("resolution", "")) for c in conflicts)

    # 4. Stand-Up India arithmetic & "with effect from" date parsing + Home Card OCR spread_pct is None
    sui_html = """
    <html><body><main>
      <h1>Stand-Up India</h1>
      <p>Rate of Interest: EBLR + 3.25% (8.90% + 3.25% = 12.15% p.a.) with effect from 15.02.2025.</p>
      <p>Composite loan between 10 lakh and 1 Crore for setting up greenfield enterprises.</p>
    </main></body></html>
    """
    sui_rec = parse_sbi_product_html(sui_html, "https://sbi.co.in/web/business/sme/sme-government-schemes/sui", ["business"], "2026-12-17T00:00:00Z")
    assert sui_rec is not None
    assert sui_rec.interest_rate.min_rate_pct == 12.15
    assert sui_rec.interest_rate.max_rate_pct == 12.15
    assert sui_rec.interest_rate.spread_pct == "3.25%"
    assert sui_rec.interest_rate.effective_date == "15.02.2025"
    assert sui_rec.loan_amount.min_amount_inr == 1_000_000.0
    assert sui_rec.loan_amount.max_amount_inr == 10_000_000.0

    home_card = parse_sbi_home_card_text(
        "Home Loan (TL) | 8.00% to 9.30%\nAll Home Loans are linked to EBLR Prevailing EBLR=8.65% w.e.f. 15.12.2026",
        source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current",
    )
    assert home_card["entries"]["home loan"].spread_pct is None


def test_sbi_regression_amount_traps_age_and_application_isolation() -> None:
    """Prevent processing fees, GST caps, margin rows, and collateral thresholds from polluting loan_amount; verify app statuses and links."""
    # Gold loan: Rs. 1,000/- processing fee must NOT replace Rs. 5,000 minimum loan
    mpgl_html = """
    <html><body><main>
      <h1>Multi Purpose Gold Loan</h1>
      <p>Minimum Loan Amount: Rs. 5,000/- and Maximum Loan Amount: Rs. 25.00 Lakhs.</p>
      <p>Processing Charges: 0.50% of loan amount subject to minimum Rs. 1,000/- + applicable GST.</p>
    </main></body></html>
    """
    mpgl = parse_sbi_product_html(mpgl_html, "https://sbi.co.in/web/agri-rural/agriculture-banking/gold-loan/multi-purpose-gold-loan", ["gold"], "2026-12-17T00:00:00Z")
    assert mpgl is not None
    assert mpgl.loan_amount.min_amount_inr == 5_000.0
    assert mpgl.loan_amount.max_amount_inr == 2_500_000.0

    # LAMF: (Minimum Rs 1,000 and Maximum: Rs 10,000 +applicable GST) fee note must NOT override Rs 25,000/- min loan
    lamf_fee_trap = """
    <html><body><main>
      <h1>Loan Against Mutual Fund</h1>
      <p>Minimum Loan Amount: Rs 25,000/- and Maximum Loan: Debt/FMP MF: Rs 5 Crore.</p>
      <p>Processing Fee: 0.50% of loan amount (Minimum Rs 1,000 and Maximum: Rs 10,000 +applicable GST).</p>
    </main></body></html>
    """
    lamf_rec = parse_sbi_product_html(lamf_fee_trap, "https://sbi.co.in/web/personal-banking/loans/loans-against-securities/loan-against-mutual-fund-units", ["personal", "credit_lines"], "2026-12-17T00:00:00Z")
    assert lamf_rec is not None
    assert lamf_rec.loan_amount.min_amount_inr == 25_000.0
    assert lamf_rec.loan_amount.max_amount_inr == 50_000_000.0

    # PM-Vidyalaxmi: margin table rows (Up to 4 lakh | Nil; Above 4 lakh) & co-borrower 75L threshold must not leak
    pmvl_html = """
    <html><body><main>
      <h1>SBI PM-Vidyalaxmi Scheme</h1>
      <div class="tab-pane">
        <p>Quantum of Loan: Maximum up to Rs. 7.50 Lakhs.</p>
        <table><tr><th>Loan Limit</th><th>Margin</th></tr><tr><td>Loans upto Rs. 4.00 lakh</td><td>Nil</td></tr></table>
        <p>Parent/guardian as co-borrower is mandatory for loans above Rs. 7.50 Lakhs and up to Rs. 75.00 Lakh.</p>
      </div>
    </main></body></html>
    """
    pmvl = parse_sbi_product_html(pmvl_html, "https://sbi.co.in/web/personal-banking/sbi-pm-vidyalaxmi", ["education"], "2026-12-17T00:00:00Z")
    assert pmvl is not None
    assert pmvl.loan_amount.min_amount_inr is None
    assert pmvl.loan_amount.max_amount_inr == 750_000.0

    # NSC/KVP no upper limit + branch_application_required + Home Loan Min/Max. Age dot syntax
    nsc_html = """
    <html><body><main>
      <h1>Loan against NSC/KVP</h1>
      <p>Max: No Limit. No ceiling on maximum loan amount.</p>
      <p>Please avail loan from branch only through nearest SBI branch.</p>
    </main></body></html>
    """
    nsc = parse_sbi_product_html(nsc_html, "https://sbi.co.in/web/personal-banking/loans/loans-against-securities/nsc-kvp", ["personal"], "2026-12-17T00:00:00Z")
    assert nsc is not None
    assert nsc.loan_amount.no_upper_limit is True
    assert nsc.loan_amount.min_amount_inr is None
    assert nsc.loan_amount.max_amount_inr is None
    assert nsc.application_info.application_status == "branch_application_required"

    home_age = parse_sbi_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Domestic SBI Home Loan for salaried and self-employed resident Indians with flexible repayment tenure up to 30 years. Min Age : 18 years & Max. Age : 70 years for eligible applicants.</p></main></body></html>",
        "https://sbi.co.in/web/yono/home-loan",
        ["home"],
        "2026-12-17T00:00:00Z",
    )
    assert home_age is not None
    assert home_age.age_limits.min_age_years == 18
    assert home_age.age_limits.max_age_years == 70

    # YONO LAMF digital click-Apply-Now -> online; NRI OD rejects homeloans.sbi; NRI Car rejects /auto-loans hub
    yono_lamf = parse_sbi_product_html(
        """<html><body><main><h1>Loan Against Mutual Fund (LAMF)</h1>
        <p>Digital overdraft facility against mutual fund units with instant sanction and flexible repayment. Click on Apply Now on YONO, enter OTP & confirm; Overdraft limit will be enabled digitally.</p></main></body></html>""",
        "https://sbi.co.in/web/yono/loan-against-mutual-fund-lamf",
        ["personal", "credit_lines"],
        "2026-12-17T00:00:00Z",
    )
    assert yono_lamf is not None
    assert yono_lamf.application_info.application_status == "online_application_available"

    nri_od = parse_sbi_product_html(
        """<html><body><main><h1>NRI Online OD against Deposit</h1>
        <a href="https://homeloans.sbi/">Apply Home Loan</a>
        <p>Online overdraft facility against NRE and FCNR term deposits for Non-Resident Indians with flexible repayment tenure and zero prepayment penalty.</p></main></body></html>""",
        "https://sbi.co.in/web/nri/loans/over-draft-against-deposits",
        ["personal"],
        "2026-12-17T00:00:00Z",
    )
    assert nri_od is not None
    assert nri_od.application_links == []

    ok_hub, reason_hub = validate_sbi_application_url("https://sbi.co.in/web/personal-banking/loans/auto-loans")
    assert ok_hub is False and reason_hub == "irrelevant_utility_link"

    ok_agri_hub, reason_agri_hub = validate_sbi_application_url("https://sbi.co.in/web/agri-rural/agriculture-banking/micro-credit")
    assert ok_agri_hub is False and reason_agri_hub == "irrelevant_utility_link"
    agri_hub_prod = parse_sbi_product_html(
        "<html><body><main><h1>Micro Credit</h1><p>Micro Credit Features Eligibility loan amount interest rate repayment.</p></main></body></html>",
        "https://sbi.co.in/web/agri-rural/agriculture-banking/micro-credit",
        ["agriculture"],
        "2026-12-17T00:00:00Z",
    )
    assert agri_hub_prod is None


def test_sbi_regression_nested_processing_fees_and_cross_product_isolation() -> None:
    """Nested Car Loan fee table expands cleanly via rowspan, placeholders get rejected, and SME/PAPL/Micro Credit stay isolated."""
    pf_html = """
    <html><body><div class="middle_inner"><div class="inner_pg_bg">
      <table>
        <tr><th>Auto Loan Scheme</th><th colspan="3">Processing Fee</th></tr>
        <tr>
          <td>SBI CAR LOAN (For New Vehicle)</td>
          <td rowspan="4" colspan="3">
            <table>
              <tr><th>Loan Amount</th><th>Processing Fee (Salaried customers incl. Pensioners)</th><th>Processing Fee (Non-Salaried customers)</th></tr>
              <tr><td>Up to ₹ 5 Lakh</td><td>₹ 500/- + GST</td><td>₹ 750/- + GST</td></tr>
              <tr><td>Above ₹ 10 Lacs</td><td>₹ 1500/- + GST</td><td>₹ 2000/- + GST</td></tr>
            </table>
          </td>
        </tr>
        <tr><td>SBI NRI - CAR LOAN SCHEME (For New Vehicle)</td></tr>
        <tr><td>SBI LOYALTY CAR LOAN SCHEME (For Home Loan Borrowers)</td></tr>
        <tr><td>SBI GREEN CAR (Electric Vehicle)</td></tr>
        <tr><td>Assured Car Loan</td><td colspan="3">NIL</td></tr>
        <tr><td>Auto Loan Scheme</td><td>Processing Fee (PF)</td><td>Maximum PF</td><td>Minimum PF</td></tr>
      </table>
      <table>
        <tr><th>Scheme Name</th><th>Processing Fees</th></tr>
        <tr><td>Loan against Mortgage of Immovable Property</td><td>1.01% of the Loan amount ; Max Rs 50933</td></tr>
        <tr><td>Xpress Credit</td><td>1.50% of the loan amount with a minimum of Rs 1000 + GST</td></tr>
      </table>
    </div></div></body></html>
    """
    fees = parse_sbi_processing_fees_html(pf_html, source_url="https://sbi.co.in/web/interest-rates/interest-rates/processing-fees")
    assert "Salaried" in fees["sbi car loan"]["processing_fees"]
    assert "Salaried" in fees["loyalty car loan"]["processing_fees"]
    assert "Salaried" in fees["green car loan"]["processing_fees"]
    assert fees["assured car loan"]["processing_fees"] == "NIL"
    assert "auto loan scheme" not in fees

    reg = SbiRateAndChargeRegistry(
        scheme_rates={
            "loan against property (p-lap)": SbiRateEntry(
                product_key="loan against property (p-lap)",
                min_rate_pct=9.70,
                max_rate_pct=11.25,
                rate_type="Floating",
                benchmark="EBLR",
                effective_date="15.12.2026",
                source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/home-loans-interest-rates-current",
            ),
            "xpress credit": SbiRateEntry(
                product_key="xpress credit",
                min_rate_pct=10.25,
                max_rate_pct=15.25,
                rate_type="Floating",
                benchmark="MCLR",
                source_url="https://sbi.co.in/web/interest-rates/interest-rates/loan-schemes-interest-rates/personal-loans-schemes",
            ),
        },
        processing_fees=fees,
        credit_card_kfs={
            "min_rate_pct": 33.0,
            "max_rate_pct": 45.0,
            "fees_raw": "Annual Fees on SBI Credit Card",
            "interest_free_period_raw": "20-50 days",
        },
        penal_charges={
            "auto_prepayment_charges": "Pre-payment penalty @ 1% + GST",
            "auto_gst_applicable": True,
        },
    )

    sme_lap = parse_sbi_product_html(
        "<html><body><main><h1>Loan Against Property</h1><p>Commercial SME mortgage facility for MSME enterprises against immovable commercial or residential property with flexible repayment tenure.</p></main></body></html>",
        "https://sbi.co.in/web/business/sme/sme-loans/loan-against-property",
        ["business", "lap"],
        "2026-12-17T00:00:00Z",
    )
    papl = parse_sbi_product_html(
        "<html><body><main><h1>Pre Approved Personal Loan</h1><p>Pre-approved instant personal loan on YONO for eligible SBI salary and savings account holders. Avail low loan processing fee. Click here to view interest rate.</p></main></body></html>",
        "https://sbi.co.in/web/yono/pre-approved-personal-loan",
        ["personal"],
        "2026-12-17T00:00:00Z",
    )
    micro_cc = parse_sbi_product_html(
        "<html><body><main><h1>Micro Credit Card</h1><p>Working capital Mudra card up to Rs. 5 Lakhs for micro businesses and small enterprises under CGTMSE guarantee coverage.</p></main></body></html>",
        "https://sbi.co.in/web/business/micro-credit-card",
        ["business", "credit_lines"],
        "2026-12-17T00:00:00Z",
    )
    yono_car = parse_sbi_product_html(
        "<html><body><main><h1>Car loan</h1><p>New car loan for purchasing passenger cars with convenient repayment tenure and eligibility. No prepayment charges for floating select scheme.</p></main></body></html>",
        "https://sbi.co.in/web/yono/car-loan",
        ["vehicle"],
        "2026-12-17T00:00:00Z",
    )
    assert sme_lap and papl and micro_cc and yono_car
    enrich_sbi_product(sme_lap, reg, [])
    enrich_sbi_product(papl, reg, [])
    enrich_sbi_product(micro_cc, reg, [])
    enrich_sbi_product(yono_car, reg, [])

    # SME LAP & PAPL & SME Micro Credit Card stay free of retail contamination; yono_car has no duplicate prepayment contradiction
    assert sme_lap.interest_rate.min_rate_pct is None
    assert sme_lap.processing_fees is None
    assert papl.processing_fees is None
    assert "processing_fees" not in papl.field_sources
    assert papl.charges.gst_applicable is not True
    assert micro_cc.interest_rate.min_rate_pct is None
    assert micro_cc.processing_fees is None
    assert yono_car.charges.other_charges and "No prepayment charges" in yono_car.charges.other_charges
    assert "1%" not in yono_car.charges.other_charges




