"""Keep file access inside the owner's allowed folders."""

from __future__ import annotations

from pathlib import Path, PureWindowsPath


class PathNotAllowed(Exception):
    pass


def resolve_allowed(raw: str, allowed: tuple[Path, ...], denied: tuple[Path, ...] = ()) -> Path:
    """Resolve `raw` to a real path inside one of `allowed`, or raise PathNotAllowed.

    Relative paths may start with an allowed folder's name ("Downloads\\x.pdf");
    otherwise they are taken relative to the first allowed folder.
    """
    roots = [root.expanduser().resolve() for root in allowed]
    if not roots:
        raise PathNotAllowed(raw)

    raw = raw.strip().strip('"')
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        parts = PureWindowsPath(raw).parts
        named = next((r for r in roots if parts and r.name.lower() == parts[0].lower()), None)
        candidate = named.joinpath(*parts[1:]) if named else roots[0] / raw

    resolved = candidate.resolve()
    for blocked in (d.expanduser().resolve() for d in denied):
        if resolved == blocked or resolved.is_relative_to(blocked):
            raise PathNotAllowed(raw)
    if any(resolved == root or resolved.is_relative_to(root) for root in roots):
        return resolved
    raise PathNotAllowed(raw)
