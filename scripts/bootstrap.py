"""Create the standard-library-only environment using an available Python 3.12."""

from pathlib import Path
import json
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def version(executable):
    try:
        result = subprocess.check_output([str(executable), "-c", "import json,sys;print(json.dumps(list(sys.version_info[:3])))"], text=True, stderr=subprocess.DEVNULL)
        return tuple(json.loads(result))
    except (OSError, ValueError, subprocess.CalledProcessError):
        return ()


def main():
    target = ROOT / ".venv"
    executable = target / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    if target.exists():
        if version(executable)[:2] != (3, 12):
            raise SystemExit("Existing .venv is not Python 3.12. Preserve it and choose a fresh checkout/environment.")
    else:
        candidates = [sys.executable, shutil.which("python3.12"),
                      Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"]
        selected = next((p for p in candidates if p and version(p)[:2] == (3, 12)), None)
        if selected is None:
            raise SystemExit("Python 3.12 was not found. Install Python 3.12 and run this command again.")
        subprocess.run([str(selected), "-m", "venv", "--without-pip", str(target)], check=True)
    print(json.dumps({"python": ".".join(map(str, version(executable))), "environment": ".venv", "runtime_dependencies": []}))


if __name__ == "__main__":
    main()
