"""Offline unit tests for the Union Bank of India loan data extraction module."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.scraper.config import CREDVANIAI_CATEGORIES  # noqa: E402
from app.scraper.hdfc_pipeline import save_error_log_json  # noqa: E402
from app.scraper.http_client import CanaraHttpClient  # noqa: E402
from app.scraper.models import ScraperOutput  # noqa: E402
from app.scraper.pipeline import save_output_json  # noqa: E402
from app.scraper.union_bank_config import (  # noqa: E402
    UBI_ALLOWED_HOSTS,
    UBI_ALLOWED_SUFFIXES,
    UBI_BASE_URL,
)
from app.scraper.union_bank_parser import (  # noqa: E402
    UbiRateAndChargeRegistry,
    extract_ubi_pagination_links,
    is_ubi_boilerplate_url,
    is_ubi_waf_or_captcha,
    parse_ubi_product_html,
    parse_ubi_rate_page_html,
    ubi_canonicalize_url,
)
from app.scraper.union_bank_pipeline import (  # noqa: E402
    UnionBankScraper,
    classify_ubi_url_categories,
    deduplicate_ubi_products,
)
from app.scraper.validator import validate_scraper_output  # noqa: E402


SAMPLE_UBI_HOME_HTML = """
<html>
<head><title>Union Home | Union Bank of India</title></head>
<body>
  <header><nav><a href="/en/details/union-personal">Personal</a></nav></header>
  <main>
    <h1>Union Home Loan</h1>
    <h2>Overview</h2>
    <p>Union Home helps resident and NRI borrowers purchase, construct, or renovate residential property with flexible repayment tenure up to 30 years.</p>
    <h2>Loan Amount</h2>
    <p>Minimum loan amount ₹2 Lakh to maximum loan amount ₹10 Cr. Margin: 10% to 20%.</p>
    <h2>Eligibility</h2>
    <ul>
      <li>Age: 18 to 75 years</li>
      <li>Minimum monthly income: ₹25,000</li>
      <li>CIBIL score of 750 and above for lowest rate band</li>
    </ul>
    <h2>Required Documents</h2>
    <ul>
      <li>PAN Card and Aadhaar Card</li>
      <li>Latest 3 months salary slips and 6 months bank statement</li>
    </ul>
    <h2>Benefits</h2>
    <p>0.05% concession for women borrowers. Zero prepayment charges on floating rate individual home loans. Tax benefits under Section 80C and 24(b).</p>
    <h2>How to Apply</h2>
    <p>Apply online via VYOM mobile app or Union Bank of India portal.</p>
    <a href="https://digital.unionbankofindia.co.in/apply/home?utm_source=web">Apply Now</a>
  </main>
  <footer><p>Copyright Union Bank of India</p></footer>
