# Running the co-op server

The server is a small Python program (`python -m coop`, aiohttp). It keeps rooms in memory only: there is no database, and
restarting it deletes all rooms. Players create a new room afterwards.

## What you need

- A Linux server with Docker and the Compose plugin (`docker compose version` must work).
- For the internet setup: a domain whose DNS record points to the server, and your router forwarding the ports
  **80 and 443** (TCP, and 443 UDP for HTTP/3) to the server. Caddy needs port 80 to get the certificate.

## A. Quick test inside your home network (http, no domain)

```bash
git clone https://github.com/Colinad12/tarkov-raid-planner-coop.git   # private repo: needs a login or deploy key, or copy the folder with scp
cd tarkov-raid-planner-coop
docker compose -f docker-compose.lan.yml up -d --build
curl http://localhost:8780/healthz        # {"ok": true, "rooms": 0}
```

In the planner use `http://<address of the server>:8780` as the server address. Do not forward this port to the internet.

## B. Internet setup with HTTPS (Caddy)

```bash
cd tarkov-raid-planner-coop
cp .env.example .env
nano .env                                  # DOMAIN=coop.your-domain.example
docker compose up -d --build
docker compose ps                          # coop should say "healthy", caddy "running"
curl https://coop.your-domain.example/healthz
```

Caddy fetches and renews the certificate by itself (stored in the `caddy_data` volume). Only Caddy publishes ports; the
co-op container is reachable inside the compose network only. That matters because it runs with `--trust-proxy`
(client address for the rate limit from `X-Forwarded-For`): never publish port 8780 of that container.

Open `https://coop.your-domain.example/` in a browser: you should see the short info page of the server.

## Operating it

| Task | Command |
|---|---|
| Logs | `docker compose logs -f` |
| Update to a new version | `git pull && docker compose up -d --build` (all rooms are deleted by the restart) |
| Stop | `docker compose down` |
| Status | `docker compose ps`, `curl https://<domain>/healthz` (shows the number of open rooms) |

The server logs no player data: no request log, and messages are never written anywhere.

## Limits and safety

- A room link holds 128 random bits. Whoever has the link can join, so share it only with the people you play with.
- 5 players per room, 500 rooms per server, 10 new rooms per client address and hour, messages up to 64 KiB.
- Rooms vanish after 24 hours without activity.
- There are no logins. If you do not want strangers to create rooms on your server, do not publish the domain
  and, if needed, restrict it in the proxy (e.g. a Caddy `basicauth` for `POST /api/rooms`; the planner cannot send it, so
  the simplest protection is not sharing the domain).

## Troubleshooting

- **Caddy cannot get a certificate:** check that port 80 reaches the server from outside and that the DNS record points to your
  current public address (`docker compose logs caddy`).
- **"Cannot reach the server" in the planner:** open `https://<domain>/healthz` in a browser first.
- **Players connect but see each other late:** a proxy in front that buffers WebSockets (e.g. another nginx) must allow
  `Upgrade` headers. Caddy does this by default.
