"""``accessvision eval`` - measure detection against the labelled corpus.

Runs the AI judge against every item in a corpus (fixture or synthetic) and
compares verdicts to ground truth. Computes precision, recall, F1, and AI
spend saved (gated items that never reached the model).

No database. Uses the ``fake`` provider by default so CI runs spend $0.
"""

from __future__ import annotations

import typer
from rich.console import Console

from accessvision.config import get_settings
from accessvision.eval.corpus import summary
from accessvision.eval.harness import EvalResult, run_eval_sync

console = Console()


def _render_result(result: EvalResult, gt_summary: dict) -> None:
    """Render the eval outcome as a Rich table."""
    console.print(f"\n[bold]Eval results: {result.total_items} item(s)[/]\n")

    console.print("[bold]Ground truth:[/]")
    console.print(f"  Total items: {gt_summary['total_items']}")
    console.print(f"  Expected fails: {gt_summary['expected_fails']}")
    console.print(f"  Expected passes: {gt_summary['expected_passes']}")
    console.print(f"  Expected uncertain: {gt_summary['expected_uncertain']}")
    console.print(f"  Expected gated: {gt_summary['expected_gated']}")

    console.print("\n[bold]By detector:[/]")
    for det, count in sorted(gt_summary["by_detector"].items()):
        console.print(f"  {det}: {count}")

    console.print("\n[bold]By severity:[/]")
    for sev, count in sorted(gt_summary["by_severity"].items()):
        console.print(f"  {sev}: {count}")

    console.print("\n[bold]Metrics:[/]")
    console.print(
        f"  Gated (AI spend saved): {result.gated_count} ({result.ai_spend_saved_percent:.0%})"
    )
    console.print(f"  Judged by model: {result.judged_count}")
    console.print(f"  True positives: {result.true_positives}")
    console.print(f"  False positives: {result.false_positives}")
    console.print(f"  False negatives: {result.false_negatives}")
    console.print(f"  True negatives: {result.true_negatives}")
    console.print(f"  Uncertain: {result.uncertain_count}")
    console.print(f"  Total cost: ${result.total_cost_usd:.4f}")
    console.print(f"  Total attempts: {result.total_attempts}")

    console.print("\n[bold]Scores:[/]")
    console.print(f"  Precision: {result.precision:.2%}")
    console.print(f"  Recall: {result.recall:.2%}")
    console.print(f"  F1: {result.f1:.2%}")

    console.print("\n[bold]Per-item:[/]")
    for item in result.items:
        status = "PASS" if item.correct else "FAIL"
        gated_tag = " [gated]" if item.gated else ""
        console.print(
            f"  {status} {item.item_id} ({item.image}) "
            f"expected={item.expected_verdict} "
            f"predicted={item.predicted_verdict or 'gated'}{gated_tag}"
        )
        if not item.correct and not item.gated:
            console.print(f"    reason: {item.match_reason}")


def register(app: typer.Typer) -> None:
    @app.command("eval")
    def eval_cmd(
        corpus: str = typer.Option("synthetic", "--corpus", help="fixture | synthetic"),
        runs: int = typer.Option(1, "--runs", help="Number of eval runs"),
        provider: str = typer.Option("fake", "--provider", help="fake | gemini"),
        model: str = typer.Option("", "--model", help="Override model id from .env"),
        max_cost_usd: float = typer.Option(1.50, "--max-cost-usd", help="Hard cost ceiling in USD"),
    ) -> None:
        """Measure detection against the labelled corpus.

        Runs the AI judge against every corpus item and compares verdicts to
        ground truth. Reports precision, recall, F1, and AI spend saved.
        """
        settings = get_settings()
        model = model or settings.ai_judge_model

        if corpus not in ("fixture", "synthetic"):
            console.print(f"[red]Unknown corpus: {corpus}[/]")
            console.print("Known corpora: fixture, synthetic")
            raise typer.Exit(2)

        corpus_path = None
        if corpus == "synthetic":
            from accessvision.eval.corpus import GROUND_TRUTH_PATH

            corpus_path = GROUND_TRUTH_PATH

        gt_summary = summary(corpus_path)

        all_results: list[EvalResult] = []
        for run in range(runs):
            console.print(f"\n[bold]Run {run + 1} of {runs}[/]")
            result = run_eval_sync(
                provider=provider,
                model=model,
                max_cost_usd=max_cost_usd,
                corpus_path=corpus_path,
            )
            all_results.append(result)
            _render_result(result, gt_summary)

        # Aggregate across runs
        if runs > 1:
            console.print("\n[bold]Aggregated across runs:[/]")
            avg_precision = sum(r.precision for r in all_results) / runs
            avg_recall = sum(r.recall for r in all_results) / runs
            avg_f1 = sum(r.f1 for r in all_results) / runs
            avg_cost = sum(r.total_cost_usd for r in all_results) / runs
            console.print(f"  Avg precision: {avg_precision:.2%}")
            console.print(f"  Avg recall: {avg_recall:.2%}")
            console.print(f"  Avg F1: {avg_f1:.2%}")
            console.print(f"  Avg cost: ${avg_cost:.4f}")

        # Exit non-zero if precision or recall is below 0.8 (CI gate for eval quality)
        final = all_results[-1]
        if final.precision < 0.8 or final.recall < 0.8:
            console.print(
                "\n[yellow]Eval quality below threshold (precision < 0.8 or recall < 0.8)[/]"
            )
            raise typer.Exit(1)

        raise typer.Exit(0)


__all__ = ["register"]
