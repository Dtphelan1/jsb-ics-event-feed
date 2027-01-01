"""Command line, installed as `jsb-feed`.

Usage:
    jsb-feed            normal run: update state/ and public/, send email
    jsb-feed --dry-run  read the site and print what was parsed; write and send nothing
"""

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from jsb_feed.pipeline import run


def main() -> int:
    """Run the command line and return the exit code."""
    parser = argparse.ArgumentParser(prog="jsb-feed", description="Update the JSB calendar feeds.")
    parser.add_argument(
        "--dry-run", action="store_true", help="print what was parsed; write and send nothing"
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="folder holding state/ and public/ (default: the current folder)",
    )
    args = parser.parse_args()
    # Without its state a run looks like the first one, and would send the welcome email again.
    if not args.dry_run and not (args.root / "state").is_dir():
        print(f"no state/ folder in {args.root}; run from the repo or pass --root", file=sys.stderr)
        return 1  # nothing written, the same as a site problem
    return run(args.root, datetime.now(UTC), args.dry_run)
