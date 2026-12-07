# Incident LNX-303 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service` (dependency: `payments-backend.service`)

* **Symptoms:** Both `orders-api.service` and `payments-backend.service` reported `active (running)` in `systemd`, and `GET /health` returned `HTTP/1.0 200 OK` (`healthy`), but `GET /orders` failed with `HTTP/1.0 502 Bad Gateway` (`upstream unavailable: URLError`).

* **Root Cause:** Port configuration mismatch between the frontend and backend environment files. `/etc/orders-api/orders.env` configured `orders-api` to connect to `BACKEND_HOST=127.0.0.1` and `BACKEND_PORT=9090`, whereas `/etc/orders-api/backend.env` configured `payments-backend` with `BACKEND_PORT=9091`, causing it to listen on `0.0.0.0:9091` instead of `9090`.

* **Why `systemd` `active` does not guarantee system readiness:** For `Type=simple` units, `systemd` marks a service `active (running)` immediately after spawning the process, before the application binds its TCP socket and without verifying that it listens on the expected port or can reach downstream dependencies.

* **Fix:** Updated `/etc/orders-api/backend.env` to `BACKEND_PORT=9090` and restarted the services in dependency order (`payments-backend.service` first, then `orders-api.service`) without making unnecessary changes to the AWS network layer.

* **Verification:** `sudo ss -tlnp` confirmed `payments-backend` listening on `0.0.0.0:9090` and `orders-api` on `127.0.0.1:8080`. Both `GET /health` (`healthy`) and `GET /orders` (`order accepted: payment ok`) returned `HTTP/1.0 200 OK`.

## Diagnostic Commands & Outputs

### 1. Symptoms & Service Status (Before Fix)

```
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders

```

```
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain; charset=utf-8
Content-Length: 8

healthy

HTTP/1.0 502 Bad Gateway
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain; charset=utf-8
Content-Length: 31

upstream unavailable: URLError

```

```
systemctl is-active orders-api.service payments-backend.service

```

```
active
active

```

### 2. Listening Sockets, Configuration Files & TCP Verification (Before Fix)

```
sudo ss -tlnp

```

```
State   Recv-Q  Send-Q   Local Address:Port   Peer Address:Port Process
LISTEN  0       4096        127.0.0.54:53          0.0.0.0:*     users:(("systemd-resolve",pid=328,fd=17))
LISTEN  0       5              0.0.0.0:9091        0.0.0.0:*     users:(("python3",pid=2599,fd=3))
LISTEN  0       4096           0.0.0.0:22          0.0.0.0:*     users:(("sshd",pid=967,fd=3),("systemd",pid=1,fd=102))
LISTEN  0       4096     127.0.0.53%lo:53          0.0.0.0:*     users:(("systemd-resolve",pid=328,fd=15))
LISTEN  0       5            127.0.0.1:8080        0.0.0.0:*     users:(("python3",pid=2545,fd=3))
LISTEN  0       4096              [::]:22             [::]:*     users:(("sshd",pid=967,fd=4),("systemd",pid=1,fd=106))

```

```
cat /etc/orders-api/backend.env
cat /etc/orders-api/orders.env

```

```
BACKEND_PORT=9091

ORDERS_BIND_PORT=8080
BACKEND_HOST=127.0.0.1
BACKEND_PORT=9090
CHECK_UPSTREAM_DNS=0

```

```
curl -v http://127.0.0.1:9090/fulfill
curl -i http://127.0.0.1:9091/fulfill

```

```
*   Trying 127.0.0.1:9090...
* connect to 127.0.0.1 port 9090 from 127.0.0.1 port 38638 failed: Connection refused
* Failed to connect to 127.0.0.1 port 9090 after 0 ms: Couldn't connect to server
* Closing connection
curl: (7) Failed to connect to 127.0.0.1 port 9090 after 0 ms: Couldn't connect to server

HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Length: 11

payment ok

```

### 3. Permanent Fix & Ordered Restart

```
sudo sed -i 's/^BACKEND_PORT=9091$/BACKEND_PORT=9090/' /etc/orders-api/backend.env
cat /etc/orders-api/backend.env
sudo systemctl restart payments-backend.service
sudo systemctl restart orders-api.service

```

```
BACKEND_PORT=9090

```

### 4. Verification (Listening Sockets & End-to-End Flow)

```
systemctl is-active payments-backend.service orders-api.service
sudo ss -tlnp | grep -E '8080|9090|9091'
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders

```

```
active
active
LISTEN 0      5            0.0.0.0:9090      0.0.0.0:*    users:(("python3",pid=2885,fd=3))
LISTEN 0      5          127.0.0.1:8080      0.0.0.0:*    users:(("python3",pid=2891,fd=3))

HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain; charset=utf-8
Content-Length: 8

healthy

HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain; charset=utf-8
Content-Length: 27

order accepted: payment ok

```

## Additional Questions

1. **What does `LISTEN` mean in `ss -lntp`?**
   It indicates that a process has created a TCP socket, bound it to a specific local IP address and port (`bind()`), and called `listen()`, meaning the kernel is actively accepting incoming TCP connections (`SYN`/`SYN-ACK` handshake) on that endpoint.

2. **How does binding to `127.0.0.1` differ from binding to `0.0.0.0`?**

   * **`127.0.0.1` (loopback):** Accepts connections only from processes running locally on the same host; external hosts cannot connect to it.

   * **`0.0.0.0` (IPv4 wildcard):** Accepts connections on all IPv4 network interfaces on the host (both `lo` and external interfaces like `ens5`), subject to host firewall and cloud security group rules.

3. **Why is `systemd` `active` not a sufficient health check?**
   `systemd` only verifies that the process PID is alive. It does not check whether the application has finished binding its TCP port, is deadlocked, serves valid HTTP responses, or can connect to required downstream dependencies.

4. **When is a connection failure caused by a port mismatch versus a firewall?**

   * **Port mismatch / no listener:** `ss -tlnp` shows no process in `LISTEN` state on the target port, and the kernel immediately returns a TCP `RST` (`Connection refused`).

   * **Firewall block:** A process is shown in `LISTEN` state in `ss -tlnp`, but connections either hang until timeout (firewall `DROP`) or fail immediately with `Connection refused` while packet counters increment on a firewall `REJECT` rule.

5. **How can port configuration mismatches be detected automatically?**
   Derive both producer and consumer port settings from a single source of truth in configuration management/IaC (e.g., a shared Ansible/Terraform variable), validate configuration consistency in CI/CD, and run deep readiness/smoke tests (`GET /orders`) rather than shallow liveness checks (`/health`) after deployments.