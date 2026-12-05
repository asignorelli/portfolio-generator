"""Generate portfolios with the Pitt SCI open-source models.

For each resume, model and prompt, this builds the prompt, sends it to the SCI API,
cleans up the reply, and saves the HTML.

  Prompts:   v1 = zero-shot (prompt_v1.md)
             v2 = few-shot  (prompt_v2.md + resumes 0001-0004 and their real portfolios as examples)
  Resumes:   the test set in data/test_ids.txt, skipping any whose real portfolio in
             data/portfolios/ is missing or has under 50 words (nothing to score against). The few-shot examples (0001-0004) are
             never in the test set, since they'd be graded on their own answers.
  Saves:     output/<model>/<prompt>/<id>_output.html
  Log:       generation/generation_log.csv (tokens, time, and whether each output finished)

Resume text is pulled from the PDF, along with the URLs behind its clickable links.
The person's portfolio URL is removed, so the model can't just point at the answer;
it should write a placeholder instead, as the prompt asks.

Usage (from the repo root, with SCI_LLM_API_KEY set):
    pip install openai pymupdf beautifulsoup4
    python generation/generate_portfolios.py                          # everything
    python generation/generate_portfolios.py --models gemma3 --prompts v1 --ids 0010 0014
    python generation/generate_portfolios.py --dry-run --ids 0010     # print the prompt, don't call the API

Outputs that already exist are skipped, so you can stop it and start it again.
Use --force to regenerate them.
"""

import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path

import pymupdf
from bs4 import BeautifulSoup
from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[1]
RESUME_DIR = REPO_ROOT / "data" / "resumes"
PORTFOLIO_DIR = REPO_ROOT / "data" / "portfolios"
LINKS_FILE = REPO_ROOT / "data" / "portfolio_links.csv"
TEST_IDS_FILE = REPO_ROOT / "data" / "test_ids.txt"
OUTPUT_DIR = REPO_ROOT / "output"
LOG_FILE = REPO_ROOT / "generation" / "generation_log.csv"
PROMPT_FILES = {"v1": REPO_ROOT / "prompt_v1.md", "v2": REPO_ROOT / "prompt_v2.md"}

BASE_URL = "https://ol.sci.pitt.edu/v1"
DEFAULT_MODELS = ["gemma3"]

FEW_SHOT_IDS = ["0001", "0002", "0003", "0004"]
MIN_PORTFOLIO_WORDS = 50   # same cutoff the scoring script warns at
EXAMPLE_PORTFOLIO_MAX_TOKENS = 2_500   # each example portfolio's text is cut to about this
CHARS_PER_TOKEN = 4                    # rough rule of thumb for English text

TEMPERATURE = 0          # same setting for every run, so results can be reproduced
MAX_OUTPUT_TOKENS = 16_000
# Replies are streamed, so text keeps arriving while the page is written. Without
# streaming the connection sits silent for a minute or more, and the Pitt VPN drops it.
STALL_TIMEOUT = 120      # give up if no new text arrives for this many seconds
MAX_SECONDS = 15 * 60    # give up on one portfolio after this long (normal is 1-3 minutes)
RETRY_WAITS = [10, 30, 60, 120]

LOG_FIELDS = ["sample_id", "model", "prompt", "status", "prompt_tokens", "output_tokens",
              "finish_reason", "seconds", "note"]


# ---------- prompt building ----------

def load_instructions(version):
    """The prompt text from prompt_v1.md / prompt_v2.md."""
    text = PROMPT_FILES[version].read_text(encoding="utf-8")
    block = re.search(r"```\n(.*?)\n```", text, re.S)  # v1 keeps the prompt in a code block
    return (block.group(1) if block else text).strip()


def load_portfolio_urls():
    if not LINKS_FILE.exists():
        return {}
    with open(LINKS_FILE, newline="", encoding="utf-8") as f:
        return {r["sample_id"]: r["portfolio_url"] for r in csv.DictReader(f)}


def remove_url(text, url):
    """Remove a URL from text, with or without https:// and www."""
    host_and_path = re.sub(r"^https?://(www\.)?", "", url).rstrip("/")
    pattern = r"(https?://)?(www\.)?" + re.escape(host_and_path) + r"/?"
    return re.sub(pattern, "[portfolio link removed]", text, flags=re.I)


