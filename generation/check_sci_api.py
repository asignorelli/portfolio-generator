"""Check what the Pitt SCI LLM API can handle before generating portfolios.

Run this once before generate_portfolios.py. It tests three things for each model:

  1. Does it respond at all?
  2. Input limit: how long a prompt can it read before it silently drops the start?
     A code word is put at the very beginning of prompts of growing length, and the
     model is asked to repeat it. If the start got cut off, it can't.
  3. Output limit: can it write a full-length HTML page, or does it stop early?

Usage (from the repo root, with SCI_LLM_API_KEY set):
    pip install openai
    python generation/check_sci_api.py                  # all models
    python generation/check_sci_api.py --models gemma3  # just one
"""

import argparse
import os
import random
import sys
import time

from openai import OpenAI

BASE_URL = "https://ol.sci.pitt.edu/v1"
DEFAULT_MODELS = ["gemma3"]

# Prompt sizes to try, in rough tokens. A resume is ~1k tokens; few-shot examples
# with real portfolios can push a prompt past 20k.
INPUT_SIZES = [2_000, 6_000, 12_000, 24_000]
OUTPUT_TEST_MAX_TOKENS = 12_000

WORDS = ("project team data model system user design build test deploy server client "
         "feature release update review metric result growth market report").split()


def filler(n_tokens, seed):
    """Varied nonsense sentences, about n_tokens long (~0.75 words per token)."""
    rng = random.Random(seed)
    words = []
    while len(words) < n_tokens * 0.75:
        words += [rng.choice(WORDS) for _ in range(rng.randint(6, 14))] + [f"item{rng.randint(100, 999)}."]
    return " ".join(words)


def chat(client, model, prompt, max_tokens):
    start = time.time()
    r = client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0,
        max_tokens=max_tokens,
    )
    choice = r.choices[0]
    usage = r.usage
    return {
        "text": (choice.message.content or "").strip(),
        "finish": choice.finish_reason,
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "output_tokens": getattr(usage, "completion_tokens", None),
        "seconds": time.time() - start,
    }


def test_basic(client, model):
    r = chat(client, model, "Reply with exactly: OK", 10)
    print(f"  responds:     {'yes' if r['text'] else 'empty reply'} ({r['seconds']:.1f}s) -> {r['text'][:40]!r}")
    return bool(r["text"])


def test_input(client, model):
    """Largest prompt size where the code word at the start survived."""
    largest_ok = 0
    for size in INPUT_SIZES:
        code = f"ZEBRA{random.randint(1000, 9999)}"
        prompt = (
            f"The code word is {code}. Remember it.\n\n"
            f"{filler(size, seed=size)}\n\n"
            "What was the code word given at the very start of this message? Reply with only the code word."
        )
        try:
            r = chat(client, model, prompt, 20)
        except Exception as e:
            print(f"  input {size:>6,}:  error - {str(e).splitlines()[0][:120]}")
            break
        ok = code in r["text"]
        seen = f"model saw {r['prompt_tokens']:,} tokens" if r["prompt_tokens"] else "token count unknown"
        print(f"  input {size:>6,}:  {'kept start' if ok else 'START CUT OFF'} ({seen}, {r['seconds']:.0f}s)")
        if not ok:
            break
        largest_ok = size
    return largest_ok


def test_output(client, model):
    prompt = (
        "Write a complete, long, single-file HTML portfolio website for a fictional software engineer. "
        "Include a large <style> block, and sections for about, 6 detailed projects, 4 jobs with several "
        "paragraphs each, education, skills and contact. Make it at least 4000 words. "
        "Respond with only the HTML, from <!DOCTYPE html> to </html>."
    )
    try:
        r = chat(client, model, prompt, OUTPUT_TEST_MAX_TOKENS)
    except Exception as e:
        print(f"  output:       error - {str(e).splitlines()[0][:120]}")
        return None
    complete = "</html>" in r["text"].lower()
    print(
        f"  output:       {r['output_tokens'] or '?'} tokens, finish_reason={r['finish']}, "
        f"{'ends with </html>' if complete else 'NO </html> (cut off?)'} ({r['seconds']:.0f}s)"
    )
    return r["output_tokens"], complete


def main():
    parser = argparse.ArgumentParser(description="Test the Pitt SCI LLM API's limits.")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    args = parser.parse_args()

    key = os.environ.get("SCI_LLM_API_KEY")
    if not key:
        sys.exit("SCI_LLM_API_KEY is not set. Open a new Terminal window or run: source ~/.zshrc")
    client = OpenAI(api_key=key, base_url=BASE_URL, timeout=300)

    try:
        available = sorted(m.id for m in client.models.list())
        print("Models on the server:", ", ".join(available))
    except Exception as e:
        print("Couldn't list models:", str(e).splitlines()[0][:200])

    summary = []
    for model in args.models:
        print(f"\n== {model} ==")
        try:
            if not test_basic(client, model):
                continue
        except Exception as e:
            print(f"  responds:     error - {str(e).splitlines()[0][:150]}")
            continue
        largest = test_input(client, model)
        out = test_output(client, model)
        summary.append((model, largest, out))

    print("\n== Summary ==")
    for model, largest, out in summary:
        out_text = f"{out[0]} tokens, {'complete' if out[1] else 'cut off'}" if out else "error"
        print(f"{model:<10} reads up to ~{largest:,} tokens without losing the start | output test: {out_text}")


if __name__ == "__main__":
    main()
