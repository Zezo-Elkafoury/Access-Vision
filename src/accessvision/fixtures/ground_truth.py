"""Ground truth for the fixture site, plus a verifier that needs no browser.

The verifier exists so the eval is trustworthy: before measuring whether the
auditor finds a fault, prove the fault is actually in the page and that the
selector in the ground truth resolves to a real element. A fixture that does
not inject what you think is the most common way an eval lies to you.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from accessvision.core.paths import project_root
from accessvision.core.schema import Severity

Detector = Literal["axe", "custom", "ai", "manual"]

_WCAG_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SELECTOR_RE = re.compile(
    r"^(?:(?P<tag>[a-zA-Z][\w-]*))?"
    r"(?:#(?P<element_id>[\w-]+))?"
    r"(?P<classes>(?:\.[\w-]+)*)"
    r"(?:\[(?P<attr>[\w:-]+)(?:=(?P<value>\"[^\"]*\"|[^\]]+))?\])?$"
)


class Expectation(BaseModel):
    id: str
    selector: str
    note: str = ""


class Fault(Expectation):
    wcag: list[str] = Field(default_factory=list)
    detector: Detector
    severity: Severity
    expected: Literal["fail"] = "fail"


class RouteCase(BaseModel):
    route: str
    title: str
    purpose: str = ""
    faults: list[Fault] = Field(default_factory=list)
    controls: list[Expectation] = Field(default_factory=list)


class GroundTruth(BaseModel):
    version: int
    site: str
    base_url: str
    notes: str = ""
    routes: list[RouteCase]

    def fault_count(self) -> int:
        return sum(len(case.faults) for case in self.routes)

    def control_count(self) -> int:
        return sum(len(case.controls) for case in self.routes)


def default_path() -> Path:
    return project_root() / "fixtures" / "ground_truth.json"


def load_ground_truth(path: Path | None = None) -> GroundTruth:
    source = path or default_path()
    return GroundTruth.model_validate_json(source.read_text(encoding="utf-8"))


# --------------------------------------------------------------------------
# Minimal HTML element collection and selector matching
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class HtmlElement:
    tag: str
    attrs: dict[str, str]


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[HtmlElement] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append(HtmlElement(tag, {k: v or "" for k, v in attrs}))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)


def parse_html(text: str) -> list[HtmlElement]:
    collector = _Collector()
    collector.feed(text)
    collector.close()
    return collector.elements


@dataclass(frozen=True)
class Selector:
    """A deliberately small subset of CSS: tag, #id, .class, [attr], [attr=value]."""

    raw: str
    tag: str | None = None
    element_id: str | None = None
    classes: tuple[str, ...] = ()
    attr: str | None = None
    attr_value: str | None = None

    @classmethod
    def parse(cls, raw: str) -> Selector:
        match = _SELECTOR_RE.match(raw.strip())
        if match is None:
            raise ValueError(f"unsupported selector syntax: {raw!r}")
        classes = tuple(part for part in match.group("classes").split(".") if part)
        value = match.group("value")
        if value is not None and len(value) >= 2 and value[0] == value[-1] == '"':
            value = value[1:-1]
        return cls(
            raw=raw,
            tag=match.group("tag"),
            element_id=match.group("element_id"),
            classes=classes,
            attr=match.group("attr"),
            attr_value=value,
        )

    def matches(self, element: HtmlElement) -> bool:
        if self.tag is not None and element.tag != self.tag:
            return False
        if self.element_id is not None and element.attrs.get("id") != self.element_id:
            return False
        if self.classes:
            present = set(element.attrs.get("class", "").split())
            if not set(self.classes).issubset(present):
                return False
        if self.attr is not None:
            if self.attr not in element.attrs:
                return False
            if self.attr_value is not None and element.attrs[self.attr] != self.attr_value:
                return False
        return True


def find(elements: list[HtmlElement], selector: str) -> list[HtmlElement]:
    spec = Selector.parse(selector)
    return [element for element in elements if spec.matches(element)]


# --------------------------------------------------------------------------
# Route to file resolution (shared with the static server)
# --------------------------------------------------------------------------


