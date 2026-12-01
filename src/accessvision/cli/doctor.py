"""``accessvision doctor`` - one table that tells you what is missing."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from rich.console import Console
from rich.table import Table

from accessvision import __version__
from accessvision.checks import vendor
from accessvision.config import Settings, get_settings
from accessvision.core.paths import project_root
from accessvision.db import engine as db_engine

Status = Literal["ok", "warn", "fail"]

_STYLE: dict[Status, str] = {
    "ok": "green",
    "warn": "yellow",
    "fail": "red",
}
_GLYPH: dict[Status, str] = {"ok": "PASS", "warn": "WARN", "fail": "FAIL"}


@dataclass
class CheckResult:
    label: str
    status: Status
    detail: str
    fix: str | None = None
    required: bool = False


def _run(cmd: list[str], timeout: float) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return 127, "not found on PATH"
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    out = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    return proc.returncode, out.splitlines()[0] if out else ""


def _browsers_root() -> Path:
    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if override:
        return Path(override)
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / "ms-playwright"
    return Path.home() / ".cache" / "ms-playwright"


def _check_python() -> CheckResult:
    major, minor = sys.version_info[:2]
    ok = (major, minor) >= (3, 12)
    return CheckResult(
        label="Python",
        status="ok" if ok else "fail",
        detail=f"{sys.version.split()[0]}",
        fix=None if ok else "install Python 3.12 or newer",
        required=True,
    )


def _check_docker() -> CheckResult:
    if shutil.which("docker") is None:
        return CheckResult(
            "Docker", "fail", "not on PATH", "install Docker Desktop", required=False
        )
    code, out = _run(["docker", "info", "--format", "{{.ServerVersion}}"], timeout=8)
    if code == 0 and out:
        return CheckResult("Docker daemon", "ok", f"server {out}")
    return CheckResult(
        "Docker daemon",
        "fail",
        "not running",
        "start Docker Desktop (needed from C06 for Postgres)",
    )


def _check_compose() -> CheckResult:
    if shutil.which("docker") is None:
        return CheckResult("Docker Compose", "warn", "docker missing", None)
    code, out = _run(["docker", "compose", "version", "--short"], timeout=8)
    if code == 0:
        return CheckResult("Docker Compose", "ok", out)
    return CheckResult("Docker Compose", "warn", "unavailable", "update Docker Desktop")


def _check_postgres(settings: Settings) -> CheckResult:
    ok, detail = db_engine.ping(settings)
    if ok:
        return CheckResult("Postgres", "ok", detail)
    return CheckResult(
        "Postgres",
        "warn",
        detail,
        "`accessvision db up` once Docker is running (needed from C06)",
    )


def _check_chromium() -> CheckResult:
    root = _browsers_root()
    if not root.is_dir():
        return CheckResult(
            "Chromium",
            "warn",
            "browsers not installed",
            "uv run playwright install chromium (needed from C02)",
        )
    builds = sorted(p.name for p in root.glob("chromium-*"))
    if not builds:
        return CheckResult(
            "Chromium",
            "warn",
            f"no build in {root}",
            "uv run playwright install chromium (needed from C02)",
        )
    return CheckResult("Chromium", "ok", builds[-1])


def _check_axe() -> CheckResult:
    problems = vendor.verify_all()
    if problems:
        return CheckResult(
            "axe-core",
            "fail",
            problems[0],
            "restore the pinned build listed in src/accessvision/checks/vendor/CHECKSUMS.txt",
            required=True,
        )
    return CheckResult("axe-core", "ok", f"{vendor.asset('axe.min.js').version} (checksum ok)")


def _check_gemini(settings: Settings) -> CheckResult:
    if settings.has_gemini_key:
        return CheckResult("Gemini key", "ok", "GEMINI_API_KEY set")
    return CheckResult(
        "Gemini key",
        "warn",
        "not set",
        "add GEMINI_API_KEY to .env (needed from C08)",
    )


def _check_env_file() -> CheckResult:
    env_path = project_root() / ".env"
    if env_path.is_file():
        return CheckResult(".env", "ok", str(env_path))
    return CheckResult(".env", "warn", "missing", "copy .env.example to .env")


def run_checks(settings: Settings | None = None) -> list[CheckResult]:
    s = settings or get_settings()
    return [
        _check_python(),
        _check_env_file(),
        _check_docker(),
        _check_compose(),
        _check_postgres(s),
        _check_chromium(),
        _check_axe(),
        _check_gemini(s),
    ]


def render(results: list[CheckResult], console: Console) -> None:
    table = Table(title=f"AccessVision {__version__} environment", show_lines=False)
    table.add_column("Check", style="bold")
    table.add_column("", justify="center")
    table.add_column("Detail", overflow="fold")

    for r in results:
        table.add_row(
            r.label,
            f"[{_STYLE[r.status]}]{_GLYPH[r.status]}[/]",
            r.detail,
        )
    console.print(table)

    hints = [r for r in results if r.fix and r.status != "ok"]
    if hints:
        console.print("\n[bold]Next steps[/]")
        for r in hints:
            console.print(f"  [{_STYLE[r.status]}]-[/] {r.label}: {r.fix}")


def exit_code(results: list[CheckResult], strict: bool) -> int:
    if any(r.required and r.status == "fail" for r in results):
        return 1
    if strict and any(r.status != "ok" for r in results):
        return 1
    return 0
