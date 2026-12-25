"""Render a self-contained, network-free local download index."""

from __future__ import annotations

import json
from pathlib import Path

from .archive import bundle_name, file_sha, table


def render_catalog(versions: list[dict], output: Path, staged: Path | None = None) -> str:
    if not versions:
        raise ValueError("No verified versions")
    data = []
    for index, manifest in enumerate(versions):
        rows = table(manifest)
        version = manifest["version"]
        bundle = bundle_name(version)
        folder = staged if staged is not None and index == 0 else output / version
        data.append(
            {
                "name": version,
                "bundle": bundle,
                "size": (folder / bundle).stat().st_size,
                "sha256": file_sha(folder / bundle),
                "commit": manifest["commit"],
                "date": manifest["source_date"],
                "reference": manifest["matched_reference"],
                "items": [
                    {k: v for k, v in row.items() if k not in ("options", "checks")}
                    for row in rows.values()
                ],
            }
        )
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return (
        Path(__file__)
        .with_name("catalog.html")
        .read_text(encoding="utf-8")
        .replace("__RELEASES__", encoded)
    )
