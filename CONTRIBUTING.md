# Contributing

Thanks for helping. Bug reports with the printer model and firmware are the most useful thing you can send.

## Setup

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
```

## Before opening a pull request

```sh
ruff check . && ruff format --check . && pyright && pytest
node --check src/flashforge_monitor/static/app.js
```

- No real printer is needed: tests use the simulator in [flashforge-core](https://github.com/KennethDale/flashforge-core)
  (`flashforge_core.simulator`). Protocol behaviour (printer client, polling, discovery, the simulator) lives there;
  send those changes to that repository.
- Try the UI with `flashforge-monitor --demo`.
- The front end is plain JavaScript and CSS with no build step, and a strict Content-Security-Policy (no inline
  scripts or styles). Keep it that way.
- Never commit a CheckCode, serial number, `.env` or logs that contain them.

## Adding a printer model

Different models answer the same commands slightly differently. Open an issue with the output of `~M115`,
`~M119` and the `/detail` JSON (with the serial and CheckCode removed) and we'll see what needs to change.
