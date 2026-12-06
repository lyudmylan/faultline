# faultline - fault catalog

This document is for a lab that runs faultline in a container and reads it
with Prometheus. It lists the measurements, the faults, and for each fault
how to turn it on, how to turn it off, and which measurements change.
[SPEC.md](SPEC.md) stays the contract for the API and the telemetry; this
document adds the operating view and a test keeps it in step with the
service (`tests/test_fault_catalog.py`).

Read this document at the release tag of the image you run, for example
`https://github.com/lyudmylan/faultline/blob/v0.2.0/docs/fault-catalog.md`.

## 1. Run

```sh
docker run --rm -p 8000:8000 ghcr.io/lyudmylan/faultline:0.2.0
```

| Item | Value |
| --- | --- |
| Image | `ghcr.io/lyudmylan/faultline:0.2.0` (linux/amd64, linux/arm64) |
| Port | `8000` |
| Ready | `GET /health` returns 200 |
| Measurements | `GET /metrics`, Prometheus text format |
| Logs | JSON lines on stdout |

The image needs no file and no setting. It carries a Docker health check on
`GET /health`, so a Compose file can wait with
`depends_on: {faultline: {condition: service_healthy}}`.

`/health` returns 200 for as long as the process is alive, also while a
fault is on. It tells a lab that the service started. It does not tell
whether a fault is on.

faultline sends no traffic to itself. The request counters move only when a
client sends requests, so a lab needs its own traffic to see a fault in
Prometheus. Each scrape counts as one request with `path="/metrics"`, and
the Docker health check counts as one request with `path="/health"` every
5 seconds.

## 2. Measurements

| Name | Type | Labels |
| --- | --- | --- |
| `http_requests_total` | counter | `method`, `path`, `status` |
| `http_request_duration_seconds` | summary | `method`, `path` |
| `http_exceptions_total` | counter | `type` |
| `faultline_chaos_enabled` | gauge | none |
| `process_uptime_seconds` | gauge | none |
| `process_max_rss_bytes` | gauge | none |

Notes for alert rules:

- `path` is the route template when a route handled the request, for example
  `/products/{product_id}`. It is the raw request path in two cases: no
  route matches (404), and chaos mode rejects the request before the route
  runs. A chaos failure on `GET /products/1` is counted under
  `path="/products/1"`.
- `status` is the numeric HTTP status as a string.
- `http_request_duration_seconds` has `_sum` and `_count` only. It has no
  quantiles, so a rule can compute a mean and cannot compute a percentile.
- `type` is the Python class name of an unhandled exception.
- `process_max_rss_bytes` is the peak since the process started. It does not
  fall when memory is released.
- All counters start at zero when the process starts. No HTTP call resets
  them.

## 3. States

**Healthy.** A new container is healthy: chaos mode is off, no memory is
held, the shop has its seed data, and the counters are at zero.

To return to healthy without a restart, call `POST /chaos/disable` and
`GET /simulate/memory/release`, and stop the requests that trigger faults.
Three things stay as they are until a restart: the counter values, the peak
in `process_max_rss_bytes`, and the orders with the stock they used. A
restart of the container is the full reset.

**Full downtime.** `GET /simulate/crash` answers 200 and the process exits
with code 1 after the delay (0.3 s by default). The service is the main
process of the container, so the container stops. It stays down when its
restart policy is `no`, which is the Docker default. With a restart policy
of `always` or `on-failure`, Docker starts it again and the downtime is
short.

No HTTP call brings the service back. The lab starts the container from
outside, for example with `docker compose start faultline`. `docker stop`
from outside produces the same downtime without the crash log line.

During downtime the scrape fails. faultline exports nothing, and the `up`
series that Prometheus keeps for the scrape target goes to 0.

## 4. Faults

All controls are HTTP calls on port 8000. None needs a restart or a setting.

### 4.1 Seeded defects

The two seeded defects are rows in the seed data. They have no switch. A
defect shows when a request reaches its row and stops showing when those
requests stop.

| Id | On | Off | Measurements that change |
| --- | --- | --- | --- |
| D1 | `GET /products/3` | stop the requests | `http_requests_total{method="GET",path="/products/{product_id}",status="500"}`, `http_exceptions_total{type="ZeroDivisionError"}` |
| D2 | `POST /orders` with body `{"product_id": 4, "quantity": 1}` | stop the requests | `http_requests_total{method="POST",path="/orders",status="500"}`, `http_exceptions_total{type="TypeError"}` |

Each request adds one to each series in its row.

### 4.2 Chaos mode

| On | Off | Measurements that change |
| --- | --- | --- |
| `POST /chaos/enable`, optional JSON body with `failure_rate` (0.3), `error_status` (503), `extra_latency_ms` (0) | `POST /chaos/disable` | `faultline_chaos_enabled` is 1; a `failure_rate` share of shop requests is counted with the `error_status` and the raw path, for example `http_requests_total{method="GET",path="/products/1",status="503"}`; with `extra_latency_ms`, `http_request_duration_seconds_sum` grows by half of it per shop request on average |

Chaos mode acts on the shop endpoints only (`/products`, `/orders`).
`/health`, `/metrics`, `/chaos` and `/simulate` are not affected. A chaos
failure raises no exception, so `http_exceptions_total` does not change.
`GET /chaos` returns the current state.

### 4.3 Simulation endpoints

Each call is one event. Repeat the call to hold a rate; stop calling to end
it.

| Fault | On | Off | Measurements that change |
| --- | --- | --- | --- |
| Chosen status | `GET /simulate/status/503` (any code 200-599) | stop the requests | `http_requests_total{method="GET",path="/simulate/status/{code}",status="503"}` |
| Unhandled exception | `GET /simulate/exception?kind=runtime` (`runtime`, `key`, `zero`, `type`, `index`) | stop the requests | `http_requests_total{method="GET",path="/simulate/exception",status="500"}`, `http_exceptions_total{type="RuntimeError"}` (or `KeyError`, `ZeroDivisionError`, `TypeError`, `IndexError`) |
| Flaky answer | `GET /simulate/flaky?rate=0.5` | stop the requests | `http_requests_total{method="GET",path="/simulate/flaky",status="502"}` for a `rate` share of the calls |
| Slow answer | `GET /simulate/slow?seconds=2` (0-120) | stop the requests | `http_request_duration_seconds_sum{method="GET",path="/simulate/slow"}` grows by `seconds` per call |
| Held memory | `GET /simulate/memory?mb=100` (1-512 per call, 2048 MB in total) | `GET /simulate/memory/release` | `process_max_rss_bytes` rises and stays at its peak after the release |
| CPU burn | `GET /simulate/cpu?seconds=5` (0-60) | ends after `seconds` | none |
| Hang | `GET /simulate/hang` | the client closes the connection | none |
| Crash | `GET /simulate/crash?delay=0.3` (0.1-10) | start the container from outside | the scrape fails; after the start all counters are at zero and `process_uptime_seconds` starts again |

## 5. What the measurements do not show

- CPU burn and a hang change no faultline measurement. Each writes one log
  line (`event` is `cpu_burn` or `hang`). CPU use is visible only in the
  measurements of the container runtime.
- Memory that is held now is not exported. `process_max_rss_bytes` is a peak.
- A shop request that chaos mode rejects is counted under its raw path, so a
  rule on `path="/products/{product_id}"` does not see it.
- `POST /orders` uses stock and nothing puts stock back. Traffic that keeps
  ordering one product gets 409 when its stock is used up. Product 3 has no
  stock, so every order for it gets 409.
