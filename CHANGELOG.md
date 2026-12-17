# Changelog

## Unreleased

OrcaSlicer plugin (`plugins/orca`) for OrcaSlicer 2.5+. It fills the Device tab, through a page it
serves on 127.0.0.1:18898. It shows status, temperatures, camera, controls, notifications and history,
talking to the printer directly. Enter the CheckCode right in the warning bar. Without an IP address,
it finds the printer on the network by UDP discovery (`flashforge_monitor.discovery`, also documented
in `docs/protocol.md`). The simulator answers discovery too.

## 0.1.0

First release: live status, camera, pause/resume/cancel, light, history, Web Push, OIDC login,
installable web app, Docker image, simulated printer for tests and demo.
