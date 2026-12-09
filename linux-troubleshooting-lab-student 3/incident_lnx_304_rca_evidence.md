# Incident LNX-304 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service` (dependency: `payments-backend.service` running inside the `lab-backend` network namespace)
* **Symptoms:** `GET /health` returned `HTTP/1.0 200 OK` (`healthy`), but `GET /orders` failed with `HTTP/1.0 502 Bad Gateway` (`upstream unavailable: URLError`), even though `payments-backend` was healthy and listening inside its isolated network namespace.
* **Root Cause:** A more specific host route (`blackhole 10.77.0.2`, `/32`) in the main routing table overrode the subnet route `10.77.0.0/30 dev veth-lab` via Longest Prefix Match, causing the Linux kernel to drop all packets destined for `10.77.0.2` before they reached the `veth-lab` interface.
* **Fix:** Removed only the offending blackhole route (`sudo ip route del blackhole 10.77.0.2`) without removing the `lab-backend` namespace, modifying the `veth` pair, or touching the EC2 default route (`default via 172.31.0.1 dev ens5`).
* **Verification:** `ip route get 10.77.0.2` resolved to `dev veth-lab src 10.77.0.1`. Requests to `http://10.77.0.2:9090/fulfill`, `GET /health`, and `GET /orders` (`order accepted: payment ok`) all returned `HTTP/1.0 200 OK` both before and after restarting `payments-backend.service` and `orders-api.service`. `ssh` remained active, and `python3 labctl.py check lnx-304` passed (`rc=0`, `HTTP checks passed`).

## Diagnostic Commands & Outputs

### 1. Symptoms, Configuration & Host Network State (Before Fix)

```bash
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders
cat /etc/orders-api/orders.env
```

```text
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

ORDERS_BIND_PORT=8080
BACKEND_HOST=10.77.0.2
BACKEND_PORT=9090
CHECK_UPSTREAM_DNS=0
```

```bash
ip netns list
ip -br a
ip route show
```

```text
lab-backend (id: 0)

lo               UNKNOWN        127.0.0.1/8 ::1/128
ens5             UP             172.31.7.148/20 metric 100
veth-lab@if3     UP             10.77.0.1/30

default via 172.31.0.1 dev ens5 proto dhcp src 172.31.7.148 metric 100
10.77.0.0/30 dev veth-lab proto kernel scope link src 10.77.0.1
blackhole 10.77.0.2
172.31.0.0/20 dev ens5 proto kernel scope link src 172.31.7.148 metric 100
172.31.0.1 dev ens5 proto dhcp scope link src 172.31.7.148 metric 100
172.31.0.2 dev ens5 proto dhcp scope link src 172.31.7.148 metric 100
```

### 2. Route Lookup, Host TCP Test & Namespace Verification (Before Fix)

```bash
ip route get 10.77.0.2
curl -v --max-time 3 http://10.77.0.2:9090/fulfill
```

```text
RTNETLINK answers: Invalid argument

*   Trying 10.77.0.2:9090...
* Immediate connect fail for 10.77.0.2: Invalid argument
* Failed to connect to 10.77.0.2 port 9090 after 0 ms: Couldn't connect to server
* Closing connection
curl: (7) Failed to connect to 10.77.0.2 port 9090 after 0 ms: Couldn't connect to server
```

```bash
sudo ip netns exec lab-backend ip -br a
sudo ip netns exec lab-backend ip route show
sudo ip netns exec lab-backend ss -tlnp
sudo ip netns exec lab-backend curl -i http://10.77.0.2:9090/fulfill
```

```text
lo               UNKNOWN        127.0.0.1/8 ::1/128
veth-back@if4    UP             10.77.0.2/30

10.77.0.0/30 dev veth-back proto kernel scope link src 10.77.0.2

State         Recv-Q        Send-Q               Local Address:Port               Peer Address:Port       Process
LISTEN        0             5                          0.0.0.0:9090                    0.0.0.0:*           users:(("python3",pid=2389,fd=3))

HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Length: 11

payment ok
```

