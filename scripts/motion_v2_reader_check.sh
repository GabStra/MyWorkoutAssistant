#!/usr/bin/env bash
# Usage: scripts/motion_v2_reader_check.sh <skeleton|bundle|plan json>...
# Uses the debug classes of the last Gradle build; rebuild :motion-renderer first if its sources changed.
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
caches="${GRADLE_USER_HOME:-$HOME/.gradle}/caches"
classpath=""
for module in motion-renderer shared; do
  classpath+="$repo/$module/build/intermediates/runtime_library_classes_jar/debug/bundleLibRuntimeToJarDebug/classes.jar:"
done
# Newest resolved version of every dependency artifact: plain jars, plus classes.jar unpacked from AARs.
aars="$(mktemp -d)"
trap 'rm -rf "$aars"' EXIT
classpath+="$(python3 - "$caches" "$aars" <<'PY'
import glob, re, sys, zipfile
caches, out = sys.argv[1:]
newest = {}
for path in glob.glob(f"{caches}/modules-2/files-2.1/*/*/*/*/*.[aj]ar"):
    group, artifact, version = path.split("/")[-5:-2]
    wanted = group.startswith(("androidx.", "com.google.", "org.jetbrains", "io.github.sceneview", "dev.romainguy"))
    if not wanted or re.search(r"(sources|javadoc|lint)", path) or artifact.startswith("kotlin-compiler"):
        continue
    key = [int(x) for x in re.findall(r"\d+", version)], not re.search(r"alpha|beta|rc", version, re.I)
    if (group, artifact) not in newest or key > newest[group, artifact][0]:
        newest[group, artifact] = key, path
jars = []
for (group, artifact), (_, path) in newest.items():
    if path.endswith(".aar"):
        with zipfile.ZipFile(path) as archive:
            if "classes.jar" not in archive.namelist():
                continue
            path = f"{out}/{group}-{artifact}.jar"
            open(path, "wb").write(archive.read("classes.jar"))
    jars.append(path)
jars += glob.glob(f"{caches}/*/transforms/*/transformed/android.jar")[:1]
print(":".join(jars))
PY
)"
java -cp "$classpath" "$repo/scripts/motion_v2_reader_check.java" "$@"