</body>
</html>
"""


def test_ubi_canonicalize_boilerplate_pagination_and_waf() -> None:
    assert (
        ubi_canonicalize_url("https://www.unionbankofindia.co.in/english/home.aspx?utm_source=x")
        == "https://www.unionbankofindia.bank.in/en/home"
    )
    assert is_ubi_boilerplate_url("https://www.unionbankofindia.bank.in/hi/details/union-home") is True
    assert is_ubi_boilerplate_url("https://www.unionbankofindia.bank.in/en/details/union-home") is False
    assert is_ubi_waf_or_captcha("<html><title>Access Denied</title><p>Request blocked</p></html>") is True
    assert is_ubi_waf_or_captcha(SAMPLE_UBI_HOME_HTML) is False

    pag_html = """
    <html><body>
      <div class="pagination">
        <a rel="next" href="/en/details/msme-loans?page=2">Next</a>
      </div>
    </body></html>
    """
    links = extract_ubi_pagination_links(pag_html, "https://www.unionbankofindia.bank.in/en/details/msme-loans")
    assert links == ["https://www.unionbankofindia.bank.in/en/details/msme-loans?page=2"]


def test_ubi_rate_tables_eblr_mclr_and_formula_resolution() -> None:
    html = """
    <html><body><main>
      <h1>MCLR and EBLR (w.e.f. 21-12-2026)</h1>
      <table>
        <tr><th>Benchmark</th><th>Rate</th></tr>
        <tr><td>EBLR</td><td>8.75%</td></tr>
        <tr><td>Overnight MCLR</td><td>8.00%</td></tr>
        <tr><td>1 Year MCLR</td><td>9.00%</td></tr>
        <tr><td>Base Rate</td><td>10.60%</td></tr>
        <tr><td>BPLR</td><td>13.25%</td></tr>
      </table>
      <table>
        <tr><th>Scheme</th><th>Rate / Spread</th><th>Effective Interest Rate</th></tr>
        <tr><td>Union Home Loan</td><td>EBLR - 1.60% to EBLR + 0.50%</td><td>7.15% to 9.25% p.a.</td></tr>
        <tr><td>Processing Fees</td><td colspan="2">0.50% of loan amount (max ₹15,000) + GST</td></tr>
        <tr><td>Union Swarna Shakti (USSLS)</td><td>EBLR + 1.40%</td><td></td></tr>
        <tr><td>Union Nari Shakti</td><td>EBLR + 2.25%</td><td></td></tr>
      </table>
    </main></body></html>
    """
    entries, benchmarks, eff = parse_ubi_rate_page_html(
        html,
        "https://www.unionbankofindia.bank.in/en/details/rate-of-interest",
        "retail_rates",
    )
    assert eff == "21-12-2026"
    assert benchmarks["eblr_pct"] == 8.75
    assert benchmarks["mclr_1yr_pct"] == 9.00
    assert benchmarks["base_rate_pct"] == 10.60
    assert benchmarks["bplr_pct"] == 13.25
    assert entries["home_loan"].min_rate_pct == 7.15
    assert entries["home_loan"].max_rate_pct == 9.25
    assert entries["home_loan"].processing_fees and "0.50%" in entries["home_loan"].processing_fees
    assert entries["home_loan"].gst_applicable is True
    # Formula resolution: 8.75 + 1.40 = 10.15, 8.75 + 2.25 = 11.00
    assert entries["gold_retail"].min_rate_pct == 10.15
    assert entries["nari_shakti"].min_rate_pct == 11.00


def test_ubi_product_html_strict_nulls_and_dedup() -> None:
    rec = parse_ubi_product_html(
        SAMPLE_UBI_HOME_HTML,
        "https://www.unionbankofindia.bank.in/en/details/union-home",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    assert rec is not None
    assert rec.loan_name == "Union Home Loan"
    assert rec.bank == "union_bank_of_india"
    assert rec.age_limits.min_age_years == 18
    assert rec.age_limits.max_age_years == 75
    assert rec.income_limits.min_monthly_income_inr == 25000.0
    assert rec.loan_amount.min_amount_inr == 200_000.0
    assert rec.loan_amount.max_amount_inr == 100_000_000.0
    assert rec.repayment_tenure.max_months == 360
    assert rec.interest_rate.women_concession_pct == 0.05
    assert rec.application_info.official_application_url == "https://digital.unionbankofindia.co.in/apply/home"
    # Never fabricate missing values
    assert rec.interest_rate.min_rate_pct is None
    assert rec.processing_fees is None

    dup = parse_ubi_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Buy or build your dream home with Union Bank of India housing finance and flexible EMIs.</p></main></body></html>",
        "https://www.unionbankofindia.bank.in/en/details/union-home-copy",
        ["home"],
        "2026-12-21T00:00:00Z",
    )
    gold_other = parse_ubi_product_html(
        "<html><body><main><h1>Home Loan</h1><p>Gold-backed loan for residential renovation and urgent home upgrade requirements.</p></main></body></html>",
        "https://www.unionbankofindia.bank.in/en/details/union-gold-renovation",
        ["gold"],
        "2026-12-21T00:00:00Z",
    )
    assert dup and gold_other
    out, merged = deduplicate_ubi_products([rec, dup, gold_other])
    assert merged == 1
    assert len(out) == 2
    assert {p.primary_category for p in out} == {"home", "gold"}


def test_ubi_category_classification_and_pipeline_roundtrip(tmp_path: Path) -> None:
    assert classify_ubi_url_categories("https://www.unionbankofindia.bank.in/en/details/union-mortgage")[0] == "lap"
    assert classify_ubi_url_categories("https://www.unionbankofindia.bank.in/en/details/kisan-credit-card")[0] == "agriculture"
    assert "women" in classify_ubi_url_categories("https://www.unionbankofindia.bank.in/en/details/union-nari-shakti")
    assert classify_ubi_url_categories("https://www.unionbankofindia.bank.in/en/details/union-miles")[0] == "vehicle"

    def _mock_get(url, timeout=20, allow_redirects=True, headers=None, **kwargs):
        resp = MagicMock()
        resp.url = url
        if url.endswith("/robots.txt"):
            txt = "User-agent: *\nAllow: /\n"
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/plain"}, txt, txt.encode()
        elif url == "https://www.unionbankofindia.bank.in/en/details/union-home":
            resp.status_code, resp.headers, resp.text, resp.content = 200, {"Content-Type": "text/html"}, SAMPLE_UBI_HOME_HTML, SAMPLE_UBI_HOME_HTML.encode()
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
        base_url=UBI_BASE_URL,
        allowed_hosts=UBI_ALLOWED_HOSTS,
        allowed_suffixes=UBI_ALLOWED_SUFFIXES,
    )
    scraper = UnionBankScraper(
        client=client,
        categories_filter=["home"],
        discover_from_sitemap=False,
        discover_from_navigation=False,
        respect_robots_txt=True,
        rate_registry=UbiRateAndChargeRegistry(eblr_pct=8.75),
    )
    output = scraper.run()
    assert output.bank == "Union Bank of India"
    assert any("Home Loan" in p.loan_name for p in output.products)
    assert set(output.category_report.keys()) == set(CREDVANIAI_CATEGORIES)
    assert output.validation_report.dataset_validation_errors == []

    out_file = tmp_path / "union_bank_of_india.json"
    err_file = tmp_path / "union_bank_scrape_errors.json"
    save_output_json(output, out_file)
    save_error_log_json(scraper.errors, err_file, bank="Union Bank of India")

    reloaded = ScraperOutput.model_validate_json(out_file.read_text(encoding="utf-8"))
    assert reloaded.bank == "Union Bank of India"
    assert validate_scraper_output(reloaded) == []
    err_payload = json.loads(err_file.read_text(encoding="utf-8"))
    assert err_payload["bank"] == "Union Bank of India"
    assert err_payload["total_errors"] == len(scraper.errors)
