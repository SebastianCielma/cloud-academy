# Incident LNX-102 — RCA & Diagnostic Evidence

## Summary

* **Service:** `orders-api.service`
* **Symptoms:** Service initially responds normally, then stops serving HTTP requests after a series of calls with `OSError: [Errno 24] Too many open files`. Restarting only mitigates the issue temporarily.
* **Root Cause:** File descriptor leak in `/opt/orders-api/app.py` — every `GET /health` request opened `/dev/null` via `os.open('/dev/null', os.O_RDONLY)` and appended the handle to a global `OPEN_HANDLES` list without ever closing it, exhausting `LimitNOFILE=256`.
* **Fix:** Removed the `OPEN_HANDLES` list and `os.open('/dev/null', os.O_RDONLY)` call from `/opt/orders-api/app.py`, then restarted `orders-api.service` (keeping `LimitNOFILE=256` unchanged).
* **Verification:** Executed 450 consecutive `GET /health` requests — `450/450` returned `HTTP 200` (`Errors: 0`) with a constant file descriptor count (`4` before and `4` after the test).

## Diagnostic Commands & Outputs

### 1. Service Status, Limits & Exhaustion Check

```
systemctl status orders-api.service --no-pager
```

```
● orders-api.service - Training orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled; preset: enabled)
     Active: active (running)
   Main PID: 3438 (python3)
      Tasks: 1 (limit: 1753)
     Memory: 9.6M (peak: 10.3M)
     CGroup: /system.slice/orders-api.service
             └─3438 /usr/bin/python3 /opt/orders-api/app.py

OSError: [Errno 24] Too many open files: '/usr/lib/python3.12/traceback.py'
```

```
PID=$(systemctl show -p MainPID --value orders-api.service)
echo "PID: $PID"
grep "Max open files" /proc/$PID/limits
ls /proc/$PID/fd | wc -l
```

```
PID: 3438
Max open files            256                  256                  files
255
```

### 2. Inspecting Leaked File Descriptors

```
ls -l /proc/$PID/fd | awk '{print $NF}' | sort | uniq -c | sort -rn | head -n 10
```

```
    252 /dev/null
      2 socket:[21031]
      1 socket:[21535]
      1 0
```

### 3. Reproducing the Leak (Baseline vs. 50 Requests)

```
sudo systemctl restart orders-api.service
sleep 1
PID=$(systemctl show -p MainPID --value orders-api.service)
echo "PID: $PID | FD at start: $(ls /proc/$PID/fd | wc -l)"
for i in $(seq 1 50); do curl -s -o /dev/null http://127.0.0.1:8080/health; done
echo "FD after 50 requests: $(ls /proc/$PID/fd | wc -l)"
```

```
PID: 4064 | FD at start: 4
FD after 50 requests: 54
```

### 4. Application Code Inspection

```
nl -ba /opt/orders-api/app.py
```

```
     1  #!/usr/bin/env python3
     2  """Educational deliberately faulty orders API. Repair the underlying fault."""
     3  import os
     4  from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
     5
     6  BIND_PORT = int(os.environ.get("ORDERS_BIND_PORT", "8080"))
     7  OPEN_HANDLES = []
     8
     9  class Handler(BaseHTTPRequestHandler):
    10      def do_GET(self):
    11          if self.path == "/health":
    12              # The request path allocates a resource that is never released.
    13              OPEN_HANDLES.append(os.open('/dev/null', os.O_RDONLY))
    14              body = b'{"status":"ok"}\n'
    15              self.send_response(200)
    16          else:
    17              body = b'{"error":"not found"}\n'
    18              self.send_response(404)
    19          self.send_header("Content-Type", "application/json")
    20          self.send_header("Content-Length", str(len(body)))
    21          self.end_headers()
    22          self.wfile.write(body)
    23
    24  if __name__ == "__main__":
    25      ThreadingHTTPServer(("127.0.0.1", BIND_PORT), Handler).serve_forever()
```

### 5. Permanent Fix

```
sudo sed -i '/OPEN_HANDLES/d' /opt/orders-api/app.py
nl -ba /opt/orders-api/app.py
sudo systemctl restart orders-api.service
sleep 1
```

```
     1  #!/usr/bin/env python3
     2  """Educational deliberately faulty orders API. Repair the underlying fault."""
     3  import os
     4  from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
     5
     6  BIND_PORT = int(os.environ.get("ORDERS_BIND_PORT", "8080"))
     7
     8  class Handler(BaseHTTPRequestHandler):
     9      def do_GET(self):
    10          if self.path == "/health":
    11              # The request path allocates a resource that is never released.
    12              body = b'{"status":"ok"}\n'
    13              self.send_response(200)
    14          else:
    15              body = b'{"error":"not found"}\n'
    16              self.send_response(404)
    17          self.send_header("Content-Type", "application/json")
    18          self.send_header("Content-Length", str(len(body)))
    19          self.end_headers()
    20          self.wfile.write(body)
    21
    22  if __name__ == "__main__":
    23      ThreadingHTTPServer(("127.0.0.1", BIND_PORT), Handler).serve_forever()
```

### 6. Load Test & Stability Verification (450 Requests)

```
PID=$(systemctl show -p MainPID --value orders-api.service)
echo "PID: $PID | FD before test: $(ls /proc/$PID/fd | wc -l)"
OK=0; FAIL=0
for i in $(seq 1 450); do
  CODE=$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:8080/health)
  if [ "$CODE" = "200" ]; then OK=$((OK+1)); else FAIL=$((FAIL+1)); fi
done
echo "HTTP 200: $OK | Errors: $FAIL"
echo "FD after 450 requests: $(ls /proc/$PID/fd | wc -l)"
```

```
PID: 4192 | FD before test: 4
HTTP 200: 450 | Errors: 0
FD after 450 requests: 4
```
