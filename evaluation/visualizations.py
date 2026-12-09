"""
Visualizations for the portfolio evaluation results.
"""

from pathlib import Path
import re

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns


EVALUATION_DIR = Path(__file__).resolve().parent
AUTOMATIC_DIR = EVALUATION_DIR / "automatic"
MANUAL_DIR = EVALUATION_DIR / "manual"
LLM_DIR = AUTOMATIC_DIR / "llm_judge_results"
OUTPUT_DIR = EVALUATION_DIR / "plots"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

CATEGORIES = [
    "visual_fit",
    "hireability",
    "resume_fidelity",
    "portfolio_fidelity",
    "natural_language",
    "factual_accuracy",
]

AUTOMATIC_METRICS = [
    "rouge1_f1",
    "rouge2_f1",
    "rougeL_f1",
    "bertscore_precision",
    "bertscore_recall",
    "bertscore_f1",
]


def parse_summary_csv(file_path):
    """Read an evaluation summary CSV."""
    df = pd.read_csv(Path(file_path))
    return df


summary_file = AUTOMATIC_DIR / "results" / "summary.csv"
df = parse_summary_csv(summary_file)
df_v1 = df[df["run"] == "gemma3/v1"].copy()
df_v2 = df[df["run"] == "gemma3/v2"].copy()


def plot_v1_vs_v2(df_v1, df_v2):
    """Plot v1 and v2 automatic-metric distributions."""
    for metric in AUTOMATIC_METRICS:
        if metric not in df_v1.columns or metric not in df_v2.columns:
            continue

        fig, ax = plt.subplots(figsize=(12, 6))
        sns.histplot(
            pd.to_numeric(df_v1[metric], errors="coerce").dropna(),
            color="blue",
            label="v1",
            kde=True,
            stat="density",
            linewidth=0,
            ax=ax,
        )
        sns.histplot(
            pd.to_numeric(df_v2[metric], errors="coerce").dropna(),
            color="orange",
            label="v2",
            kde=True,
            stat="density",
            linewidth=0,
            ax=ax,
        )
        ax.set_title(f"Comparison of {metric} between v1 and v2")
        ax.set_xlabel(metric)
        ax.set_ylabel("Density")
        ax.legend()
        ax.grid()
        fig.tight_layout()
        fig.savefig(OUTPUT_DIR / f"automatic_{metric}_v1_vs_v2.png", dpi=150)
        plt.close(fig)


def parse_initial_proposal_scores():
    """Parse automatic scores for initial proposals 0001-0008."""
    patterns = {
        "rouge1_f1": r"rouge1:\s*precision=[0-9.]+\s+recall=[0-9.]+\s+f1=([0-9.]+)",
        "rouge2_f1": r"rouge2:\s*precision=[0-9.]+\s+recall=[0-9.]+\s+f1=([0-9.]+)",
        "rougeL_f1": r"rougeL:\s*precision=[0-9.]+\s+recall=[0-9.]+\s+f1=([0-9.]+)",
        "bertscore_precision": r"bertscore:\s*precision=([0-9.]+)",
        "bertscore_recall": r"bertscore:\s*precision=[0-9.]+\s+recall=([0-9.]+)",
        "bertscore_f1": r"bertscore:\s*precision=[0-9.]+\s+recall=[0-9.]+\s+f1=([0-9.]+)",
    }
    proposal_scores = []

    for proposal_number in range(1, 9):
        proposal_id = f"{proposal_number:04d}"
        proposal_file = AUTOMATIC_DIR / "results" / f"{proposal_id}_scores.txt"
        if not proposal_file.exists():
            continue

        text = proposal_file.read_text(encoding="utf-8")
        row = {"proposal": proposal_id}
        for column_name, pattern in patterns.items():
            match = re.search(pattern, text, re.IGNORECASE)
            row[column_name] = float(match.group(1)) if match else None
        proposal_scores.append(row)

    return pd.DataFrame(proposal_scores)


df_proposals = parse_initial_proposal_scores()


