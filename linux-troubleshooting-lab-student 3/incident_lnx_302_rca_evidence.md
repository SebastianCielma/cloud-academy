# Incident LNX-302 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service` (dependency: `payments-backend.service`)

* **Symptoms:** The `/health` endpoint returns `HTTP/1.0 200 OK` (`healthy`), but `GET /orders` fails with `HTTP/1.0 502 Bad Gateway` (`upstream unavailable: URLError`), even though `payments-backend.service` is running and listening on port `9090`.

* **Root Cause:** A local firewall rule in the `INPUT` chain (`iifname "lo" tcp dport 9090 reject`) explicitly rejected incoming TCP traffic to port `9090` on the loopback interface (`lo`) with `icmp-port-unreachable`, blocking internal communication between `orders-api` and `payments-backend`.

* **Fix:** Removed only the offending rule (`sudo iptables -D INPUT 1`), keeping all other firewall chains, policies, and SSH access intact without globally disabling the firewall.

* **Verification:** Direct requests to `http://127.0.0.1:9090/fulfill`, `http://127.0.0.1:8080/health`, and `http://127.0.0.1:8080/orders` all returned `HTTP/1.0 200 OK` (`order accepted: payment ok`), and `ssh`, `orders-api.service`, and `payments-backend.service` remained `active`.

## Diagnostic Commands & Outputs

### 1. Symptoms, Service Status & Listening Ports (Before Fix)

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
sudo ss -tlnp

```

```
State   Recv-Q  Send-Q   Local Address:Port   Peer Address:Port Process
LISTEN  0       5            127.0.0.1:8080        0.0.0.0:*     users:(("python3",pid=2537,fd=3))
LISTEN  0       4096     127.0.0.53%lo:53          0.0.0.0:*     users:(("systemd-resolve",pid=340,fd=15))
LISTEN  0       4096        127.0.0.54:53          0.0.0.0:*     users:(("systemd-resolve",pid=340,fd=17))
LISTEN  0       5              0.0.0.0:9090        0.0.0.0:*     users:(("python3",pid=2330,fd=3))
LISTEN  0       4096           0.0.0.0:22          0.0.0.0:*     users:(("sshd",pid=926,fd=3),("systemd",pid=1,fd=167))
LISTEN  0       4096              [::]:22             [::]:*     users:(("sshd",pid=926,fd=4),("systemd",pid=1,fd=168))

```

### 2. Firewall Rules & Protocol-Level Proof (Before Fix)

```
sudo iptables -L -n -v --line-numbers
sudo nft list ruleset

```

```
Chain INPUT (policy ACCEPT 1103 packets, 887K bytes)
num   pkts bytes target     prot opt in     out     source               destination
1        2   120 REJECT     6    --  lo     *       0.0.0.0/0            0.0.0.0/0            tcp dpt:9090 reject-with icmp-port-unreachable

Chain FORWARD (policy ACCEPT 0 packets, 0 bytes)
num   pkts bytes target     prot opt in     out     source               destination

Chain OUTPUT (policy ACCEPT 0 packets, 0 bytes)
num   pkts bytes target     prot opt in     out     source               destination

table ip filter {
	chain INPUT {
		type filter hook input priority filter; policy accept;
		iifname "lo" tcp dport 9090 counter packets 2 bytes 120 reject
	}
}

```

```
curl -v http://127.0.0.1:9090/fulfill
sudo iptables -L INPUT -n -v --line-numbers

```

```
*   Trying 127.0.0.1:9090...
* connect to 127.0.0.1 port 9090 from 127.0.0.1 port 58484 failed: Connection refused
* Failed to connect to 127.0.0.1 port 9090 after 0 ms: Couldn't connect to server
* Closing connection
curl: (7) Failed to connect to 127.0.0.1 port 9090 after 0 ms: Couldn't connect to server

Chain INPUT (policy ACCEPT 1360 packets, 905K bytes)
num   pkts bytes target     prot opt in     out     source               destination
1        3   180 REJECT     6    --  lo     *       0.0.0.0/0            0.0.0.0/0            tcp dpt:9090 reject-with icmp-port-unreachable

```

*(The immediate `Connection refused` after `0 ms` combined with the packet counter incrementing from `2` to `3` proved at the TCP/ICMP level that the local firewall actively rejected traffic before it reached the listening backend socket.)*

### 3. Permanent Fix

```
sudo iptables -D INPUT 1
sudo iptables -L -n -v --line-numbers

```

```
Chain INPUT (policy ACCEPT 1546 packets, 919K bytes)
num   pkts bytes target     prot opt in     out     source               destination

Chain FORWARD (policy ACCEPT 0 packets, 0 bytes)
num   pkts bytes target     prot opt in     out     source               destination

Chain OUTPUT (policy ACCEPT 0 packets, 0 bytes)
num   pkts bytes target     prot opt in     out     source               destination

```

### 4. Verification (Backend, Frontend & SSH)

```
curl -i http://127.0.0.1:9090/fulfill
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders
systemctl is-active ssh orders-api.service payments-backend.service

```

```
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

active
active
active

```

## Regression Control & Firewall Change Documentation

* **Minimal regression control:** Run an automated end-to-end smoke test against `GET /orders` (verifying full frontend-to-backend flow, not just `/health`) after every firewall change, paired with alerting on sudden spikes in `REJECT`/`DROP` packet counters.

* **Change documentation:** Manage firewall rules exclusively as code (e.g., `nftables.conf`, `ufw`, or Ansible roles in Git) with mandatory pull request reviews, ticket references, and inline rule comments (`--comment`) explaining the purpose of each rule instead of ad-hoc manual edits.

## Additional Questions

1. **How do you distinguish `connection refused` from a timeout?**

   * **`Connection refused`** fails immediately (`0 ms`) because the target actively rejects the connection — either with a TCP `RST` (no process listening on the port) or an ICMP `port-unreachable`/`admin-prohibited` response (firewall `REJECT` rule).

   * **Timeout (`Connection timed out`)** fails only after the connection timer expires because TCP `SYN` packets receive no response at all — typically caused by a firewall `DROP` rule, missing route, or unreachable host.

2. **Why does an open listening port not guarantee service reachability?**
   A `LISTEN` socket in `ss -tlnp` only proves the application is bound in kernel space. Traffic can still be blocked earlier by host firewalls (`iptables`/`nftables`), cloud security groups/NACLs, an incorrect bind address (`127.0.0.1` vs `0.0.0.0`), or routing issues.

3. **How do the `INPUT`, `OUTPUT`, and `FORWARD` chains differ?**

   * **`INPUT`** filters packets destined for the local host itself (including loopback traffic to `127.0.0.1`).

   * **`OUTPUT`** filters packets originating from local processes on the host.

   * **`FORWARD`** filters transit packets routed through the host to another destination (e.g., when acting as a router or container/VM gateway).

4. **What does filtering on the `lo` interface affect?**
   The `lo` (loopback) interface carries all local network-based IPC on the host, including the local DNS stub (`127.0.0.53`), local databases, reverse proxies, and microservices communicating over `127.0.0.1`. Blocking `lo` breaks internal host communication even while all processes remain healthy.

5. **Why is disabling the entire firewall a bad remediation?**
   Flushing all rules or stopping the firewall removes all network protections on external interfaces, exposing administrative services, internal ports, and databases to untrusted networks and violating security compliance policies.