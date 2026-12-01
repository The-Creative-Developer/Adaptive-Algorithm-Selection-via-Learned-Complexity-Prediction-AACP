"""Deploy the demo to a Hugging Face Space (Docker SDK).

Uploads the files git tracks (minus CI config) to the Space, mirroring the repo:
files removed here are removed there. The Space's README gets the YAML header
Spaces need; the GitHub README stays as it is. The Space is created if it does
not exist yet. Hugging Face then builds the Dockerfile and serves port 8000.

    HF_TOKEN=hf_... python scripts/deploy_space.py your-username/aacp
    python scripts/deploy_space.py your-username/aacp --dry-run   # build the upload folder only

Needs `pip install huggingface_hub` and a Hugging Face access token with write
access (https://huggingface.co/settings/tokens). The GitHub workflow
.github/workflows/deploy-space.yml runs this after CI passes on main.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = (".github/",)  # CI config is meaningless on the Space

SPACE_HEADER = """---
title: AACP
emoji: 🧭
colorFrom: red
colorTo: yellow
sdk: docker
app_port: 8000
pinned: false
license: mit
short_description: Learned algorithm selection for NP-hard vertex cover
---

"""


def tracked_files() -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True).stdout
    return [f for f in out.decode().split("\0") if f and not f.startswith(SKIP) and (ROOT / f).is_file()]


def stage(dest: Path) -> list[str]:
    files = tracked_files()
    for f in files:
        (dest / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / f, dest / f)
    readme = (ROOT / "README.md").read_text()
    if not readme.startswith("---\n"):
        (dest / "README.md").write_text(SPACE_HEADER + readme)
    return files


def git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("space", help="Space id, e.g. your-username/aacp")
    ap.add_argument("--dry-run", action="store_true", help="stage the files and print a summary, upload nothing")
    ap.add_argument("--private", action="store_true", help="create the Space as private (only if it does not exist)")
    args = ap.parse_args()
    if args.space.count("/") != 1:
        sys.exit("space must look like owner/name, e.g. your-username/aacp")

    with tempfile.TemporaryDirectory(prefix="aacp-space-") as tmp:
        dest = Path(tmp)
        files = stage(dest)
        size = sum((dest / f).stat().st_size for f in files)
        print(f"staged {len(files)} files ({size / 1e6:.1f} MB) from commit {git_sha()}")
        if args.dry_run:
            print((dest / "README.md").read_text()[:len(SPACE_HEADER)], end="")
            return 0

        token = os.environ.get("HF_TOKEN")
        if not token:
            sys.exit("HF_TOKEN is not set: create a write token at https://huggingface.co/settings/tokens")
        try:
            from huggingface_hub import HfApi
        except ImportError:
            sys.exit("pip install huggingface_hub")

        api = HfApi(token=token)
        url = api.create_repo(args.space, repo_type="space", space_sdk="docker", private=args.private, exist_ok=True)
        print(f"Space: {url}")
        commit = api.upload_folder(
            repo_id=args.space,
            repo_type="space",
            folder_path=dest,
            commit_message=f"Deploy {git_sha()} from GitHub",
            delete_patterns="*",  # mirror: remote files not uploaded in this commit are removed
        )
        print(f"uploaded: {getattr(commit, 'commit_url', commit)}")
        owner, name = args.space.split("/")
        sub = f"{owner}-{name}".lower().replace("_", "-").replace(".", "-")
        print(f"The Space is building (a few minutes). The app will be at https://{sub}.hf.space")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
