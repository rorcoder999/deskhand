"""Launchable apps: cached Start-menu list, fuzzy matching, launch and close lookup."""

from __future__ import annotations

import json
import logging
import subprocess
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

logger = logging.getLogger(__name__)

ACCEPT = 0.75  # best score needed to launch without asking
MARGIN = 0.15  # how far the best must beat the runner-up
SUGGEST = 0.5  # minimum score to appear as a suggestion


@dataclass(frozen=True)
class AppEntry:
    name: str
    app_id: str


@dataclass(frozen=True)
class MatchResult:
    entry: AppEntry | None
    suggestions: list[str] = field(default_factory=list)


def _score(query: str, name: str) -> float:
    q, n = query.lower(), name.lower()
    if q == n:
        return 1.0
    q_words, n_words = q.split(), n.split()
    score = SequenceMatcher(None, q, n).ratio()
    if all(w in n_words for w in q_words):
        score = max(score, 0.85 if len(q_words) > 1 else 0.8)
    elif all(any(nw.startswith(w) for nw in n_words) for w in q_words):
        score = max(score, 0.7)
    return score


class AppCatalog:
    def __init__(
        self,
        entries: list[AppEntry],
        aliases: dict[str, str],
        process_names: dict[str, list[str]],
    ) -> None:
        self.entries = entries
        self.aliases = {k.lower(): v for k, v in aliases.items()}
        self.process_names = process_names

    def _by_name(self, name: str) -> AppEntry | None:
        lowered = name.lower()
        return next((e for e in self.entries if e.name.lower() == lowered), None)

    def match(self, query: str) -> MatchResult:
        query = " ".join(query.split())
        if alias := self.aliases.get(query.lower()):
            if entry := self._by_name(alias):
                return MatchResult(entry)
        if entry := self._by_name(query):
            return MatchResult(entry)

        ranked = sorted(((_score(query, e.name), e) for e in self.entries), key=lambda t: -t[0])
        if not ranked:
            return MatchResult(None)
        best_score, best = ranked[0]
        runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
        if best_score >= ACCEPT and best_score - runner_up >= MARGIN:
            return MatchResult(best)
        return MatchResult(None, [e.name for s, e in ranked[:3] if s >= SUGGEST])

    def launch(self, entry: AppEntry, runner: Callable[[list[str]], None]) -> None:
        runner(["explorer.exe", f"shell:AppsFolder\\{entry.app_id}"])

    def processes_for(self, entry: AppEntry) -> list[str]:
        return list(self.process_names.get(entry.name, []))


def process_belongs(app_id: str, app_name: str, exe_names: list[str], proc_name: str, proc_path: str) -> bool:
    """Does a running process (name, full exe path) belong to this Start-menu app?

    Store apps are matched by their install folder
    (WindowsApps\\<Name>_<version>_<arch>__<publisher hash>\\), never by exe name:
    the Claude app and the Claude Code CLI are both claude.exe.
    """
    path = (proc_path or "").lower()
    name = (proc_name or "").lower()
    if "!" in app_id:
        family = app_id.split("!", 1)[0].lower()
        pkg_name, _, publisher = family.rpartition("_")
        if not pkg_name or not publisher:
            return False
        return f"\\windowsapps\\{pkg_name}_" in path and f"__{publisher}\\" in path
    if exe_names:
        return name in {n.lower() for n in exe_names}
    if app_id.lower().endswith(".exe"):
        return name == app_id.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    return name.removesuffix(".exe") == app_name.lower().replace(" ", "")


def load_start_apps() -> list[AppEntry]:
    """Every app Windows can launch, as listed by Get-StartApps."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        rows = json.loads(out or "[]")
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        logger.exception("Could not list Start-menu apps")
        return []
    if isinstance(rows, dict):
        rows = [rows]
    return [AppEntry(r["Name"], r["AppID"]) for r in rows if r.get("Name") and r.get("AppID")]


def load_aliases(path: Path) -> tuple[dict[str, str], dict[str, list[str]]]:
    if not path.exists():
        return {}, {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return dict(data.get("aliases", {})), {k: list(v) for k, v in data.get("processes", {}).items()}
