"""Apply child-only POSIX limits, then replace this helper with the user script."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence


_LIMIT_OPTIONS = {
    "--cpu-seconds": "cpu",
    "--memory-bytes": "memory",
    "--processes": "processes",
    "--file-descriptors": "files",
}


def _parse(argv: Sequence[str]) -> tuple[dict[str, int], list[str]]:
    values: dict[str, int] = {}
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--":
            return values, list(argv[index + 1 :])
        key = _LIMIT_OPTIONS.get(item)
        if key is None or index + 1 >= len(argv):
            raise ValueError(f"option bootstrap invalide : {item}")
        values[key] = int(argv[index + 1])
        index += 2
    return values, []


def _bounded_limit(resource_module, resource_id: int, soft: int, hard: int | None = None) -> None:
    current_soft, current_hard = resource_module.getrlimit(resource_id)
    del current_soft
    infinity = resource_module.RLIM_INFINITY
    requested_hard = soft if hard is None else hard
    if current_hard != infinity:
        requested_hard = min(requested_hard, current_hard)
        soft = min(soft, requested_hard)
    resource_module.setrlimit(resource_id, (soft, requested_hard))


def _apply_limits(values: dict[str, int]) -> None:
    if os.name != "posix":
        return
    try:
        import resource
    except ImportError:
        return
    limits = (
        ("cpu", "RLIMIT_CPU", lambda value: (value, value + 1)),
        ("memory", "RLIMIT_AS", lambda value: (value, value)),
        ("processes", "RLIMIT_NPROC", lambda value: (value, value)),
        ("files", "RLIMIT_NOFILE", lambda value: (value, value)),
    )
    for key, attribute, transform in limits:
        value = values.get(key, 0)
        resource_id = getattr(resource, attribute, None)
        if value <= 0 or resource_id is None:
            continue
        soft, hard = transform(value)
        try:
            _bounded_limit(resource, resource_id, soft, hard)
        except (OSError, ValueError) as exc:
            print(f"[OSYN] limite {key} indisponible : {exc}", file=sys.stderr, flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        limits, command = _parse(list(sys.argv[1:] if argv is None else argv))
    except (TypeError, ValueError) as exc:
        print(f"[OSYN] configuration des limites invalide : {exc}", file=sys.stderr)
        return 2
    if not command:
        print("[OSYN] aucun script à exécuter", file=sys.stderr)
        return 2
    _apply_limits(limits)
    try:
        os.execv(sys.executable, [sys.executable, *command])
    except OSError as exc:
        print(f"[OSYN] lancement impossible : {exc}", file=sys.stderr)
        return 126


if __name__ == "__main__":
    raise SystemExit(main())