*(The backend was healthy and reachable inside `lab-backend`, while `ip route get 10.77.0.2` and `curl` on the host failed immediately with `Invalid argument`, proving the failure was caused by the host's `blackhole 10.77.0.2` route.)*

### 3. Minimal Routing Fix

```bash
sudo ip route del blackhole 10.77.0.2
ip route show
ip route get 10.77.0.2
```

```text
default via 172.31.0.1 dev ens5 proto dhcp src 172.31.7.148 metric 100
10.77.0.0/30 dev veth-lab proto kernel scope link src 10.77.0.1
172.31.0.0/20 dev ens5 proto kernel scope link src 172.31.7.148 metric 100
172.31.0.1 dev ens5 proto dhcp scope link src 172.31.7.148 metric 100
172.31.0.2 dev ens5 proto dhcp scope link src 172.31.7.148 metric 100

10.77.0.2 dev veth-lab src 10.77.0.1 uid 1000
    cache
```

### 4. Verification (End-to-End Flow, Service Restart, SSH & `labctl check`)

```bash
curl -i http://10.77.0.2:9090/fulfill
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders
sudo systemctl restart payments-backend.service orders-api.service
sleep 1
curl -i http://127.0.0.1:8080/orders
systemctl is-active ssh payments-backend.service orders-api.service
```

```text
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Length: 11

payment ok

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

HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain; charset=utf-8
Content-Length: 27

order accepted: payment ok

active
active
active
```

```bash
ANSIBLE_HOST_KEY_CHECKING=False python3 labctl.py check lnx-304
```

```text
3.70.180.107 | CHANGED | rc=0 >>
HTTP checks passed
HTTP smoke test passed. Instructor should still evaluate persistence and RCA.
```

## Additional Questions

1. **What does Longest Prefix Match mean in IP routing?**
   When multiple routing table entries match a destination IP address, the kernel always selects the route with the longest subnet mask (the most specific match). Therefore, `blackhole 10.77.0.2` (`/32`) takes precedence over both `10.77.0.0/30` and the default route (`0.0.0.0/0`).

2. **How does `ip route get` work, and how does it differ from `ip route show`?**
   * `ip route show` prints the static contents of the routing table without evaluating policy routing rules (`ip rule`) or resolving a specific destination.
   * `ip route get <IP>` queries the kernel's actual routing decision for a given destination, accounting for `ip rule`, Longest Prefix Match, metrics, and output interface (immediately revealing `Invalid argument` for a `blackhole` route).

3. **What are Linux network namespaces and `veth` pairs used for?**
   * **Network namespaces (`netns`)** isolate the Linux network stack so each namespace has its own interfaces, IP addresses, routing tables, sockets, and firewall rules (the foundation of container networking).
   * **`veth` (Virtual Ethernet)** pairs act as a virtual patch cable connecting two namespaces — one end lives on the host (`veth-lab`) and the other inside the isolated namespace (`veth-back`), enabling controlled communication between them.

4. **How do you distinguish a routing issue from firewall filtering?**
   * **Routing issue:** `ip route get <IP>` returns an error (`Invalid argument` for `blackhole`, `Network is unreachable` for a missing route) or selects the wrong egress interface; packets never reach the target interface and firewall counters do not increment.
   * **Firewall filtering:** `ip route get <IP>` resolves a valid route and interface, while packet counters increment on a `DROP` (timeout) or `REJECT` (`Connection refused`) rule in `iptables`/`nftables`.

5. **Why would modifying the default route on EC2 be risky?**
   The default route (`default via 172.31.0.1 dev ens5`) handles all traffic leaving the local VPC subnet, including SSH return traffic, AWS API access, and internet connectivity. Removing or misconfiguring it immediately locks out administrative SSH access to the EC2 instance.