def plot_bert_rouge_difference(df_proposals, df_v1, df_v2):
    """Plot mean BERT and ROUGE scores for initial and final proposals."""
    rows = []
    if not df_proposals.empty:
        rows.append({
            "proposal": "Initial (0001-0008)",
            "bert_score": pd.to_numeric(df_proposals["bertscore_f1"], errors="coerce").mean(),
            "rouge_score": pd.to_numeric(
                df_proposals[["rouge1_f1", "rouge2_f1", "rougeL_f1"]].mean(axis=1),
                errors="coerce",
            ).mean(),
        })

    for label, frame in (("Final v1", df_v1), ("Final v2", df_v2)):
        if frame is None or frame.empty:
            continue
        rows.append({
            "proposal": label,
            "bert_score": pd.to_numeric(frame["bertscore_f1"], errors="coerce").mean(),
            "rouge_score": pd.to_numeric(
                frame[["rouge1_f1", "rouge2_f1", "rougeL_f1"]].mean(axis=1),
                errors="coerce",
            ).mean(),
        })

    df_combined = pd.DataFrame(rows)
    if df_combined.empty:
        return

    fig, ax = plt.subplots(figsize=(12, 6))
    sns.lineplot(
        data=df_combined,
        x="proposal",
        y="bert_score",
        marker="o",
        label="BERT Score",
        ax=ax,
    )
    sns.lineplot(
        data=df_combined,
        x="proposal",
        y="rouge_score",
        marker="o",
        label="ROUGE Score",
        ax=ax,
    )
    ax.set_title("BERT and ROUGE Scores: Initial vs Final Proposals")
    ax.set_xlabel("Proposal")
    ax.set_ylabel("Mean score")
    ax.tick_params(axis="x", rotation=45)
    ax.legend()
    ax.grid()
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "bert_rouge_initial_vs_final.png", dpi=150)
    plt.close(fig)


def parse_manual_evaluation_difference():
    """Parse human ratings from all manual metric files."""
    manual_scores = []
    for manual_file in sorted(MANUAL_DIR.glob("*_metrics.txt")):
        text = manual_file.read_text(encoding="utf-8")
        pair_match = re.search(r"^PAIR:\s*(\S+)", text, re.MULTILINE)
        if not pair_match:
            continue

        scores = {"proposal": pair_match.group(1)}
        for category in CATEGORIES:
            match = re.search(
                rf"^{re.escape(category)}\s*\([^)]*\):\s*([0-9]+(?:\.[0-9]+)?)",
                text,
                re.MULTILINE,
            )
            scores[category] = float(match.group(1)) if match else None
        manual_scores.append(scores)

    df_manual = pd.DataFrame(manual_scores)
    if not df_manual.empty:
        df_manual[CATEGORIES] = df_manual[CATEGORIES].apply(
            pd.to_numeric,
            errors="coerce",
        )
        df_manual["average_score"] = df_manual[CATEGORIES].mean(axis=1)
    return df_manual


df_manual = parse_manual_evaluation_difference()


def plot_manual_evaluation_difference(df_manual):
    """Plot average human evaluation scores by proposal."""
    if df_manual is None or df_manual.empty:
        return

    fig, ax = plt.subplots(figsize=(12, 6))
    sns.lineplot(
        data=df_manual,
        x="proposal",
        y="average_score",
        marker="o",
        ax=ax,
    )
    ax.set_title("Average Human Evaluation Scores Across Proposals")
    ax.set_xlabel("Proposal")
    ax.set_ylabel("Average score")
    ax.tick_params(axis="x", rotation=45)
    ax.grid()
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "manual_average_scores.png", dpi=150)
    plt.close(fig)


def parse_llm_as_judge_v1(file_path):
    """Parse LLM-judge v1 summary or metric files."""
    return parse_judge_summary(file_path)


def parse_llm_as_judge_v2(file_path):
    """Parse LLM-judge v2 summary or metric files."""
    return parse_judge_summary(file_path)


