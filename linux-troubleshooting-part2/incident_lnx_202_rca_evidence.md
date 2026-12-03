# Incident LNX-202 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service`
* **Symptoms:** The service is `active (running)` and `/health` returns `HTTP/1.0 200 OK`, but `GET /orders` fails with `HTTP/1.0 507 Insufficient Storage` (`storage unavailable: [Errno 28] No space left on device`).
* **Root Cause:** A `16M` test file (`/srv/orders-data/filler.dat`) consumed 100% of the blocks on the dedicated `16M` `tmpfs` filesystem mounted at `/srv/orders-data`, causing `ENOSPC` whenever `/opt/orders-api/app.py` attempted to append to `/srv/orders-data/orders.log`. The root filesystem `/` had `13G` free (`16%` used) and `/srv/orders-data` inodes were at `1%` (`3/4096`), confirming block exhaustion isolated to the dedicated mount.
* **Fix:** Removed `/srv/orders-data/filler.dat` (`sudo rm -f /srv/orders-data/filler.dat`) without touching system files or resizing the root EBS volume.
* **Verification:** Executed 12 consecutive `GET /orders` requests — `12/12` returned `HTTP 200` (`Errors: 0`) and wrote 12 lines to `/srv/orders-data/orders.log`. Verified persistence across `systemctl restart orders-api.service` (13th order recorded, `/srv/orders-data` at `1%` usage).

## Diagnostic Commands & Outputs

### 1. Endpoints, Service Status & Application Code

```bash
curl -i http://127.0.0.1:8080/health
curl -i http://127.0.0.1:8080/orders
```

```text
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 16

{"status":"ok"}

HTTP/1.0 507 Insufficient Storage
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 56

storage unavailable: [Errno 28] No space left on device
```

```bash
systemctl status orders-api.service --no-pager
```

```text
● orders-api.service - Training orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled; preset: enabled)
     Active: active (running)
   Main PID: 2242 (python3)
      Tasks: 1 (limit: 1753)
     Memory: 9.6M (peak: 9.6M)
        CPU: 103ms
     CGroup: /system.slice/orders-api.service
             └─2242 /usr/bin/python3 /opt/orders-api/app.py
```

```bash
grep -n -C 6 "/orders" /opt/orders-api/app.py
```

```python
7:DATA = Path('/srv/orders-data')
8-class Handler(BaseHTTPRequestHandler):
9-    def do_GET(self):
10-        status, body = 200, b'{"status":"ok"}\n'
11:        if self.path == '/orders':
12-            try:
13-                with (DATA / 'orders.log').open('ab') as fp:
14-                    fp.write(b'new order\n')
15-            except OSError as exc:
16-                status, body = 507, ('storage unavailable: %s\n' % exc).encode()
```

### 2. Filesystem Space & Inode Inspection

```bash
df -hT
```

```text
Filesystem      Type      Size  Used Avail Use% Mounted on
/dev/root       ext4       15G  2.2G   13G  16% /
tmpfs           tmpfs     953M     0  953M   0% /dev/shm
tmpfs           tmpfs     382M  896K  381M   1% /run
tmpfs           tmpfs     5.0M     0  5.0M   0% /run/lock
efivarfs        efivarfs  128K  3.1K  120K   3% /sys/firmware/efi/efivars
/dev/nvme0n1p16 ext4      881M  114M  706M  14% /boot
/dev/nvme0n1p15 vfat      105M  6.2M   99M   6% /boot/efi
tmpfs           tmpfs      16M   16M     0 100% /srv/orders-data
tmpfs           tmpfs     191M   12K  191M   1% /run/user/1000
```

```bash
df -i
```

```text
Filesystem       Inodes IUsed   IFree IUse% Mounted on
/dev/root       1966080 89925 1876155    5% /
tmpfs            243963     2  243961    1% /dev/shm
tmpfs            819200   680  818520    1% /run
tmpfs            243963     3  243960    1% /run/lock
efivarfs              0     0       0     - /sys/firmware/efi/efivars
/dev/nvme0n1p16   58496   601   57895    2% /boot
/dev/nvme0n1p15       0     0       0     - /boot/efi
tmpfs              4096     3    4093    1% /srv/orders-data
tmpfs             48792    32   48760    1% /run/user/1000
```

