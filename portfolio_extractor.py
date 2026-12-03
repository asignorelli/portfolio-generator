import asyncio
from pathlib import Path
from urllib.parse import urlparse
import fitz  # PyMuPDF
from playwright.async_api import async_playwright

RESUME_DIR = Path("data/resumes")  # Folder containing 0001.pdf, 0002.pdf, etc.
OUTPUT_DIR = Path("data/portfolios")  # Matches your evaluation script's folder

# Domains to ignore so we don't accidentally scrape GitHub/LinkedIn instead of their personal site
IGNORED_DOMAINS = {
    "github.com",
    "linkedin.com",
    "twitter.com",
    "x.com",
    "kaggle.com",
    "medium.com",
    "leetcode.com",
    "youtube.com",
    "instagram.com",
    "facebook.com",
    "://google.com",
    "://google.com",
}


def find_portfolio_url(pdf_path: Path) -> str | None:
    """Extracts all clickable URI annotations from a PDF and returns the likely portfolio URL."""
    doc = fitz.open(pdf_path)
    candidates = []

    for page in doc:
        for link in page.get_links():
            uri = link.get("uri", "").strip()
            if not uri.startswith(("http://", "https://")):
                continue

            domain = urlparse(uri).netloc.lower().removeprefix("www.")
            if any(
                domain == ignored or domain.endswith("." + ignored)
                for ignored in IGNORED_DOMAINS
            ):
                continue

            candidates.append(uri)

    # Return the first non-social HTTP/HTTPS link (usually at the top of the resume)
    return candidates[0] if candidates else None


async def fetch_rendered_html(url: str, output_path: Path, browser) -> bool:
    """Loads the URL in a headless browser, waits for JS rendering, and saves outerHTML."""
    context = await browser.new_context(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
    page = await context.new_page()
    try:
        # Wait until network activity settles so React/Next.js/Webflow content loads
        await page.goto(url, wait_until="networkidle", timeout=20000)
        # Extra 1.5s buffer for animations or lazy-loaded text
        await page.wait_for_timeout(1500)

        html_content = await page.content()
        output_path.write_text(html_content, encoding="utf-8")
        return True
    except Exception as e:
        print(f"  [!] Failed to fetch {url}: {e}")
        return False
    finally:
        await context.close()


async def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pdf_files = sorted(RESUME_DIR.glob("*.pdf"))

    if not pdf_files:
        print(f"No PDF files found in {RESUME_DIR}")
        return

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        for pdf_path in pdf_files:
            sample_id = pdf_path.stem  # e.g., "0001" from "0001.pdf"
            out_file = OUTPUT_DIR / f"{sample_id}.html"

            if out_file.exists():
                print(f"[{sample_id}] Already exists, skipping.")
                continue

            portfolio_url = find_portfolio_url(pdf_path)
            if not portfolio_url:
                print(
                    f"[{sample_id}] No portfolio link found in {pdf_path.name}"
                )
                continue

            print(f"[{sample_id}] Fetching {portfolio_url} ...")
            success = await fetch_rendered_html(
                portfolio_url, out_file, browser
            )
            if success:
                print(f"[{sample_id}] Saved to {out_file}")

        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
