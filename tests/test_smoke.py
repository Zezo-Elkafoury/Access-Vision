"""C00: the skeleton boots, the contracts validate, the CLI surface is stable."""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from accessvision import __version__
from accessvision.cli.app import app
from accessvision.config import DEFAULT_DATABASE_URL, Settings
from accessvision.core.schema import (
    AiCandidate,
    CheckId,
    Finding,
    PageResult,
    ScanResult,
    Severity,
    Source,
)

pytestmark = pytest.mark.c00

runner = CliRunner()


def test_version_command() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_lists_every_pipeline_stage() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for stage in ("page", "crawl", "graph", "report", "review", "ci", "eval", "db", "doctor"):
        assert stage in result.output, f"missing stage: {stage}"


def test_unbuilt_stage_exits_three_with_checkpoint_name() -> None:
    # eval is now built (C13), so it runs instead of exiting 3.
    result = runner.invoke(app, ["eval", "--help"])
    assert result.exit_code == 0
    assert "Measure detection against the labelled corpus" in result.output


def test_settings_defaults(monkeypatch) -> None:
    # Drop ambient OS variables so this really tests the model defaults.
    for name in ("DATABASE_URL", "AI_MAX_CONCURRENCY", "AI_MODE"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.database_url == DEFAULT_DATABASE_URL
    assert settings.ai_max_concurrency == 2
    assert settings.ai_mode == "on"
    import os

    assert settings.has_gemini_key == bool(os.environ.get("GEMINI_API_KEY", "").strip())


def test_dotenv_beats_process_environment(tmp_path, monkeypatch) -> None:
    """`.env` is the source of truth, even when the OS env var is set.

    Regression guard: a stale system-level `GEMINI_API_KEY` (or an empty one)
    used to mask the key in `.env`, which made every AI command fail with
    "GEMINI_API_KEY not set".
    """
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=from-dotenv\nAI_JUDGE_MODEL=gemini-3.5-flash\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("GEMINI_API_KEY", "from-process-env")
    monkeypatch.setenv("AI_JUDGE_MODEL", "stale-model-from-env")

    settings = Settings(_env_file=str(env_file))  # type: ignore[call-arg]

    assert settings.gemini_api_key == "from-dotenv"
    assert settings.ai_judge_model == "gemini-3.5-flash"


def test_database_url_driver_swaps() -> None:
    # Pass the URL explicitly instead of relying on the ambient DATABASE_URL:
    # CI masks secrets in logs, and a masked value makes the assertion opaque.
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=DEFAULT_DATABASE_URL,
    )
    assert settings.sync_database_url.startswith("postgresql+psycopg://")
    assert settings.async_database_url.startswith("postgresql+asyncpg://")
    assert settings.sync_database_url.endswith("@localhost:5433/accessvision")


def test_default_database_url_names_the_database() -> None:
    """The documented default must include the database name, not just the port."""
    assert DEFAULT_DATABASE_URL == (
        "postgresql://accessvision:accessvision@localhost:5433/accessvision"
    )


def test_an_async_url_is_accepted_as_input() -> None:
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@h:5432/db",
    )
    assert settings.sync_database_url.startswith("postgresql+psycopg://")
    assert not settings.sync_database_url.startswith("postgresql+asyncpg://")


def test_severity_rank_is_ordered_worst_first() -> None:
    ordered = sorted(Severity, key=lambda s: s.rank)
    assert ordered == [Severity.CRITICAL, Severity.SERIOUS, Severity.MODERATE, Severity.MINOR]


def test_page_result_round_trip_and_counts() -> None:
    finding = Finding(
        source=Source.AXE,
        rule_id="image-alt",
        wcag=["1.1.1"],
        severity=Severity.SERIOUS,
        title="<img> has no alt attribute",
        selector="img.hero",
        element_key="img|hero|img",
    )
    page = PageResult(
        url="http://localhost:4321/alt/missing",
        url_key="http://localhost:4321/alt/missing",
        status=200,
        deterministic=[finding],
        ai_candidates=[
            AiCandidate(
                check=CheckId.ALT_QUALITY,
                selector="img.hero",
                element_key="img|hero|img",
                reason="generic alt",
            )
        ],
    )
    revived = PageResult.model_validate_json(page.model_dump_json())
    assert revived.deterministic[0].rule_id == "image-alt"
    assert revived.counts_by_severity()["serious"] == 1
    assert revived.counts_by_severity()["critical"] == 0


def test_scan_result_envelope() -> None:
    from datetime import UTC, datetime

    scan = ScanResult(
        site_name="fixtures",
        base_url="http://localhost:4321",
        started_at=datetime.now(UTC),
    )
    assert scan.schema_version == 1
    assert scan.total_findings() == 0
    assert scan.counts_by_severity() == {
        "critical": 0,
        "serious": 0,
        "moderate": 0,
        "minor": 0,
    }
