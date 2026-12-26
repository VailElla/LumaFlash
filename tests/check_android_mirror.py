"""Replay debug Kotlin classes against inert platform stubs in a separate JVM."""
from __future__ import annotations

import argparse
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "android_trigger"


def stdlib():
    build = (PROJECT / "build.gradle.kts").read_text(encoding="utf-8")
    version = re.search(r'id\("org.jetbrains.kotlin.android"\) version "([^"]+)"', build)[1]
    cache = Path(os.environ.get("GRADLE_USER_HOME", Path.home() / ".gradle"))
    path = cache / "caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-stdlib" / version
    return next(path.glob(f"*/kotlin-stdlib-{version}.jar"), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdlib", type=Path)
    parser.add_argument("--classes", type=Path, default=PROJECT / "app/build/tmp/kotlin-classes/debug")
    args = parser.parse_args()
    library = args.stdlib or stdlib()
    if not args.classes.is_dir() or library is None or not library.is_file():
        parser.error("Compile Android debug classes first and supply the matching Kotlin standard library")
    with TemporaryDirectory() as folder:
        base = Path(folder)
        (base / "Context.java").write_text("package android.content; public class Context {}")
        (base / "Looper.java").write_text(
            "package android.os; public class Looper {public static Looper getMainLooper(){return new Looper();}}"
        )
        (base / "Handler.java").write_text(
            "package android.os; public class Handler {public Handler(Looper loop){}"
            "public boolean post(Runnable r){r.run();return true;}}"
        )
        classpath = os.pathsep.join(map(str, (args.classes, library)))
        subprocess.run(["javac", "-proc:none", "-cp", classpath, "-d", folder, *base.glob("*.java"),
                        HERE / "android_replay/Mirror.java"], check=True)
        subprocess.run(["java", "-cp", folder + os.pathsep + classpath,
                        "io.github.shengmojiaogexing.openflashtrigger.Mirror"], check=True)


if __name__ == "__main__":
    main()
