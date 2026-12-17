# Security

## Reporting

Please report vulnerabilities privately through
[GitHub security advisories](https://github.com/KennethDale/flashforge-web-monitor/security/advisories/new),
not in public issues.

## Model

- Login is OpenID Connect (authorization code + PKCE). Every API route except `/healthz` needs a session; the
  page, manifest and static files are not secret.
- State-changing requests need an `X-Requested-With` header and a `SameSite=Lax` session cookie, which blocks
  cross-site requests.
- Cancelling a print needs an explicit `confirm` in the request.
- Content-Security-Policy forbids inline script and framing.
- The printer's protocols are unencrypted and the CheckCode is sent in clear on the LAN. Run the app on a trusted
  network segment and do not expose the printer itself.
- The app has no rate limiting. Put it behind a tunnel or reverse proxy that does if you need that.
- Anyone allowed in by `FFM_OIDC_GROUP` can pause, cancel and switch the light. Group membership is checked at
  sign-in; sessions last 7 days.