def parse_judge_summary(file_path):
    path = Path(file_path)
    if path.is_dir():
        frames = []
        for metric_file in sorted(path.glob("*_metrics.txt")):
            frame = parse_metric_text(metric_file)
            if not frame.empty:
                frames.append(frame)
        df_result = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    elif path.suffix.lower() == ".csv":
        df_result = pd.read_csv(path)
        if "pair" in df_result.columns:
            df_result = df_result.rename(columns={"pair": "proposal"})
    else:
        frame = parse_metric_text(path)
        df_result = frame

    if not df_result.empty:
        for category in CATEGORIES:
            if category in df_result.columns:
                df_result[category] = pd.to_numeric(
                    df_result[category],
                    errors="coerce",
                )
        if "proposal" not in df_result.columns and "pair" in df_result.columns:
            df_result = df_result.rename(columns={"pair": "proposal"})
        present_categories = [category for category in CATEGORIES if category in df_result.columns]
        if present_categories:
            df_result["average_score"] = df_result[present_categories].mean(axis=1)
    return df_result


def parse_metric_text(metric_file):
    text = Path(metric_file).read_text(encoding="utf-8")
    pair_match = re.search(r"^PAIR:\s*(\S+)", text, re.MULTILINE)
    if not pair_match:
        return pd.DataFrame()

    row = {"proposal": pair_match.group(1)}
    for category in CATEGORIES:
        match = re.search(
            rf"^{re.escape(category)}\s*\([^)]*\):\s*([0-9]+(?:\.[0-9]+)?)",
            text,
            re.MULTILINE,
        )
        row[category] = float(match.group(1)) if match else None
    return pd.DataFrame([row])


def plot_llm_vs_human_evaluation(df_llm_v1, df_llm_v2, df_manual):
    """Plot LLM judge v1/v2 and human averages across proposals."""
    if df_manual is None or df_manual.empty:
        return

    frames = []
    if df_llm_v1 is not None and not df_llm_v1.empty:
        frames.append(df_llm_v1.assign(evaluator="LLM v1"))
    if df_llm_v2 is not None and not df_llm_v2.empty:
        frames.append(df_llm_v2.assign(evaluator="LLM v2"))
    frames.append(df_manual.assign(evaluator="Human Evaluation"))

    if not frames:
        return
    df_combined = pd.concat(frames, ignore_index=True, sort=False)
    df_combined["proposal"] = (
        df_combined["proposal"].astype(str).str.strip().str.zfill(4)
    )
    initial_human_scores = (
        df_combined["evaluator"].eq("Human Evaluation")
        & df_combined["proposal"].isin({f"{number:04d}" for number in range(1, 9)})
    )
    df_combined = df_combined.loc[~initial_human_scores].copy()

    proposal_order = sorted(
        df_combined["proposal"].unique(),
        key=int,
    )
    df_combined["proposal"] = pd.Categorical(
        df_combined["proposal"],
        categories=proposal_order,
        ordered=True,
    )
    df_combined = df_combined.sort_values(["evaluator", "proposal"])

    fig, ax = plt.subplots(figsize=(14, 7))
    sns.lineplot(
        data=df_combined,
        x="proposal",
        y="average_score",
        hue="evaluator",
        marker="o",
        ax=ax,
    )
    ax.set_title("LLM as a Judge v1 vs v2 vs Human Evaluation")
    ax.set_xlabel("Proposal")
    ax.set_ylabel("Average score")
    ax.tick_params(axis="x", rotation=45)
    ax.grid()
    ax.legend(title=None)
    fig.tight_layout()
    fig.savefig(OUTPUT_DIR / "llm_judge_vs_human.png", dpi=150)
    plt.close(fig)


def main():
    plot_v1_vs_v2(df_v1, df_v2)
    plot_bert_rouge_difference(df_proposals, df_v1, df_v2)
    plot_manual_evaluation_difference(df_manual)

    df_llm_v1 = parse_llm_as_judge_v1(
        LLM_DIR / "gemma3" / "v1" / "summary.csv"
    )
    df_llm_v2 = parse_llm_as_judge_v2(
        LLM_DIR / "gemma3" / "v2" / "summary.csv"
    )
    plot_llm_vs_human_evaluation(df_llm_v1, df_llm_v2, df_manual)


if __name__ == "__main__":
    main()
