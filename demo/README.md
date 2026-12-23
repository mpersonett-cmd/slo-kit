# slo-kit demo

A local stack that shows slo-kit end to end. Needs Docker with Compose v2.

| Service | URL | What it is |
| --- | --- | --- |
| `demo-app` | http://localhost:8080 | Python stdlib HTTP service. `/` is a simulated request, `/metrics` exposes `http_requests_total` and `http_request_duration_seconds`, `/admin` tunes it. |
| `loadgen` | - | Sends 20 requests per second to the app. |
| `prometheus` | http://localhost:9090 | Scrapes the app and loads `generated/rules/*.yaml`. |
| `grafana` | http://localhost:3000 | Anonymous admin, Prometheus datasource and the generated dashboard provisioned in the `SLOs` folder. |

```bash
docker compose up -d
curl 'http://localhost:8080/admin?error_rate=0.02'    # 20x burn of a 99.9% SLO: page fires
curl 'http://localhost:8080/admin?latency_ms=120'     # latency SLO starts burning
curl 'http://localhost:8080/admin?error_rate=0.0005&latency_ms=40'   # back to healthy
docker compose down -v
```

The app starts with `ERROR_RATE=0.0005` and `LATENCY_MS=40` (exponentially distributed, so about
0.2% of requests exceed the 250ms latency threshold). Both are set in `docker-compose.yml`.

Rules and the dashboard in `generated/` come from `slo/demo-app.yaml`:

```bash
slo-kit generate slo/demo-app.yaml --out generated
curl -X POST http://localhost:9090/-/reload     # Prometheus picks up new rules
```

Grafana reloads dashboards from disk every 30 seconds. There is no Alertmanager in the demo;
see firing alerts on the Prometheus alerts page.