def resume_text(sample_id, portfolio_url=None):
    """Plain text of a resume PDF, plus the URLs behind its clickable links."""
    doc = pymupdf.open(RESUME_DIR / f"{sample_id}.pdf")
    text = "\n".join(page.get_text() for page in doc).strip()

    links = []
    for page in doc:
        for link in page.get_links():
            uri = link.get("uri", "")
            if uri.startswith(("http", "mailto:")) and uri not in links:
                links.append(uri)
    if portfolio_url:
        key = re.sub(r"^https?://(www\.)?", "", portfolio_url).rstrip("/").lower()
        links = [u for u in links if key not in u.lower()]
    if links:
        text += "\n\nLinks in the resume:\n" + "\n".join(links)

    if portfolio_url:
        text = remove_url(text, portfolio_url)
    return text


def portfolio_text(sample_id, max_tokens):
    """Visible text of a real portfolio, one block per line, cut to about max_tokens."""
    html = (PORTFOLIO_DIR / f"{sample_id}.html").read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "noscript", "svg", "template"]):
        tag.extract()
    lines, used = [], 0
    for line in soup.get_text("\n").splitlines():
        line = " ".join(line.split())
        if not line:
            continue
        if used + len(line) > max_tokens * CHARS_PER_TOKEN:
            lines.append("[... rest of portfolio cut for length ...]")
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


def build_prompt(version, sample_id, portfolio_urls):
    instructions = load_instructions(version)
    parts = [instructions]

    if version == "v2":
        parts.append(
            "Below are example resumes paired with the text of that person's real portfolio website, "
            "for reference. Only the visible text of each portfolio is shown, not its HTML or design."
        )
        for n, ex_id in enumerate(FEW_SHOT_IDS, 1):
            parts.append(
                f"=== EXAMPLE {n} RESUME ===\n{resume_text(ex_id, portfolio_urls.get(ex_id))}\n\n"
                f"=== EXAMPLE {n} PORTFOLIO TEXT ===\n{portfolio_text(ex_id, EXAMPLE_PORTFOLIO_MAX_TOKENS)}"
            )
        parts.append("Now create the portfolio website for this resume:")

    parts.append(f"=== RESUME ===\n{resume_text(sample_id, portfolio_urls.get(sample_id))}")
    return "\n\n".join(parts)


# ---------- calling the model ----------

def clean_html(reply):
    """Keep only the HTML: drop thinking blocks, ``` fences, and chatter before/after."""
    reply = re.sub(r"<think>.*?</think>", "", reply, flags=re.S | re.I)
    start = re.search(r"<!doctype html|<html", reply, re.I)
    if start:
        reply = reply[start.start():]
    end = list(re.finditer(r"</html\s*>", reply, re.I))
    if end:
        reply = reply[: end[-1].end()]
    return reply.strip() + "\n"


def generate_once(client, model, prompt):
    """Stream one reply. Returns (text, finish_reason, prompt_tokens, output_tokens)."""
    stream = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=TEMPERATURE,
        max_tokens=MAX_OUTPUT_TOKENS,
        stream=True,
        stream_options={"include_usage": True},
    )
    start, parts, finish, usage = time.time(), [], None, None
    for chunk in stream:
        if chunk.usage:
            usage = chunk.usage
        if chunk.choices:
            parts.append(chunk.choices[0].delta.content or "")
            finish = chunk.choices[0].finish_reason or finish
        if time.time() - start > MAX_SECONDS:
            stream.close()
            raise RuntimeError(f"still writing after {MAX_SECONDS // 60} minutes; stopped (model may be looping)")
    return (
        "".join(parts),
        finish,
        getattr(usage, "prompt_tokens", ""),
        getattr(usage, "completion_tokens", ""),
    )


def generate(client, model, prompt):
    last_error = None
    for wait in [0] + RETRY_WAITS:
        if wait:
            print(f"    retrying in {wait}s ({last_error})")
            time.sleep(wait)
        try:
            start = time.time()
            result = generate_once(client, model, prompt)
            return result, time.time() - start
        except Exception as e:
            last_error = str(e).splitlines()[0][:150]
    raise RuntimeError(f"gave up after {len(RETRY_WAITS) + 1} tries: {last_error}")


# ---------- log ----------

def read_log():
    if not LOG_FILE.exists():
        return {}
    with open(LOG_FILE, newline="", encoding="utf-8") as f:
        return {(r["sample_id"], r["model"], r["prompt"]): r for r in csv.DictReader(f)}


