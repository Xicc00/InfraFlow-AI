# More websites on this server

InfraFlow's Caddy owns ports 80/443. It can also serve other apps on the same server, each under its own domain
with its own HTTPS certificate: one `<domain>.caddy` file per site in this folder (files ending in `.caddy` are
not in Git, so `git pull` and `update.sh` never touch them).

1. Point the domain's A record (and `www`, if wanted) to this server's IP.
2. Run the other app in Docker on the network `infraflow-sites` (created by InfraFlow's docker-compose.yml) and
   publish no ports to the internet — Caddy reaches it by its container name.
3. `sudo bash /opt/infraflow/app/deploy/add-site.sh <domain> <container>:<port>` — checks the DNS, writes the file,
   checks Caddy's configuration and reloads it.

Remove a site: delete its `.caddy` file and run `sudo bash /opt/infraflow/app/deploy/add-site.sh --reload`.
Example: `deploy/flight-ai.sh` installs FlightPulse AI at https://flight-ai.top this way.
