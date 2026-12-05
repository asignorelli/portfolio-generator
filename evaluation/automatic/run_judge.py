"""
LLM judge for generated portfolios (Llama version).

Works with anything that speaks the OpenAI-style chat API:
  - Ollama on your/your group member's machine, or on a free Colab/Kaggle GPU (default)
  - Hosted Llama: Groq, Together, OpenRouter, your school's server, etc.

Repo layout:
    data/resumes/0001.pdf                     # resume
    data/portfolios/0001.html                 # real portfolio (or a folder data/portfolios/0001/
                                              #   with index.html, or any .html/.pdf/.md/.txt)
    output/gemma3/v1/0001_output.html         # generated portfolios (folder set by --candidates)
    evaluation/automatic/run_judge.py
    evaluation/automatic/judge_prompt.md
    evaluation/automatic/llm_judge_results/   # output lands here, one subfolder per run
                                              #   (e.g. llm_judge_results/gemma3/v1/)

Which generated portfolios to judge:
    python evaluation/automatic/run_judge.py --candidates output/gemma3/v1 output/gemma3/v2
Without --candidates it judges output/html/ (the Claude practice outputs) and saves
straight into llm_judge_results/ as before.

Setup:
    pip install openai playwright pillow pypdf
    playwright install chromium

--- Option A: Ollama (no API key) ---
    ollama pull llama3.2-vision
    OLLAMA_CONTEXT_LENGTH=32768 ollama serve      # bigger context so long HTML isn't cut off
    python evaluation/automatic/run_judge.py --only 0001 0002

--- Option B: a hosted Llama provider ---
    export LLM_API_KEY=...
    python evaluation/automatic/run_judge.py \
        --base-url <provider's OpenAI-compatible URL> \
        --model <provider's Llama vision model name> \
        --multi-image --concurrency 4

--single image (default) vs --multi-image:
    Llama 3.2 Vision only accepts ONE image per request, so by default the desktop and
    phone screenshots are stitched into one picture. Newer Llama models (Llama 4) accept
    several images; use --multi-image with those for sharper screenshots.
"""

import argparse, asyncio, base64, csv, io, json, os, re
from html.parser import HTMLParser
from pathlib import Path

from openai import AsyncOpenAI
from PIL import Image
from playwright.async_api import async_playwright
from pypdf import PdfReader

DEFAULT_BASE_URL = "http://localhost:11434/v1"   # Ollama
DEFAULT_MODEL = "llama3.2-vision"
DESKTOP = (1440, 900)
PHONE = (390, 844)
MAX_SCREENS = 3          # how many screen-heights of each page to include
METRICS = ["visual_fit", "hireability", "resume_fidelity",
           "portfolio_fidelity", "natural_language", "factual_accuracy"]

HERE = Path(__file__).resolve().parent
SYSTEM_PROMPT = (HERE / "judge_prompt.md").read_text(encoding="utf-8")

REPO = HERE.parents[1]                           # evaluation/automatic/ -> repo root
RESUMES = REPO / "data" / "resumes"
REAL_PORTFOLIOS = REPO / "data" / "portfolios"
DEFAULT_CANDIDATES = "output/html"
DEFAULT_OUT = HERE / "llm_judge_results"


# ---------- reading files as text ----------

class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.chunks, self._skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self._skip += 1
        if tag == "a":
            href = dict(attrs).get("href")
            if href and not href.startswith("#"):
                self.chunks.append(f"[link: {href}]")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip and data.strip():
            self.chunks.append(data.strip())


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    return "\n".join(p.chunks)


def file_to_text(path: Path) -> str:
    if path.suffix == ".pdf":
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    raw = path.read_text(errors="ignore")
    return html_to_text(raw) if path.suffix in (".html", ".htm") else raw


def find_real_portfolio(pair: str):
    """data/portfolios/<pair>.html, or a folder data/portfolios/<pair>/ holding the site."""
    for ext in (".html", ".htm", ".pdf", ".md", ".txt"):
        single_file = REAL_PORTFOLIOS / f"{pair}{ext}"
        if single_file.is_file():
            return single_file
    folder = REAL_PORTFOLIOS / pair
    if not folder.is_dir():
        return None
    if (folder / "index.html").exists():
        return folder / "index.html"
    for ext in (".html", ".htm", ".pdf", ".md", ".txt"):
        hits = sorted(folder.rglob(f"*{ext}"))
        if hits:
            return hits[0]
    return None


