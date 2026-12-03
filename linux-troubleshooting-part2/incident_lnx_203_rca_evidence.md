# Incident LNX-203 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service`

* **Symptoms:** The `/health` endpoint returns `HTTP/1.0 200 OK`, but `GET /orders` fails with `HTTP/1.0 507 Insufficient Storage` (`storage unavailable: [Errno 28] No space left on device: '/srv/orders-data/orders.log'`), even though `df -hT` reports `16M` free (`0%` block usage) on `/srv/orders-data`.

* **Root Cause:** The dedicated `tmpfs` filesystem mounted at `/srv/orders-data` (`size=16384k,nr_inodes=128`) had 100% of its inode budget exhausted (`128/128`, `IFree: 0`) by 127 zero-byte files (`file-1` through `file-127`) plus the directory itself, preventing the application from creating `/srv/orders-data/orders.log`.

* **Fix:** Removed only the `file-*` test files (`sudo find /srv/orders-data -maxdepth 1 -type f -name 'file-*' -delete`), preserving system and other service data.

* **Verification:** Inode usage dropped from `128/128` (`100%`) to `1/128` (`1%`). Executed 12 consecutive `GET /orders` requests — `12/12` returned `HTTP 200` (`Errors: 0`), creating `/srv/orders-data/orders.log` (`12` lines, `IUsed: 2/128`, `2%`). Verified persistence after `systemctl restart orders-api.service` (13th order recorded).

## Diagnostic Commands & Outputs

### 1. Endpoints, Block Usage vs. Inode Usage

```
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders
```

```
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 16

{"status":"ok"}

HTTP/1.0 507 Insufficient Storage
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 87

storage unavailable: [Errno 28] No space left on device: '/srv/orders-data/orders.log'
```

```
df -hT /srv/orders-data
df -i /srv/orders-data
```

```
Filesystem     Type   Size  Used Avail Use% Mounted on
tmpfs          tmpfs   16M     0   16M   0% /srv/orders-data

Filesystem     Inodes IUsed IFree IUse% Mounted on
tmpfs             128   128     0  100% /srv/orders-data
```

### 2. Locating the Inode-Exhausting Directory & Files

```
find /srv/orders-data -maxdepth 2 -type d -exec sh -c 'echo "$(find "$1" -maxdepth 1 | wc -l) $1"' _ {} \; | sort -rn
findmnt /srv/orders-data
ls -la /srv/orders-data | head -n 10
ls -1 /srv/orders-data | wc -l
```

```
128 /srv/orders-data

TARGET           SOURCE FSTYPE OPTIONS
/srv/orders-data tmpfs  tmpfs  rw,relatime,size=16384k,nr_inodes=128,mode=777,inode64

total 4
drwxrwxrwx 2 root root 2580 .
drwxr-xr-x 3 root root 4096 ..
-rw-r--r-- 1 root root    0 file-1
-rw-r--r-- 1 root root    0 file-10
-rw-r--r-- 1 root root    0 file-100
-rw-r--r-- 1 root root    0 file-101
-rw-r--r-- 1 root root    0 file-102
-rw-r--r-- 1 root root    0 file-103

127
```

### 3. Permanent Fix & Inode Measurement After Cleanup

```
sudo find /srv/orders-data -maxdepth 1 -type f -name 'file-*' -delete
df -i /srv/orders-data
df -hT /srv/orders-data
ls -la /srv/orders-data
```

```
Filesystem     Inodes IUsed IFree IUse% Mounted on
tmpfs             128     1   127    1% /srv/orders-data

Filesystem     Type   Size  Used Avail Use% Mounted on
tmpfs          tmpfs   16M     0   16M   0% /srv/orders-data

total 4
drwxrwxrwx 2 root root   40 .
drwxr-xr-x 3 root root 4096 ..
```

### 4. Verification (12x `/orders` Requests & Post-Restart Persistence)

```
OK=0; FAIL=0
for i in $(seq 1 12); do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8080/orders)
  if [ "$CODE" = "200" ]; then OK=$((OK+1)); else FAIL=$((FAIL+1)); fi
done
echo "HTTP 200: $OK | Errors: $FAIL"
wc -l /srv/orders-data/orders.log
df -i /srv/orders-data
```

```
HTTP 200: 12 | Errors: 0
12 /srv/orders-data/orders.log

Filesystem     Inodes IUsed IFree IUse% Mounted on
tmpfs             128     2   126    2% /srv/orders-data
```

```
sudo systemctl restart orders-api.service
sleep 1
systemctl is-active orders-api.service
curl -i http://127.0.0.1:8080/orders
wc -l /srv/orders-data/orders.log
```

```
active
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 16

{"status":"ok"}
13 /srv/orders-data/orders.log
```

## Monitoring & Prevention Proposal

* **Per-mount inode monitoring:** Export `node_filesystem_files` and `node_filesystem_files_free` via Prometheus `node_exporter` for every mount point. Trigger **Warning** at `> 75%` inode usage and **Critical** at `> 90%` (or when `predict_linear()` forecasts exhaustion within 4 hours).
* **Automated cleanup & retention:** Enforce TTL-based cleanup for temporary/spool directories using `systemd-tmpfiles` or a scheduled `systemd` timer, and avoid one-file-per-event storage patterns in favor of append-only logs with `logrotate` or batched archives (`.tar.gz`).

## Additional Questions

1. **How does `df -h` differ from `df -i`?**
   `df -h` reports **data block** usage (capacity in bytes/MB/GB), whereas `df -i` reports **inode** usage — metadata structures where each file or directory consumes one inode.

2. **Why can small files prevent writes even when megabytes of space are free?**
   Every file — even a 0-byte file — requires an inode. Once all inodes on a filesystem are allocated (`IFree = 0`), the kernel cannot create any new files and returns `ENOSPC`, regardless of how many free data blocks remain.

3. **How should you monitor inodes and design data rotation?**
   Monitor percentage inode utilization `(1 - files_free / files) * 100` per mount point alongside growth-rate forecasting (`predict_linear`). Design data rotation by combining `logrotate` for append-only logs, age/count-based retention (`systemd-tmpfiles` or cleanup timers) for working directories, and archiving or consolidating small files to keep inode counts bounded.