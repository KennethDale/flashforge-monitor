# Changelog

## Unreleased

The code is now split across three repositories: this web app, [flashforge-core](https://github.com/KennethDale/flashforge-core)
(the printer client, monitor, history store, discovery and simulator) and
[flashforge-orca-plugin](https://github.com/KennethDale/flashforge-orca-plugin).

OrcaSlicer plugin for OrcaSlicer 2.5+. It fills the Device tab, through a page it
serves on 127.0.0.1:18898. It shows status, temperatures, camera, controls, notifications and history,
talking to the printer directly. Enter the CheckCode right in the warning bar. Without an IP address,
it finds the printer on the network by UDP discovery (`flashforge_core.discovery`, also documented
in flashforge-core's `docs/protocol.md`). The simulator answers discovery too.

## 0.1.0

First release: live status, camera, pause/resume/cancel, light, history, Web Push, OIDC login,
installable web app, Docker image, simulated printer for tests and demo.
