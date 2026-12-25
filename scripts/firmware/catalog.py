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
                # A file:// browser can open a text link inline despite the download
                # attribute. Keep the verified text bytes available for local Blob URLs.
                "documents": {
                    name: (folder / name).read_bytes().decode("utf-8")
                    for name in ("manifest.json", "SHA256SUMS", bundle + ".sha256")
                },
                "commit": manifest["commit"],
                "date": manifest["source_date"],
                "reference": manifest["matched_reference"],
                "compare": manifest.get("comparison", {}).get("before"),
                "items": [
                    {k: v for k, v in row.items() if k not in ("options", "checks")}
                    for row in rows.values()
                ],
            }
        )
    # Keep the same order after rebuilding the page or importing an older commit.
    data.sort(key=lambda entry: (entry["date"], entry["name"]), reverse=True)
    encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return (
        Path(__file__)
        .with_name("catalog.html")
        .read_text(encoding="utf-8")
        .replace("__RELEASES__", encoded)
    )