### 3. Identifying Space Consumer & Checking Open Deleted Files

```bash
ls -lah /srv/orders-data
du -sh /srv/orders-data/*
findmnt /srv/orders-data
sudo lsof +L1 | grep orders-data || echo "No open deleted files"
```

```text
total 17M
drwxrwxrwx 2 root   root     80 .
drwxr-xr-x 3 root   root   4.0K ..
-rw-r--r-- 1 root   root    16M filler.dat
-rw-r--r-- 1 ubuntu ubuntu    0 orders.log

16M	/srv/orders-data/filler.dat
0	/srv/orders-data/orders.log

TARGET           SOURCE FSTYPE OPTIONS
/srv/orders-data tmpfs  tmpfs  rw,relatime,size=16384k,nr_inodes=4096,mode=777,inode64

No open deleted files
```

### 4. Permanent Fix

```bash
sudo rm -f /srv/orders-data/filler.dat
df -hT /srv/orders-data
ls -lah /srv/orders-data
```

```text
Filesystem     Type   Size  Used Avail Use% Mounted on
tmpfs          tmpfs   16M     0   16M   0% /srv/orders-data

total 4.0K
drwxrwxrwx 2 root   root     60 .
drwxr-xr-x 3 root   root   4.0K ..
-rw-r--r-- 1 ubuntu ubuntu    0 orders.log
```

### 5. Verification (12x `/orders` Requests & Post-Restart Persistence)

```bash
OK=0; FAIL=0
for i in $(seq 1 12); do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8080/orders)
  if [ "$CODE" = "200" ]; then OK=$((OK+1)); else FAIL=$((FAIL+1)); fi
done
echo "HTTP 200: $OK | Errors: $FAIL"
wc -l /srv/orders-data/orders.log
tail -n 5 /srv/orders-data/orders.log
```

```text
HTTP 200: 12 | Errors: 0
12 /srv/orders-data/orders.log
new order
new order
new order
new order
new order
```

```bash
sudo systemctl restart orders-api.service
sleep 1
systemctl is-active orders-api.service
curl -i http://127.0.0.1:8080/orders
wc -l /srv/orders-data/orders.log
df -hT /srv/orders-data
```

```text
active
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: text/plain
Content-Length: 16

{"status":"ok"}
13 /srv/orders-data/orders.log
Filesystem     Type   Size  Used Avail Use% Mounted on
tmpfs          tmpfs   16M  4.0K   16M   1% /srv/orders-data
```

## Monitoring Proposal

* **Per-mount metrics:** Monitor block and inode usage for **every** mount point (not just `/`), e.g. `node_filesystem_avail_bytes` and `node_filesystem_files_free` via Prometheus `node_exporter`.
* **Warning & Critical alerts:** Trigger **Warning** at `> 80%` usage and **Critical** at `> 90%` usage (or when `predict_linear()` forecasts exhaustion within 4 hours).
* **Application & log hygiene:** Alert on HTTP `507` / `5xx` responses on `/orders` and configure log rotation (`logrotate`) for `/srv/orders-data/orders.log`.

## Additional Questions

1. **How does filesystem space usage differ from EBS volume size?**
   EBS volume size is the capacity of the underlying raw block device in AWS. A filesystem (such as `ext4`, `xfs`, or in this case an in-memory `tmpfs`) is a logical layer mounted at a specific path — it may occupy only part of a disk, live on a separate partition, or not reside on EBS at all (`tmpfs`). Expanding the root EBS volume does not resolve `ENOSPC` on a different mount point or an unexpanded partition/filesystem.

2. **When can `df` and `du` show seemingly conflicting results?**
   `df` reads total used blocks directly from the filesystem superblock, whereas `du` traverses the directory tree and sums visible file sizes. Discrepancies typically occur when: (a) a large file was deleted while still held open by a running process, (b) files are hidden underneath an active mount point, or (c) `ext4` reserved blocks for root or sparse files are involved.

3. **Why can a deleted but still open file continue to occupy space?**
   `rm` only unlinks the filename from the directory entry. The Linux kernel releases the underlying data blocks only when the inode's link count reaches `0` **and** no process holds an open file descriptor referencing that inode. Until the process closes the descriptor or restarts, the space remains allocated.