def site_dir() -> Path:
    return project_root() / "fixtures" / "site"


def resolve_route(root: Path, url_path: str) -> Path | None:
    """Map a URL path to a file, allowing extensionless routes."""
    path = urllib_parse_path(url_path)
    if path is None:
        return None
    rel = path.lstrip("/")
    root = root.resolve()

    candidates: list[str] = []
    if rel == "" or path.endswith("/"):
        candidates.append(rel + "index.html")
    else:
        candidates.extend([rel, rel + ".html", rel + "/index.html"])

    for candidate in candidates:
        target = (root / candidate).resolve()
        try:
            target.relative_to(root)
        except ValueError:  # traversal attempt
            continue
        if target.is_file():
            return target
    return None


def urllib_parse_path(url_path: str) -> str | None:
    from urllib.parse import unquote, urlsplit

    path = unquote(urlsplit(url_path).path)
    if "\x00" in path or ".." in path.split("/"):
        return None
    return path


def file_to_route(root: Path, path: Path) -> str:
    rel = path.resolve().relative_to(root.resolve()).as_posix()
    if rel == "index.html":
        return "/"
    if rel.endswith("/index.html"):
        return "/" + rel[: -len("/index.html")]
    if rel.endswith(".html"):
        return "/" + rel[: -len(".html")]
    return "/" + rel


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Problem:
    route: str
    kind: str
    detail: str


def verify(gt: GroundTruth, root: Path | None = None) -> list[Problem]:
    site_root = (root or site_dir()).resolve()
    problems: list[Problem] = []
    seen_ids: dict[str, str] = {}
    declared_routes: set[str] = set()

    for case in gt.routes:
        declared_routes.add(case.route)
        page = resolve_route(site_root, case.route)
        if page is None:
            problems.append(
                Problem(case.route, "missing-page", f"no file resolves for {case.route}")
            )
            continue
        elements = parse_html(page.read_text(encoding="utf-8"))

        for fault in case.faults:
            if fault.id in seen_ids:
                problems.append(
                    Problem(
                        case.route, "duplicate-id", f"{fault.id} also used on {seen_ids[fault.id]}"
                    )
                )
            seen_ids[fault.id] = case.route

            for criterion in fault.wcag:
                if not _WCAG_RE.match(criterion):
                    problems.append(
                        Problem(case.route, "bad-wcag", f"{fault.id}: {criterion!r} is not x.y.z")
                    )
            _check_selector(problems, case.route, fault.id, fault.selector, elements, page)

        for control in case.controls:
            _check_selector(problems, case.route, control.id, control.selector, elements, page)

    for path in sorted(site_root.rglob("*.html")):
        route = file_to_route(site_root, path)
        if route not in declared_routes:
            problems.append(Problem(route, "orphan-page", "page exists but is not in ground truth"))

    return problems


def _check_selector(
    problems: list[Problem],
    route: str,
    element_id: str,
    selector: str,
    elements: list[HtmlElement],
    page: Path,
) -> None:
    try:
        matches = find(elements, selector)
    except ValueError as exc:
        problems.append(Problem(route, "bad-selector", f"{element_id}: {exc}"))
        return
    if not matches:
        problems.append(
            Problem(
                route,
                "unresolved-selector",
                f"{element_id}: {selector!r} matches nothing in {page.name}",
            )
        )


@dataclass(frozen=True)
class Stats:
    routes: int
    faults: int
    controls: int
    by_detector: dict[str, int]
    by_severity: dict[str, int]


def stats(gt: GroundTruth) -> Stats:
    by_detector = {"axe": 0, "custom": 0, "ai": 0, "manual": 0}
    by_severity = {severity.value: 0 for severity in Severity}
    for case in gt.routes:
        for fault in case.faults:
            by_detector[fault.detector] += 1
            by_severity[fault.severity.value] += 1
    return Stats(
        routes=len(gt.routes),
        faults=gt.fault_count(),
        controls=gt.control_count(),
        by_detector=by_detector,
        by_severity=by_severity,
    )


def to_json(gt: GroundTruth) -> str:
    return json.dumps(gt.model_dump(mode="json"), indent=2)
