#!/usr/bin/env python3
"""Run the local NordOS account/document prototype. Public hosting is deferred."""

import argparse
import os
from pathlib import Path

from nordos_cloud.http import create_app


def main():
    parser = argparse.ArgumentParser(description="Start Nord Write and the local NordOS cloud prototype.")
    default_state = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "nordos-cloud"
    parser.add_argument("--data-dir", type=Path, default=default_state)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--resources-dir", type=Path, default=os.environ.get("NORD_WRITE_RESOURCES"),
                        help="Read the Nord Write interface from this application bundle resource directory.")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose a local port between 1024 and 65535.")
    app = create_app(args.data_dir, resources_dir=args.resources_dir)
    print(f"Nord Write is available at http://127.0.0.1:{args.port}")
    print(f"Cloud prototype data is stored in {args.data_dir}")
    app.run(host="127.0.0.1", port=args.port, debug=False)


if __name__ == "__main__":
    main()
