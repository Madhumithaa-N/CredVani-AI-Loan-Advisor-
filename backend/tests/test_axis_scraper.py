"""Offline unit tests for the Axis Bank loan data extraction module."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.axis_config import (  # noqa: E402
    AXIS_ALLOWED_HOSTS,
    AXIS_ALLOWED_SUFFIXES,
    AXIS_BASE_URL,
)
from app.scraper.axis_parser import (  # noqa: E402
    AxisRateAndChargeRegistry,
    axis_canonicalize_url,
    is_axis_boilerplate_url,
    is_axis_waf_or_captcha,
    parse_axis_product_html,
    parse_axis_rate_page_html,
)
from app.scraper.axis_pipeline import (  # noqa: E402
    AxisScraper,
    classify_axis_url_categories,
    deduplicate_axis_products,
)
from app.scraper.config import CREDVANIAI_CATEGORIES  # noqa: E402
from app.scraper.hdfc_pipeline import save_error_log_json  # noqa: E402
from app.scraper.http_client import CanaraHttpClient  # noqa: E402
from app.scraper.models import ScraperOutput  # noqa: E402
from app.scraper.pipeline import save_output_json  # noqa: E402
from app.scraper.validator import validate_scraper_output  # noqa: E402


SAMPLE_AXIS_HOME_HTML = """
<html>
<head><title>Home Loan - Apply Online | Axis Bank</title></head>
<body>
  <header><nav><a href="/loans/personal-loan">Personal</a></nav></header>
  <main>
    <h1>Axis Bank Home Loan (Dec 2026)</h1>
    <h2>Overview</h2>
    <p>Axis Bank Home Loans help salaried and self-employed customers buy, build, or renovate residential property with tenure up to 30 years.</p>
    <h2>Eligibility Criteria</h2>
    <ul>
      <li>Age: 21 to 65 years</li>
      <li>Minimum monthly income: ₹25,000</li>
      <li>CIBIL score of 751 and above for best rate</li>
    </ul>
    <h2>Required Documents</h2>
    <ul>
      <li>PAN Card and Aadhaar Card</li>
      <li>Latest 3 months salary slips and 6 months bank statement</li>
    </ul>
    <h2>Benefits</h2>
    <p>Zero prepayment charges on floating rate individual home loans. Tax benefits under Section 80C and 24(b).</p>
    <a href="https://application.axis.bank.in/homeloan?utm_source=web">Apply Now</a>
  </main>
  <footer><p>Copyright Axis Bank</p></footer>
