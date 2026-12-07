# Incident LNX-301 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service` (dependency: `payments-backend.service`)

* **Symptoms:** The `/health` endpoint returns `HTTP/1.0 200 OK` (`healthy`), but `GET /orders` fails with `HTTP/1.0 502 Bad Gateway` (`upstream unavailable: gaierror`).

* **Root Cause:** A `systemd-resolved` drop-in override file (`/etc/systemd/resolved.conf.d/99-training-network.conf`) forced the global DNS server to a non-existent address (`DNS=127.0.0.2`), cleared fallback servers (`FallbackDNS=`), and routed all domain queries (`Domains=~.`) to it. As a result, `systemd-resolved` ignored the working VPC DNS server (`172.31.0.2` on `ens5`), causing DNS queries through the local stub (`127.0.0.53`) to return `SERVFAIL` and preventing `orders-api` from resolving its backend dependency.

* **Fix:** Removed the faulty drop-in file (`sudo rm -f /etc/systemd/resolved.conf.d/99-training-network.conf`) and restarted `systemd-resolved`, restoring the default DHCP/VPC resolver (`172.31.0.2`) without modifying application code or disabling validation.

* **Verification:** `resolvectl status` confirmed `127.0.0.2` was removed from `Global` and `172.31.0.2` remained active on `ens5`. `dig +short example.com` returned valid A records, `GET /orders` returned `HTTP/1.0 200 OK` (`order accepted: payment ok`) both before and after restarting `systemd-resolved`, and `python3 labctl.py check lnx-301` passed (`rc=0`, `HTTP checks passed`).

## Diagnostic Commands & Outputs

### 1. Symptoms & Service Logs (Before Fix)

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

upstream unavailable: gaierror

```

```
journalctl -u orders-api.service -n 10 --no-pager -o cat

```

```
Started orders-api.service - Training orders API.
127.0.0.1 - - "GET /health HTTP/1.1" 200 -
127.0.0.1 - - "GET /orders HTTP/1.1" 502 -

```

### 2. Resolver Configuration & DNS Diagnostics (Before Fix)

```
resolvectl status
ls -la /etc/systemd/resolved.conf.d/
cat /etc/systemd/resolved.conf.d/99-training-network.conf
grep '^hosts:' /etc/nsswitch.conf

```

```
Global
         Protocols: -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
  resolv.conf mode: stub
Current DNS Server: 127.0.0.2
       DNS Servers: 127.0.0.2
        DNS Domain: ~.

Link 2 (ens5)
    Current Scopes: DNS
         Protocols: +DefaultRoute -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
Current DNS Server: 172.31.0.2
       DNS Servers: 172.31.0.2
        DNS Domain: eu-central-1.compute.internal

-rw-r--r-- 1 root root 48 99-training-network.conf

[Resolve]
DNS=127.0.0.2
FallbackDNS=
Domains=~.

hosts:          files dns

```

```
dig +time=2 +tries=1 example.com
dig +time=2 +tries=1 @172.31.0.2 example.com +short

```

```
; <<>> DiG 9.18.39-0ubuntu0.24.04.9-Ubuntu <<>> +time=2 +tries=1 example.com
;; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 30367
;; flags: qr aa rd ra; QUERY: 1, ANSWER: 0, AUTHORITY: 0, ADDITIONAL: 1
;; QUESTION SECTION:
;example.com.                   IN      A
;; SERVER: 127.0.0.53#53(127.0.0.53) (UDP)

172.66.147.243
104.20.23.154

```

*(Direct query to VPC DNS `172.31.0.2` succeeded immediately, ruling out IP network connectivity issues and isolating the fault to the host resolver configuration.)*

### 3. Permanent Fix

```
sudo rm -f /etc/systemd/resolved.conf.d/99-training-network.conf
sudo systemctl restart systemd-resolved
resolvectl status

```

```
Global
         Protocols: -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
  resolv.conf mode: stub

Link 2 (ens5)
    Current Scopes: DNS
         Protocols: +DefaultRoute -LLMNR -mDNS -DNSOverTLS DNSSEC=no/unsupported
       DNS Servers: 172.31.0.2
        DNS Domain: eu-central-1.compute.internal

```

### 4. Verification (DNS, `/orders`, Resolver Restart & `labctl check`)

```
dig +short example.com
curl -i http://127.0.0.1:8080/orders
sudo systemctl restart systemd-resolved
sleep 1
curl -i http://127.0.0.1:8080/orders

```

```
104.20.23.154
172.66.147.243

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

```

```
python3 labctl.py check lnx-301

```

```
3.79.40.152 | CHANGED | rc=0 >>
HTTP checks passed
HTTP smoke test passed. Instructor should still evaluate persistence and RCA.

```

## Monitoring & Early Detection Proposal

* **Deep readiness / synthetic checks:** Monitor `/orders` (or a dedicated readiness endpoint that verifies downstream dependencies) via Prometheus Blackbox Exporter, rather than relying solely on shallow `/health` liveness checks.

* **DNS & configuration drift alerting:** Export DNS lookup latency and `SERVFAIL`/`NXDOMAIN` error rates, and monitor unauthorized or unexpected changes to `/etc/systemd/resolved.conf.d/` and `/etc/resolv.conf` using `auditd` or configuration management drift detection.

## Additional Questions

1. **How do DNS, `/etc/hosts`, and NSS differ?**

   * **`/etc/hosts`** is a static, local file mapping IP addresses to hostnames on a single machine.

   * **DNS** is a distributed, hierarchical network service that resolves domain names into records (`A`, `AAAA`, `SRV`, etc.).

   * **NSS (Name Service Switch, `/etc/nsswitch.conf`)** is the `glibc` mechanism that defines the lookup order used by applications (e.g., `hosts: files dns` checks `/etc/hosts` before querying DNS).

2. **What do `dig`, `resolvectl`, and `getent` inspect, and why can their answers differ?**

   * **`dig`** queries a DNS server directly (from `/etc/resolv.conf` or `@IP`), bypassing `/etc/hosts` and NSS.

   * **`resolvectl`** queries `systemd-resolved` directly, showing per-interface DNS servers, routing domains, and stub cache state.

   * **`getent hosts`** uses the full NSS path just like most applications, consulting `/etc/hosts` and DNS in order. Their answers can differ when an entry exists only in `/etc/hosts` (`getent` resolves it, `dig` does not) or when `dig` targets an upstream server directly (`@172.31.0.2`), bypassing a broken local stub (`127.0.0.53`).

3. **Does a successful `ping` by IP address prove that DNS works?**
   No. `ping <IP>` only verifies Layer 3 (IP/ICMP) reachability and routing. When DNS is broken, IP-based `ping` and SSH connections still succeed while hostname-based requests fail.

4. **How do you distinguish `SERVFAIL`, `NXDOMAIN`, and a resolver timeout?**

   * **`SERVFAIL`:** The resolver responded immediately but failed to obtain a valid answer from upstream (e.g., unreachable upstream `127.0.0.2`, DNSSEC failure, or authoritative server error).

   * **`NXDOMAIN`:** The resolver and authoritative server are working properly, and the queried domain officially does not exist.

   * **Timeout (`connection timed out; no servers could be reached`):** No DNS response packet arrived at all (e.g., firewall dropping UDP/TCP 53, missing route, or DNS daemon not listening).

5. **How can you avoid losing administrative access while fixing DNS?**
   Connect over SSH using the host's IP address rather than a DNS hostname, keep an active `sudo` SSH session open while applying and testing changes, avoid modifying firewall/routing rules simultaneously, and verify resolver health (`resolvectl status`, `dig`) before disconnecting.