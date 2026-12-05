"""Find the personal portfolio link in each resume PDF.

Only keeps links that are almost certainly the person's own portfolio, so it
skips resumes rather than guess. A link counts if any of these is true:

  1. labeled   - the clickable text says "portfolio" (e.g. a "Portfolio" button)
  2. url       - the URL itself contains "portfolio"
  3. name      - it's a homepage link (no path) and the domain contains part of
                 the person's name (e.g. janedoe.dev for Jane Doe). If there are
                 several, the shortest domain wins, so janedoe.dev beats
                 blog.janedoe.dev or chat.janedoe.dev. Links labeled like a demo
                 ("Live", "Demo", "Preview") don't count

Project demos, company sites, GitHub, LinkedIn, etc. are ignored.

Usage (from the repo root):
    pip install pymupdf
    python data/extract_portfolio_links.py

Writes data/portfolio_links.csv with: sample_id, portfolio_url, reason.

Links the rules can't find can be added by hand to data/portfolio_links_manual.csv
(same columns, reason "manual"). They're merged in every run and win over found links.
"""

import csv
import re
from pathlib import Path
from urllib.parse import urlparse

import pymupdf

DATA_DIR = Path(__file__).resolve().parent
RESUME_DIR = DATA_DIR / "resumes"
OUT_FILE = DATA_DIR / "portfolio_links.csv"
MANUAL_FILE = DATA_DIR / "portfolio_links_manual.csv"

# Sites that are never a personal portfolio, even if they appear in the header.
NOT_PORTFOLIO = re.compile(
    r"linkedin|github\.com|gitlab|mailto:|tel:|google\.|hackerrank|leetcode|codechef|"
    r"codeforces|credly|coursera|udemy|kaggle|devpost|medium\.com|dev\.to|youtube|youtu\.be|"
    r"twitter|x\.com|instagram|facebook|canva\.com|linktr\.ee|npmjs|huggingface|1drv\.ms|bit\.ly",
    re.I,
)
PORTFOLIO_WORD = re.compile(r"portf?olio|portafolio", re.I)
# Labels that mean "project demo", not "my site".
DEMO_LABEL = re.compile(r"\b(live|demo|preview|view|try)\b", re.I)
# App hosts used for project demos, never for a portfolio homepage.
DEMO_HOSTS = re.compile(r"streamlit\.app|hf\.space|replit\.app|glitch\.me", re.I)

# Domain endings to drop before checking for the person's name.
HOST_SUFFIXES = ("vercel.app", "netlify.app", "github.io", "pages.dev", "herokuapp.com", "onrender.com")


def normalize(url):
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


def person_name_tokens(page):
    """Guess the person's name as the largest text on page 1, split into lowercase words."""
    biggest, name = 0, ""
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                text = span["text"].strip()
                if len(text) >= 3 and span["size"] > biggest:
                    biggest, name = span["size"], text
    return [t for t in re.findall(r"[a-z]+", name.lower()) if len(t) >= 3]


def domain_has_name(url, name_tokens):
    host = urlparse(url).netloc.lower().removeprefix("www.")
    for suffix in HOST_SUFFIXES:
        host = host.removesuffix("." + suffix)
    host = re.sub(r"[^a-z]", "", host.rsplit(".", 1)[0] if "." in host else host)
    # "yeab.works" for Yeabsira counts too: a short domain can be the start of the name.
    return any(token in host or (len(host) >= 4 and token.startswith(host)) for token in name_tokens)


def find_portfolio(pdf_path):
    """Return (url, reason) for the most certain portfolio link, or (None, None)."""
    doc = pymupdf.open(pdf_path)
    if not doc.page_count:
        return None, None
    name_tokens = person_name_tokens(doc[0])

    found = {}  # reason -> list of urls, in the order they appear
    for page in doc:
        for link in page.get_links():
            url = link.get("uri")
            if not url or NOT_PORTFOLIO.search(url):
                continue
            url = normalize(url)
            label = page.get_textbox(link["from"])

            if PORTFOLIO_WORD.search(label):
                reason = "labeled"
            elif PORTFOLIO_WORD.search(url):
                reason = "url"
            elif (
                urlparse(url).path in ("", "/")
                and domain_has_name(url, name_tokens)
                and not DEMO_LABEL.search(label)
                and not DEMO_HOSTS.search(url)
            ):
                reason = "name"
            else:
                continue
            found.setdefault(reason, []).append(url)

    if "labeled" in found:
        return found["labeled"][0], "labeled"
    if "url" in found:
        return found["url"][0], "url"
    if "name" in found:
        shortest = min(found["name"], key=lambda u: len(urlparse(u).netloc.lower().removeprefix("www.")))
        return shortest, "name"
    return None, None


def main():
    found = {}
    for pdf in sorted(RESUME_DIR.glob("*.pdf")):
        url, reason = find_portfolio(pdf)
        if url:
            found[pdf.stem] = {"sample_id": pdf.stem, "portfolio_url": url, "reason": reason}
    if MANUAL_FILE.exists():
        with open(MANUAL_FILE, newline="") as f:
            for r in csv.DictReader(f):
                found[r["sample_id"]] = {"sample_id": r["sample_id"], "portfolio_url": r["portfolio_url"], "reason": "manual"}
    rows = [found[k] for k in sorted(found)]

    with open(OUT_FILE, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["sample_id", "portfolio_url", "reason"])
        writer.writeheader()
        writer.writerows(rows)

    total = len(list(RESUME_DIR.glob("*.pdf")))
    print(f"Found a portfolio link in {len(rows)} of {total} resumes -> {OUT_FILE.relative_to(DATA_DIR.parent)}")


if __name__ == "__main__":
    main()