</body>
</html>
"""


def test_axis_canonicalize_boilerplate_and_waf() -> None:
    assert axis_canonicalize_url("https://www.axisbank.com/retail/loans/home-loan?utm_source=x") == "https://www.axis.bank.in/loans/home-loan"
    assert is_axis_boilerplate_url("https://www.axis.bank.in/loans/home-loan/home-loan-in-bangalore") is True
    assert is_axis_boilerplate_url("https://www.axis.bank.in/loans/personal-loan/1-lakh-personal-loan") is True
    assert is_axis_boilerplate_url("https://www.axis.bank.in/loans/home-loan") is False
    assert is_axis_waf_or_captcha("<html><title>Access Denied</title><p>Request blocked</p></html>") is True
    assert is_axis_waf_or_captcha(SAMPLE_AXIS_HOME_HTML) is False


def test_axis_rate_tables_effective_roi_and_gold_summary() -> None:
    # 1. Home Loan table with REPO + Spread AND Effective Rate of Interest (must derive Repo=6.00% and NOT leak spread!)
    home_rates_html = """
    <html><body><main>
      <h1>Home Loan Interest Rates (Dec 2026)</h1>
      <table>
        <tr><th colspan="3">Interest Rates (per annum)</th></tr>
        <tr><th>Cibil Score</th><th>REPO + Spread</th><th>Effective Rate of Interest</th></tr>
        <tr><td>Cibil Score - 751 and above</td><td>REPO + 2.00% to REPO + 2.85%</td><td>8.00% to 8.85% p.a.</td></tr>
        <tr><td>Between 750 and below</td><td>REPO + 2.20% to REPO + 3.10%</td><td>8.20% to 9.10% p.a.</td></tr>
      </table>
      <table>
        <tr><th>Type of Charge</th><th>Charges Applicable</th></tr>
        <tr><td>Processing charge</td><td>Up to 1% of the loan amount or ₹10,000 (whichever is higher)</td></tr>
      </table>
    </main></body></html>
    """
    entry, repo_pct, _, _ = parse_axis_rate_page_html(
        home_rates_html,
        "https://www.axis.bank.in/loans/home-loan/interest-rates-charges",
        "home_loan_rates",
    )
    assert entry is not None
    assert repo_pct == 6.0
    assert entry.min_rate_pct == 8.00
    assert entry.max_rate_pct == 9.10
    assert entry.processing_fees and "1%" in entry.processing_fees

    # 2. Personal Loan 2-row merged header (Min ROI / Max ROI / Mean Rate — must exclude Mean Rate!)
    pl_rates_html = """
    <html><body><main>
      <table>
        <tr><th>Product</th><th colspan="2">Rate of interest disbursed Jul'26 - Sep'26</th><th>Mean Rate</th></tr>
        <tr><th></th><th>Min ROI per annum</th><th>Max ROI per annum</th><th></th></tr>
        <tr><td>Personal Loan</td><td>8.75%</td><td>21.55%</td><td>12.79%</td></tr>
      </table>
    </main></body></html>
    """
    pl_entry, _, _, _ = parse_axis_rate_page_html(
        pl_rates_html,
        "https://www.axis.bank.in/loans/personal-loan/interest-rates-charges",
        "personal_loan_rates",
    )
    assert pl_entry is not None
    assert pl_entry.min_rate_pct == 8.75
    assert pl_entry.max_rate_pct == 21.55

    # 3. Gold Loan Parameters | Min | Max summary table
    gold_html = """
    <html><body><main>
      <table>
        <tr><th>Parameters</th><th>Min</th><th>Max</th></tr>
        <tr><td>Interest Rate</td><td>9.75%</td><td>17%</td></tr>
        <tr><td>Tenure</td><td>6 months</td><td>36 months</td></tr>
        <tr><td>Loan amount</td><td>₹50,001</td><td>₹40 lakhs</td></tr>
      </table>
    </main></body></html>
    """
    gold_entry, _, _, _ = parse_axis_rate_page_html(
        gold_html,
        "https://www.axis.bank.in/loans/gold-loan/interest-rates-charges",
        "gold_loan_rates",
    )
    assert gold_entry is not None
    assert gold_entry.min_rate_pct == 9.75
    assert gold_entry.max_rate_pct == 17.0
    assert gold_entry.min_amount_inr == 50001.0
    assert gold_entry.max_amount_inr == 4_000_000.0
    assert gold_entry.min_tenure_months == 6
    assert gold_entry.max_tenure_months == 36


def test_axis_product_html_strict_nulls_and_dedup() -> None:
    rec = parse_axis_product_html(SAMPLE_AXIS_HOME_HTML, "https://www.axis.bank.in/loans/home-loan", ["home"], "2026-12-21T00:00:00Z")
    assert rec is not None
    assert rec.loan_name == "Axis Bank Home Loan"
    assert rec.age_limits.min_age_years == 21
    assert rec.age_limits.max_age_years == 65
    assert rec.income_limits.min_monthly_income_inr == 25000.0
    assert rec.repayment_tenure.max_months == 360
    assert rec.application_info.application_status == "online_application_available"
    assert rec.application_info.official_application_url == "https://application.axis.bank.in/homeloan"
    # Never fabricate missing rates or processing fees
    assert rec.interest_rate.min_rate_pct is None
    assert rec.processing_fees is None

    dup = parse_axis_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Buy your dream home with Axis Bank at competitive floating interest rates and flexible tenure.</p></main></body></html>",
        "https://www.axis.bank.in/loans/home-loan-copy",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    gold_other = parse_axis_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Secured against gold ornaments for residential renovation and urgent home upgrade expenses.</p></main></body></html>",
        "https://www.axis.bank.in/loans/gold-loan-renovation",
        ["gold"],
        "2026-12-21T00:00:00Z",
    )
    assert dup and gold_other
    out, merged = deduplicate_axis_products([rec, dup, gold_other])
    assert merged == 1
    assert len(out) == 2
    assert {p.primary_category for p in out} == {"home", "gold"}


def test_axis_category_classification_and_pipeline_roundtrip(tmp_path: Path) -> None:
    assert classify_axis_url_categories("https://www.axis.bank.in/loans/loan-against-property")[0] == "lap"
    assert classify_axis_url_categories("https://www.axis.bank.in/agri-and-rural/loans/tractor-loans")[0] == "agriculture"
    assert classify_axis_url_categories("https://www.axis.bank.in/loans/personal-loan/personal-loan-for-women")[0] == "women"

    def _mock_get(url, timeout=20, allow_redirects=True, headers=None, **kwargs):
        resp = MagicMock()
        resp.url = url
        if url.endswith("/robots.txt"):
            txt = "User-agent: *\nAllow: /\n"
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/plain"}, txt, txt.encode()
        elif url == "https://www.axis.bank.in/loans/home-loan":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, SAMPLE_AXIS_HOME_HTML, SAMPLE_AXIS_HOME_HTML.encode()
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
        base_url=AXIS_BASE_URL,
        allowed_hosts=AXIS_ALLOWED_HOSTS,
        allowed_suffixes=AXIS_ALLOWED_SUFFIXES,
    )
    scraper = AxisScraper(
        client=client,
        categories_filter=["home"],
        discover_from_sitemap=False,
        discover_from_navigation=False,
        respect_robots_txt=True,
        rate_registry=AxisRateAndChargeRegistry(repo_rate_pct=6.0),
    )
    output = scraper.run()
    assert output.bank == "Axis Bank"
    assert any("Home Loan" in p.loan_name for p in output.products)
    assert set(output.category_report.keys()) == set(CREDVANIAI_CATEGORIES)
    assert output.validation_report.dataset_validation_errors == []

    out_file = tmp_path / "axis_loans.json"
    err_file = tmp_path / "axis_scrape_errors.json"
    save_output_json(output, out_file)
    save_error_log_json(scraper.errors, err_file, bank="Axis Bank")

    reloaded = ScraperOutput.model_validate_json(out_file.read_text(encoding="utf-8"))
    assert reloaded.bank == "Axis Bank"
    assert validate_scraper_output(reloaded) == []
    err_payload = json.loads(err_file.read_text(encoding="utf-8"))
    assert err_payload["bank"] == "Axis Bank"
    assert err_payload["total_errors"] == len(scraper.errors)
