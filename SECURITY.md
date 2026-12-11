# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 0.1.x | Yes |

Security fixes land in the latest 0.1.x release. Older releases do not receive fixes.

## Report a vulnerability

Do not open a public issue for a security problem.

Report it privately through GitHub's private vulnerability reporting on this repository: open the [Security tab](https://github.com/Faultline-lab/fault-matrix/security) and choose **Report a vulnerability**. The report stays visible only to the maintainers.

Include the version from `pip show fault-matrix`, your Windows version, your Python version, and the shortest steps that reproduce the problem.

We aim to acknowledge every report within 3 business days and to keep you informed while we investigate. Please allow time for a fix before you disclose the details publicly.

## Security model

Fault-Matrix runs on your workstation, and the local dashboard is built for that setting. The four guarantees below describe what the release enforces; see the [technical reference](docs/REFERENCE.md#security-model) for the exact checks.

- **Local-only dashboard by default**: `fault-matrix serve` listens on `127.0.0.1` only. Opening it to the network requires both `--host` and `--allow-network`, and the server still rejects foreign `Host` and `Origin` headers.
- **One-time token**: every start generates a new random token, prints it once in the URL, and never writes it to disk or logs. The token sets an `HttpOnly; SameSite=Strict` session cookie, and every API route and static asset requires that cookie or the bearer token.
- **Keys only by environment variable name**: the configuration stores the name of the environment variable (`api_key_env`), never the key itself. Keys stay in your shell environment, and `fault-matrix validate` checks that the named variable is set without contacting the provider.
- **No telemetry**: the dashboard and server make no network calls outside `127.0.0.1`. Fault-Matrix collects nothing and sends nothing to Faultline Labs.
