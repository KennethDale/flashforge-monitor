"""``python -m flashforge_monitor`` / ``flashforge-monitor``."""

from __future__ import annotations

import argparse
import logging
import sys

import uvicorn

from .app import create_app
from .config import Config, ConfigError


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flashforge-monitor", description=__doc__)
    parser.add_argument("--host", default="0.0.0.0", help="address to listen on (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="port to listen on (default 8000)")
    parser.add_argument("--demo", action="store_true", help="run against a built-in simulated printer, no login")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.demo:
        from .simulator import start_demo

        config = start_demo()
    else:
        try:
            config = Config.from_env()
        except ConfigError as error:
            print(f"Configuration error: {error}", file=sys.stderr)
            return 2
    if config.auth == "none":
        logging.getLogger("flashforge_monitor").warning(
            "FFM_AUTH=none: anyone who can reach this server can watch and control the printer."
        )
    uvicorn.run(create_app(config), host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
