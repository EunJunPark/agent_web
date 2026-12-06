Local Nginx reverse-proxy sandbox

Purpose
- Runs an isolated Nginx test server on 127.0.0.1:18099.
- Routes requests to a small mock Gram backend in Docker.
- Writes Nginx access/error logs under ./logs.
- Does not change the portfolio site's Nginx or expose a public port.

Start (requires Docker Engine + Compose plugin)
  cd /path/to/lab-server
  docker compose up -d

Check Nginx itself
  curl http://127.0.0.1:18099/nginx-health

Check proxy/backend and forwarded headers
  curl -H 'Host: lab.juneon.kr' http://127.0.0.1:18099/health
  curl -H 'Host: lab.juneon.kr' 'http://127.0.0.1:18099/__mock__/echo?test=1'

The mock backend returns JSON containing live container metrics, the path, and proxy headers.
The Settings page checks network/system status; the Logging page separates actual SQLite audit events
from static demonstration entries. The demo test login values are admin/admin and PIN 000000; login
is intentionally disabled in this prototype, and passwords/PIN values are never written to the audit DB.
The runtime DB lives under ./data and is git-ignored.
Logs
  tail -f ./logs/lab-access.log
  tail -f ./logs/lab-error.log
  docker compose logs -f gram-mock

Stop
  docker compose down

This is a local test only. It uses HTTP on loopback, has no login, and must not
be exposed to the public network. Replace the mock backend and add the real
Gram Tailscale address only in a separate, reviewed deployment configuration.