def find_inputs(pair: str, generated_dir: Path):
    return {
        "generated": generated_dir / f"{pair}_output.html",
        "resume": RESUMES / f"{pair}.pdf",
        "real": find_real_portfolio(pair),
    }


def run_name(candidates: str) -> str:
    """output/gemma3/v1 -> gemma3/v1; output/html -> html."""
    return Path(candidates).as_posix().strip("/").removeprefix("output/")


# ---------- screenshots ----------

async def full_page(browser, html_path: Path, size) -> Image.Image:
    w, h = size
    page = await browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
    await page.goto(html_path.resolve().as_uri(), wait_until="networkidle")
    await page.wait_for_timeout(500)
    png = await page.screenshot(full_page=True)
    await page.close()
    img = Image.open(io.BytesIO(png)).convert("RGB")
    return img.crop((0, 0, w, min(img.height, h * MAX_SCREENS)))


def tiles(img: Image.Image, h: int):
    return [img.crop((0, t, img.width, min(t + h, img.height))) for t in range(0, img.height, h)]


def stitch(desktop: Image.Image, phone: Image.Image, height=1120) -> Image.Image:
    """Desktop on the left, phone on the right, both scaled to the same height."""
    d = desktop.resize((max(1, desktop.width * height // desktop.height), height))
    p = phone.resize((max(1, phone.width * height // phone.height), height))
    out = Image.new("RGB", (d.width + 20 + p.width, height), "white")
    out.paste(d, (0, 0))
    out.paste(p, (d.width + 20, 0))
    return out


def image_part(img: Image.Image):
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    data = base64.standard_b64encode(buf.getvalue()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{data}"}}


def text_part(s: str):
    return {"type": "text", "text": s}


# ---------- judging ----------

def parse_json(text: str):
    text = re.sub(r"```(?:json)?", "", text).strip()
    return json.loads(text[text.find("{"): text.rfind("}") + 1])


async def judge_one(client, args, browser, pair: str, generated_dir: Path, sem):
    inp = find_inputs(pair, generated_dir)
    for k in ("generated", "resume"):
        if not inp[k].exists():
            print(f"[{pair}] skipped: missing {inp[k]}")
            return None

    gen_html = inp["generated"].read_text(errors="ignore")
    real_text = file_to_text(inp["real"]) if inp["real"] else "(not provided)"

    desk = await full_page(browser, inp["generated"], DESKTOP)
    phone = await full_page(browser, inp["generated"], PHONE)

    if args.multi_image:
        images = [image_part(t) for t in tiles(desk, DESKTOP[1])] + \
                 [image_part(t) for t in tiles(phone, PHONE[1])]
        img_note = (f"The images are screenshots of the GENERATED portfolio: first "
                    f"{len(tiles(desk, DESKTOP[1]))} at desktop width, then "
                    f"{len(tiles(phone, PHONE[1]))} at phone width, top to bottom.")
    else:
        images = [image_part(stitch(desk, phone))]
        img_note = ("The image shows the GENERATED portfolio: desktop width on the left, "
                    "phone width on the right, each showing the top of the page.")

    content = [
        text_part(img_note),
        *images,
        text_part("=== RESUME ===\n" + file_to_text(inp["resume"])),
        text_part("=== REAL PORTFOLIO (text) ===\n" + real_text),
        text_part("=== GENERATED PORTFOLIO HTML SOURCE ===\n" + gen_html),
        text_part("Grade the generated portfolio. Return only the JSON."),
    ]
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content}]

    async with sem:
        for attempt in range(4):
            try:
                resp = await client.chat.completions.create(
                    model=args.model, messages=messages, temperature=0, max_tokens=4000)
                result = parse_json(resp.choices[0].message.content)
                print(f"[{pair}] done")
                return pair, result
            except Exception as e:
                wait = 15 * (attempt + 1)
                print(f"[{pair}] attempt {attempt + 1} failed ({e}); retrying in {wait}s")
                await asyncio.sleep(wait)
    print(f"[{pair}] gave up")
    return None


# ---------- output ----------

def write_metrics_file(out_dir: Path, pair: str, r: dict, rater: str):
    notes = [f"Field: {r.get('field', '')}", ""]
    for m in METRICS:
        notes.append(f"{m}: {r[m].get('notes', '')}")
    fabs = r["factual_accuracy"].get("made_up_facts", [])
    notes += ["", "Made-up facts:"] + ([f"- {f}" for f in fabs] or ["- none found"])
    missing = r["resume_fidelity"].get("missing_from_resume", [])
    if missing:
        notes += ["", "Missing from resume:"] + [f"- {x}" for x in missing]

    body = f"PAIR: {pair}\nRATER: {rater}\n\n"
    body += "\n".join(f"{m} (1-6): {r[m]['score']}" for m in METRICS)
    body += "\n\nNOTES:\n" + "\n".join(notes) + "\n"
    (out_dir / f"{pair}_metrics.txt").write_text(body, encoding="utf-8")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--multi-image", action="store_true",
                    help="send separate screenshots (only for models that accept several images)")
    ap.add_argument("--concurrency", type=int, default=1,
                    help="parallel requests; keep 1 for local Ollama")
    ap.add_argument("--candidates", nargs="+", default=[DEFAULT_CANDIDATES],
                    help=f"folder(s) of generated portfolios, relative to the repo (default: {DEFAULT_CANDIDATES})")
    ap.add_argument("--out", default=str(DEFAULT_OUT),
                    help="results folder; each --candidates folder gets its own subfolder (except output/html)")
    ap.add_argument("--rater", default=None)
    ap.add_argument("--only", nargs="*", help="pair numbers to run, e.g. 0001 0002")
    args = ap.parse_args()
    rater = args.rater or f"llm-judge ({args.model})"

    # Ollama ignores the key; hosted providers read it from LLM_API_KEY
    client = AsyncOpenAI(base_url=args.base_url,
                         api_key=os.environ.get("LLM_API_KEY", "ollama"),
                         timeout=600)
    sem = asyncio.Semaphore(args.concurrency)

    for candidates in args.candidates:
        generated_dir = REPO / candidates
        if not generated_dir.is_dir():
            print(f"Skipping {candidates}: no such folder")
            continue
        run = run_name(candidates)
        out_dir = Path(args.out) if run == "html" else Path(args.out) / run
        out_dir.mkdir(parents=True, exist_ok=True)

        # every generated portfolio in the folder that has a resume
        pairs = sorted(p.name.removesuffix("_output.html") for p in generated_dir.glob("*_output.html"))
        pairs = [p for p in pairs if (RESUMES / f"{p}.pdf").exists()]
        if args.only:
            pairs = [p for p in pairs if p in args.only]
        pairs = [p for p in pairs if not (out_dir / f"{p}_metrics.txt").exists()]
        no_real = [p for p in pairs if not find_real_portfolio(p)]
        if no_real:
            print(f"Warning: no real portfolio found for {', '.join(no_real)}; portfolio_fidelity will be guessed")
        print(f"== {candidates}: judging {len(pairs)} portfolios -> {out_dir} ==")

        async with async_playwright() as pw:
            browser = await pw.chromium.launch()
            results = await asyncio.gather(
                *(judge_one(client, args, browser, p, generated_dir, sem) for p in pairs))
            await browser.close()

        rows = []
        for res in results:
            if not res:
                continue
            pair, r = res
            write_metrics_file(out_dir, pair, r, rater)
            (out_dir / f"{pair}_raw.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
            rows.append({"pair": pair, **{m: r[m]["score"] for m in METRICS}})

        if rows:
            csv_path = out_dir / "summary.csv"
            new = not csv_path.exists()
            with csv_path.open("a", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["pair"] + METRICS)
                if new:
                    w.writeheader()
                w.writerows(rows)
        print(f"Finished {len(rows)}/{len(pairs)}. Results in {out_dir}/")


if __name__ == "__main__":
    asyncio.run(main())