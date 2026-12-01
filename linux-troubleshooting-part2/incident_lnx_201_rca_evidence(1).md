# Incident LNX-201 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service`

* **Symptoms:** The service responds normally to `/health`, but calling `/work` drops the connection (`curl: (52) Empty reply from server`) and triggers a `systemd` service restart.

* **Root Cause:** The `systemd` drop-in `/etc/systemd/system/orders-api.service.d/memory.conf` enforced a hard cgroup v2 limit of `MemoryMax=65M`, whereas the `/work` endpoint in `/opt/orders-api/app.py` allocates `110 MiB` (`bytearray(110 * 1024 * 1024)`) plus \~`10 MiB` of Python runtime overhead (\~`120 MiB` peak). Host RAM was abundant (`1.5 GiB` available), confirming a cgroup-level OOM rather than host-wide memory exhaustion.

* **Fix:** Updated `/etc/systemd/system/orders-api.service.d/memory.conf` to `MemoryHigh=192M` and `MemoryMax=256M` (preserving memory protection), ran `systemctl daemon-reload`, and restarted `orders-api.service`.

* **Verification:** Executed 3 consecutive `GET /work` requests — all 3 returned `HTTP/1.0 200 OK` (`allocated 115343360 bytes`) with `oom 0` and `oom_kill 0` in `memory.events`. Verified persistence after a full service restart (`peak: 119.7M`, `max: 256.0M`).

## Diagnostic Commands & Outputs

### 1. Host RAM, Service Configuration & cgroup v2 Limits

```
free -h

```

```
               total        used        free      shared  buff/cache   available
Mem:           1.9Gi       400Mi       1.0Gi       2.7Mi       638Mi       1.5Gi
Swap:             0B          0B          0B

```

```
systemctl cat orders-api.service

```

```
# /etc/systemd/system/orders-api.service
[Unit]
Description=Training orders API
After=network.target
[Service]
Type=simple
User=ubuntu
EnvironmentFile=/etc/orders-api/orders.env
ExecStart=/usr/bin/python3 /opt/orders-api/app.py
Restart=on-failure
RestartSec=2
LimitNOFILE=256
[Install]
WantedBy=multi-user.target

# /etc/systemd/system/orders-api.service.d/memory.conf
[Service]
MemoryMax=65M

```

```
systemctl show orders-api.service -p MemoryMax -p MemoryHigh -p MemoryCurrent -p DropInPaths

```

```
MemoryCurrent=9560064
MemoryHigh=infinity
MemoryMax=68157440
DropInPaths=/etc/systemd/system/orders-api.service.d/memory.conf

```

### 2. Reproducing the Failure & OOM Evidence

```
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/work

```

```
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 16

{"status":"ok"}

curl: (52) Empty reply from server

```

```
journalctl -u orders-api.service -n 10 --no-pager -o cat

```

```
orders-api.service: A process of this unit has been killed by the OOM killer.
orders-api.service: Main process exited, code=killed, status=9/KILL
orders-api.service: Failed with result 'oom-kill'.

```

```
sudo dmesg | grep -iE 'oom|killed|orders-api' | tail -n 5

```

```
Memory cgroup stats for /system.slice/orders-api.service:
oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),cpuset=/,mems_allowed=0,oom_memcg=/system.slice/orders-api.service,task_memcg=/system.slice/orders-api.service,task=python3,pid=2371,uid=1000
Memory cgroup out of memory: Killed process 2371 (python3) total-vm:215944kB, anon-rss:66248kB, file-rss:10644kB, shmem-rss:0kB, UID:1000 pgtables:224kB oom_score_adj:0

```

### 3. Application Code Inspection

```
grep -n -C 5 "/work" /opt/orders-api/app.py

```

```
17:        elif self.path == '/work':
18-            # Deliberately memory-intensive endpoint, safe under service cgroup limit.
19-            data = bytearray(110 * 1024 * 1024)
20-            for idx in range(0, len(data), 4096): data[idx] = 1
21-            body = ('allocated %d bytes\n' % len(data)).encode()

```

### 4. Permanent Fix

```
sudo tee /etc/systemd/system/orders-api.service.d/memory.conf >/dev/null <<'EOF'
[Service]
MemoryHigh=192M
MemoryMax=256M
EOF
sudo systemctl daemon-reload
sudo systemctl restart orders-api.service
systemctl show orders-api.service -p MemoryHigh -p MemoryMax -p ActiveState

```

```
MemoryHigh=201326592
MemoryMax=268435456
ActiveState=active

```

### 5. Verification (3x `/work` Requests & Post-Restart Persistence)

```
for i in 1 2 3; do
  echo "=== Request $i ==="
  curl -s -i http://127.0.0.1:8080/work
done
cat /sys/fs/cgroup/system.slice/orders-api.service/memory.events

```

```
=== Request 1 ===
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 26

allocated 115343360 bytes
=== Request 2 ===
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 26

allocated 115343360 bytes
=== Request 3 ===
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 26

allocated 115343360 bytes
low 0
high 0
max 0
oom 0
oom_kill 0
oom_group_kill 0
sock_throttled 0

```

```
sudo systemctl restart orders-api.service
sleep 1
curl -s -i http://127.0.0.1:8080/work
systemctl status orders-api.service --no-pager

```

```
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 26

allocated 115343360 bytes
● orders-api.service - Training orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled; preset: enabled)
    Drop-In: /etc/systemd/system/orders-api.service.d
             └─memory.conf
     Active: active (running)
   Main PID: 2562 (python3)
      Tasks: 2 (limit: 1753)
     Memory: 47.7M (high: 192.0M max: 256.0M available: 146.2M peak: 119.7M)
        CPU: 148ms
     CGroup: /system.slice/orders-api.service
             └─2562 /usr/bin/python3 /opt/orders-api/app.py

```

## Monitoring Proposal

* **Metrics collection:** Export cgroup v2 metrics (`memory.current`, `memory.peak`, `memory.events` counters: `high`, `max`, `oom`, `oom_kill`) via Prometheus `node_exporter` / `systemd_exporter` or `cAdvisor`.

* **Warning alert:** Trigger when `memory.current / MemoryMax > 80%` or when `increase(memory.events[high]) > 0` to catch memory pressure and throttling before an OOM kill occurs.

* **Critical alert:** Trigger when `increase(memory.events[oom_kill]) > 0` or when `systemd` logs a service restart with result `oom-kill`.

## Additional Questions

1. **How do you distinguish a system-wide OOM from a cgroup-limit OOM?**
   In `dmesg`, a system-wide OOM reports `constraint=CONSTRAINT_NONE` (or `CONSTRAINT_CPUSET`) alongside exhausted host RAM/swap in `free -h`. A cgroup-limit OOM reports `constraint=CONSTRAINT_MEMCG`, explicitly names the offending cgroup (`oom_memcg=/system.slice/<service>`), and increments `oom` / `oom_kill` in `/sys/fs/cgroup/.../memory.events` even when the host has plenty of available RAM.

2. **What do `MemoryMax` and `memory.events` mean in `systemd`/cgroup v2?**
   `MemoryMax` sets a hard memory usage limit for a cgroup; if the workload exceeds it and the kernel cannot reclaim enough memory, the OOM killer terminates processes within that cgroup. `memory.events` exposes cumulative kernel counters (`low`, `high`, `max`, `oom`, `oom_kill`) that track memory pressure, throttling, and OOM kills for the cgroup.

3. **Why does adding more host RAM not always solve the problem?**
   When a service is constrained by a cgroup limit (`MemoryMax`), the kernel enforces that per-service ceiling regardless of how much free physical RAM is available on the host.