# Evaluation

Our evaluation is split into two parts:

| Folder | What it contains |
|---|---|
| `automatic/` | Scripts that score generated portfolios against the real ones (`BERTScore_and_ROUGE.py`) |
| `manual/` | The rating rubric (`metrics.md`) and the filled-in human ratings, one file per sample |

## Automatic

Text-similarity scores between the generated and real portfolio, this uses BERTScore and ROUGE score. 

The script compares `data/portfolios/<id>.html` (real) with `<candidates folder>/<id>_output.html` (generated). It saves each sample's scores to `automatic/results/<run>/<id>_scores.txt`, where `<run>` is the folder without `output/` (e.g. `gemma3/v1`), and collects every score in one table, `automatic/results/summary.csv`.

```
pip install -r evaluation/automatic/requirements.txt
python evaluation/automatic/BERTScore_and_ROUGE.py --all --candidates output/gemma3/v1 output/gemma3/v2   # score everything
python evaluation/automatic/BERTScore_and_ROUGE.py 0010 0014 --candidates output/gemma3/v1               # specific samples
```

Without `--candidates` it scores `output/html/` (the Claude practice outputs) and saves to `automatic/results/` as before.

Add `--diff` to also print a line-by-line text diff. The first run downloads the BERTScore model (about 600 MB). If a results file has a `WARNINGS` section, read it: it usually means the real portfolio's saved HTML is missing its content.

## Manual

Our group members rate each generated portfolio from 1 to 6 on several metrics. 