"""Download the real portfolios listed in data/portfolio_links.csv.

Many portfolios (React, Next.js, Vue...) build their text with JavaScript, so a
plain download gets an empty shell. This opens each site in a headless browser,
waits for it to load, scrolls to the bottom so lazy sections appear, and saves
the page as it looks after JavaScript has run.

Saves:  data/portfolios/<id>.html
Log:    data/portfolio_downloads.csv  (what happened to every site, including failures)

Usage (from the repo root):
    pip install playwright
    playwright install chromium
    python data/download_portfolios.py              # every ID that has no portfolio yet
    python data/download_portfolios.py 0010 0019    # only these IDs
    python data/download_portfolios.py --force      # re-download, overwriting existing files

Only the home page is saved. If someone's portfolio spreads across several pages
(/about, /projects), the other pages aren't included.
"""

import argparse
import csv
import re
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

DATA_DIR = Path(__file__).resolve().parent
LINKS_FILE = DATA_DIR / "portfolio_links.csv"
LOG_FILE = DATA_DIR / "portfolio_downloads.csv"
DEFAULT_OUT_DIR = DATA_DIR / "portfolios"

MIN_WORDS = 50          # same threshold the scoring script warns at
LOAD_TIMEOUT_MS = 30_000
IDLE_TIMEOUT_MS = 10_000
SETTLE_MS = 1_500       # extra wait for fade-in animations after scrolling

# Expired domains often show a parking page instead of the portfolio.
PARKED = re.compile(
    r"domain (is|may be) for sale|buy this domain|this domain has expired|parked free|"
    r"deployment not found|site not found|404: not found|page not found",
    re.I,
)
LOG_FIELDS = ["sample_id", "url", "final_url", "status", "words", "note"]


def scroll_to_bottom(page):
    """Scroll down in steps so sections that load or animate on scroll get rendered."""
    page.evaluate(
        """async () => {
            const sleep = ms => new Promise(r => setTimeout(r, ms));
            for (let i = 0; i < 60; i++) {
                const before = window.scrollY;
                window.scrollBy(0, window.innerHeight * 0.8);
                await sleep(250);
                if (window.scrollY === before) break;
            }
            window.scrollTo(0, 0);
        }"""
    )


def download(page, sample_id, url, out_dir):
    """Save one portfolio. Returns a row for the log."""
    row = {"sample_id": sample_id, "url": url, "final_url": "", "status": "failed", "words": 0, "note": ""}
    try:
        response = page.goto(url, wait_until="load", timeout=LOAD_TIMEOUT_MS)
        try:
            page.wait_for_load_state("networkidle", timeout=IDLE_TIMEOUT_MS)
        except PlaywrightError:
            pass  # some sites never go idle (analytics, chat widgets); what loaded is enough
        scroll_to_bottom(page)
        page.wait_for_timeout(SETTLE_MS)

        row["final_url"] = page.url
        text = page.inner_text("body")
        row["words"] = len(text.split())

        if response is not None and response.status >= 400:
            row["note"] = f"HTTP {response.status}"
        elif PARKED.search(text[:2000]) and row["words"] < 300:
            row["note"] = "looks like a parked, expired, or missing site"
        elif row["words"] < MIN_WORDS:
            row["status"] = "too_short"
            row["note"] = f"only {row['words']} words of text; check it by hand"
        else:
            html = page.content()
            # A <base> tag makes relative CSS and images load from the live site,
            # so the saved file still looks right when opened for manual rating.
            html = re.sub(r"<head([^>]*)>", lambda m: f'<head{m.group(1)}><base href="{page.url}">', html, count=1)
            (out_dir / f"{sample_id}.html").write_text(html, encoding="utf-8")
            row["status"] = "ok"
    except PlaywrightError as e:
        row["note"] = str(e).splitlines()[0][:200]
    return row


def read_log():
    if not LOG_FILE.exists():
        return {}
    with open(LOG_FILE, newline="", encoding="utf-8") as f:
        return {r["sample_id"]: r for r in csv.DictReader(f)}


def write_log(rows):
    with open(LOG_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        writer.writeheader()
        writer.writerows(rows[k] for k in sorted(rows))


def main():
    parser = argparse.ArgumentParser(description="Download real portfolios with a headless browser.")
    parser.add_argument("sample_ids", nargs="*", help="4-digit sample IDs to download (default: all in the CSV)")
    parser.add_argument("--force", action="store_true", help="overwrite portfolios that already exist")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT_DIR, help="folder to save into (default: data/portfolios)")
    args = parser.parse_args()

    with open(LINKS_FILE, newline="", encoding="utf-8") as f:
        links = {r["sample_id"]: r["portfolio_url"] for r in csv.DictReader(f)}

    ids = args.sample_ids or sorted(links)
    missing = [i for i in ids if i not in links]
    if missing:
        print(f"No link in {LINKS_FILE.name} for: {', '.join(missing)}")
    ids = [i for i in ids if i in links]

    args.out.mkdir(parents=True, exist_ok=True)
    if not args.force:
        existing = [i for i in ids if (args.out / f"{i}.html").exists()]
        if existing:
            print(f"Skipping {len(existing)} that already have a portfolio (use --force to overwrite): {', '.join(existing)}")
        ids = [i for i in ids if i not in existing]

    log = read_log()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        for n, sample_id in enumerate(ids, 1):
            page = context.new_page()
            row = download(page, sample_id, links[sample_id], args.out)
            page.close()
            log[sample_id] = row
            write_log(log)  # after every site, so a crash doesn't lose progress
            note = f" ({row['note']})" if row["note"] else ""
            print(f"[{n}/{len(ids)}] {sample_id} {row['status']:<9} {row['words']:>5} words  {row['url']}{note}")
        browser.close()

    counts = {}
    for sample_id in ids:
        counts[log[sample_id]["status"]] = counts.get(log[sample_id]["status"], 0) + 1
    print("Done:", ", ".join(f"{v} {k}" for k, v in sorted(counts.items())) or "nothing to download")
    print(f"Log: {LOG_FILE.relative_to(DATA_DIR.parent)}")


if __name__ == "__main__":
    main()
