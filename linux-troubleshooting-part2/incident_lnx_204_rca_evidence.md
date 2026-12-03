# Incident LNX-204 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service`
* **Symptoms:** The `/health` endpoint returns `HTTP/1.0 200 OK`, but `GET /orders` fails with `HTTP/1.0 507 Insufficient Storage` (`storage unavailable: [Errno 30] Read-only file system: '/srv/orders-data/orders.log'`).
* **Root Cause:** The dedicated `tmpfs` filesystem mounted at `/srv/orders-data` was mounted in read-only mode (`ro`), blocking writes with `EROFS` (`Errno 30`). Directory permissions were `drwxrwxrwx` (`777`), ruling out a permissions issue (`EACCES`), and `dmesg` showed no underlying disk or I/O errors.
* **Fix:** Remounted only the dedicated `/srv/orders-data` mount point in read-write mode (`sudo mount -o remount,rw /srv/orders-data`), without modifying the root filesystem `/` or other services.
* **Verification:** `findmnt /srv/orders-data` confirmed the mount options changed from `ro` to `rw`. Executed 12 consecutive `GET /orders` requests — `12/12` returned `HTTP 200` (`Errors: 0`) and wrote `12` lines to `/srv/orders-data/orders.log`. Verified persistence after `systemctl restart orders-api.service` (`active`, 13th order recorded).

## Diagnostic Commands & Outputs

### 1. Endpoints, Mount Options & Permissions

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
Content-Length: 85

storage unavailable: [Errno 30] Read-only file system: '/srv/orders-data/orders.log'
```

```
findmnt /srv/orders-data
ls -ld /srv/orders-data
ls -la /srv/orders-data
```

```
TARGET           SOURCE FSTYPE OPTIONS
/srv/orders-data tmpfs  tmpfs  ro,relatime,size=16384k,nr_inodes=4096,mode=777,inode64

drwxrwxrwx 2 root root 40 /srv/orders-data

total 4
drwxrwxrwx 2 root root   40 .
drwxr-xr-x 3 root root 4096 ..
```

### 2. Service Logs & Kernel Messages (`dmesg`)

```
journalctl -u orders-api.service -n 10 --no-pager -o cat
```

```
Started orders-api.service - Training orders API.
127.0.0.1 - - "GET /orders HTTP/1.1" 507 -
127.0.0.1 - - "GET /health HTTP/1.1" 200 -
127.0.0.1 - - "GET /orders HTTP/1.1" 507 -
```

```
sudo dmesg | grep -iE 'read-only|remount|error|i/o|orders-data' | tail -n 10
```

```
APIC: Switch to symmetric I/O mode setup
00:03: ttyS0 at I/O 0x3f8 (irq = 4, base_baud = 115200) is a 16550A
GPT: Use GNU Parted to correct GPT errors.
RAS: Correctable Errors collector initialized.
Write protecting the kernel read-only data: 40960k
faux_driver regulatory: Direct firmware load for regulatory.db failed with error -2
```
*(No storage I/O errors or kernel filesystem corruption events found.)*

### 3. Permanent Fix

```
sudo mount -o remount,rw /srv/orders-data
findmnt /srv/orders-data
```

```
TARGET           SOURCE FSTYPE OPTIONS
/srv/orders-data tmpfs  tmpfs  rw,relatime,size=16384k,nr_inodes=4096,mode=777,inode64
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
tail -n 3 /srv/orders-data/orders.log
```

```
HTTP 200: 12 | Errors: 0
12 /srv/orders-data/orders.log
new order
new order
new order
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

## Monitoring Proposal

* **Read-only mount alerting:** Monitor `node_filesystem_readonly` via Prometheus `node_exporter` across all production mount points, firing a **Critical** alert whenever the metric transitions from `0` to `1`.
* **Kernel & application alerts:** Alert on HTTP `507` / `5xx` responses on `/orders` and forward kernel logs (`dmesg` / `journald`) to alert on patterns such as `remounting filesystem read-only`, `EXT4-fs error`, or `I/O error`.

## Additional Questions

1. **When can a real filesystem transition into read-only mode?**
   The Linux kernel automatically remounts a filesystem read-only (e.g. `ext4` with `errors=remount-ro`) to protect data integrity when it detects hardware/storage I/O errors, bad sectors, lost connectivity to block/network storage (EBS, iSCSI, SAN), or metadata/journal corruption after an unclean shutdown. It can also result from administrative action (e.g. misconfigured `/etc/fstab` or manual `mount -o remount,ro`).
2. **How do you distinguish `EROFS` from `EACCES`?**
   * **`EROFS` (`Errno 30: Read-only file system`):** The entire filesystem is mounted read-only (`ro` in `findmnt` / `/proc/mounts`). Writes fail even for `root` and even on `777` directories.
   * **`EACCES` (`Errno 13: Permission denied`):** The filesystem is writable (`rw`), but the user/process lacks POSIX permissions (`ls -ld`), ACLs (`getfacl`), or is blocked by a MAC policy (AppArmor/SELinux).
3. **When is `remount,rw` risky?**
   When the kernel forced a filesystem read-only due to metadata corruption or underlying disk/I/O failures. Forcing `remount,rw` without resolving the root cause and running `fsck` can lead to silent data corruption or complete volume loss.
4. **Why should you inspect `dmesg` and storage health before remounting a production disk?**
   `dmesg` reveals whether the read-only state was an intentional mount option or a kernel safety response to NVMe/SCSI timeouts, I/O errors, or `ext4`/`xfs` corruption. Checking `dmesg` alongside disk health (`smartctl`, AWS EBS volume status) determines whether an immediate `remount,rw` is safe or whether you must snapshot/backup, unmount, and run `fsck` (or replace the volume) first.