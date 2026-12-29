"""Check documented LumaFlash releases against GitHub metadata without fetching binaries."""

import json
import re
import subprocess

REPO = "VailElla/LumaFlash"
PREFIX = f"https://github.com/{REPO}/releases/"
LINK = re.compile(re.escape(PREFIX) + r"""([^)\s<>"'`]*)""")


def links(markdown):
    releases = {}
    for target in LINK.findall(markdown):
        if target in {"", "latest"}:
            continue
        kind, _, suffix = target.partition("/")
        tag, slash, name = suffix.partition("/")
        if (kind not in {"tag", "download"}
                or not re.fullmatch(r"(?:release-|apps-|fw-|library-|v)\d+(?:\.\d+){2,3}", tag)
                or (kind == "tag" and slash)
                or (kind == "download" and not re.fullmatch(r"[\w.-]+", name))):
            raise ValueError(f"Invalid release link: {target!r}")
        assets = releases.setdefault(tag, set())
        if name:
            assets.add(name)
    return releases


def verify(tag, assets, release):
    if release["tag_name"] != tag or release["draft"] or release["prerelease"]:
        raise ValueError(f"Expected a published release for {tag}")
    uploaded = {a["name"] for a in release["assets"] if a["state"] == "uploaded" and a["size"] > 0}
    if assets - uploaded:
        raise ValueError(f"Missing assets for {tag}: {sorted(assets - uploaded)}")


def main():
    markdown = subprocess.check_output(
        ["git", "grep", "-hF", PREFIX, "HEAD", "--", "*.md"], encoding="utf-8"
    )
    releases = links(markdown)
    if not releases:
        raise ValueError("No release links found")
    for tag, assets in sorted(releases.items()):
        data = subprocess.check_output([
            "gh", "api", "--hostname", "github.com", "--method", "GET",
            f"repos/{REPO}/releases/tags/{tag}",
        ])
        verify(tag, assets, json.loads(data))
        print(f"{tag}: verified {len(assets)} distinct linked assets")


if __name__ == "__main__":
    main()