def write_log(log):
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=LOG_FIELDS)
        writer.writeheader()
        writer.writerows(log[k] for k in sorted(log))


# ---------- main ----------

def portfolio_words(sample_id):
    path = PORTFOLIO_DIR / f"{sample_id}.html"
    if not path.exists():
        return 0
    return len(portfolio_text(sample_id, max_tokens=10**9).split())


def default_ids():
    test_ids = sorted(set(TEST_IDS_FILE.read_text().split()) - set(FEW_SHOT_IDS))
    usable = [i for i in test_ids if portfolio_words(i) >= MIN_PORTFOLIO_WORDS]
    skipped = [i for i in test_ids if i not in usable]
    if skipped:
        print(f"Skipping {len(skipped)} test resumes whose real portfolio is missing or under "
              f"{MIN_PORTFOLIO_WORDS} words: {', '.join(skipped)}")
    return usable


def main():
    parser = argparse.ArgumentParser(description="Generate portfolios with the Pitt SCI LLMs.")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    parser.add_argument("--prompts", nargs="+", default=["v1", "v2"], choices=["v1", "v2"])
    parser.add_argument("--ids", nargs="+", help="sample IDs (default: data/test_ids.txt, where a real portfolio exists)")
    parser.add_argument("--force", action="store_true", help="regenerate outputs that already exist")
    parser.add_argument("--dry-run", action="store_true", help="print the prompts and their size, don't call the API")
    args = parser.parse_args()

    ids = args.ids or default_ids()
    used_as_examples = [i for i in ids if i in FEW_SHOT_IDS]
    if used_as_examples and "v2" in args.prompts:
        print(f"Warning: {', '.join(used_as_examples)} are few-shot examples; their v2 outputs aren't a fair test.")
    portfolio_urls = load_portfolio_urls()

    if args.dry_run:
        for version in args.prompts:
            for sample_id in ids:
                prompt = build_prompt(version, sample_id, portfolio_urls)
                print(f"\n{'=' * 70}\n{version} / {sample_id}: ~{len(prompt) // CHARS_PER_TOKEN:,} tokens\n{'=' * 70}")
                print(prompt)
        return

    key = os.environ.get("SCI_LLM_API_KEY")
    if not key:
        sys.exit("SCI_LLM_API_KEY is not set. Open a new Terminal window or run: source ~/.zshrc")
    # max_retries=0: generate() does its own retries, and prints them, instead of the library retrying silently
    client = OpenAI(api_key=key, base_url=BASE_URL, timeout=STALL_TIMEOUT, max_retries=0)

    jobs = [(m, v, i) for m in args.models for v in args.prompts for i in ids]
    log = read_log()
    print(f"{len(ids)} resumes x {len(args.models)} models x {len(args.prompts)} prompts = {len(jobs)} portfolios")

    for n, (model, version, sample_id) in enumerate(jobs, 1):
        out_path = OUTPUT_DIR / model / version / f"{sample_id}_output.html"
        if out_path.exists() and not args.force:
            continue
        prefix = f"[{n}/{len(jobs)}] {model} {version} {sample_id}"
        row = {"sample_id": sample_id, "model": model, "prompt": version, "status": "failed",
               "prompt_tokens": "", "output_tokens": "", "finish_reason": "", "seconds": "", "note": ""}
        try:
            (text, finish, prompt_tokens, output_tokens), seconds = generate(
                client, model, build_prompt(version, sample_id, portfolio_urls))
            html = clean_html(text)
            complete = "</html>" in html.lower()
            row.update(
                prompt_tokens=prompt_tokens,
                output_tokens=output_tokens,
                finish_reason=finish,
                seconds=f"{seconds:.0f}",
                status="ok" if complete else "incomplete",
                note="" if complete else "no </html>: cut off or not HTML; check by hand",
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(html, encoding="utf-8")
            print(f"{prefix}: {row['status']}, {row['output_tokens']} tokens, {seconds:.0f}s")
        except Exception as e:
            row["note"] = str(e)[:200]
            print(f"{prefix}: FAILED {row['note']}")
        log[(sample_id, model, version)] = row
        write_log(log)  # after every portfolio, so progress survives a crash

    statuses = [log[(i, m, v)]["status"] for m, v, i in jobs if (i, m, v) in log]
    print("Done:", {s: statuses.count(s) for s in sorted(set(statuses))})
    print(f"Log: {LOG_FILE.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
