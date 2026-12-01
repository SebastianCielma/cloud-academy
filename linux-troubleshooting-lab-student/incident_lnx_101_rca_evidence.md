# Incident LNX-101 — RCA & Diagnostic Evidence

## Summary
- **Service:** `orders-api.service`
- **Symptoms:** `http://127.0.0.1:8080/health` unreachable (`Connection refused`); service stuck in `activating (auto-restart)` crash loop (`status=1/FAILURE`).
- **Root Cause:** Invalid non-numeric value `ORDERS_BIND_PORT=not_a_number` in `/etc/orders-api/orders.env`, causing a Python `ValueError` at startup.
- **Fix:** Updated `ORDERS_BIND_PORT=8080` in `/etc/orders-api/orders.env` and restarted `orders-api.service`.
- **Verification:** Service `active (running)`, `/health` returns `HTTP/1.0 200 OK` (`{"status":"ok"}`), persists across `systemctl restart` and passes `labctl.py check`.

---

## Diagnostic Commands & Outputs

### 1. Service Status & Endpoint Check
```bash
systemctl status orders-api.service --no-pager
```
```text
● orders-api.service - Training orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled; preset: enabled)
     Active: activating (auto-restart) (Result: exit-code)
    Process: 3184 ExecStart=/usr/bin/python3 /opt/orders-api/app.py (code=exited, status=1/FAILURE)
   Main PID: 3184 (code=exited, status=1/FAILURE)
```

```bash
curl -i http://127.0.0.1:8080/health
```
```text
curl: (7) Failed to connect to 127.0.0.1 port 8080 after 0 ms: Couldn't connect to server
```

### 2. Service Logs
```bash
journalctl -u orders-api.service -n 30 --no-pager -o cat
```
```text
orders-api.service: Scheduled restart job, restart counter is at 78.
Started orders-api.service - Training orders API.
Traceback (most recent call last):
  File "/opt/orders-api/app.py", line 6, in <module>
    BIND_PORT = int(os.environ.get("ORDERS_BIND_PORT", "8080"))
                ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
ValueError: invalid literal for int() with base 10: 'not_a_number'
orders-api.service: Main process exited, code=exited, status=1/FAILURE
orders-api.service: Failed with result 'exit-code'.
```

### 3. Unit Definition & Effective Configuration
```bash
systemctl cat orders-api.service
```
```ini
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
```

```bash
systemctl show orders-api.service -p Environment -p EnvironmentFiles -p Restart -p DropInPaths
```
```text
Restart=on-failure
Environment=
EnvironmentFiles=/etc/orders-api/orders.env (ignore_errors=no)
DropInPaths=
```

### 4. Environment File Inspection
```bash
cat /etc/orders-api/orders.env
```
```text
ORDERS_BIND_PORT=not_a_number
```

### 5. Permanent Fix
```bash
sudo sed -i 's/ORDERS_BIND_PORT=.*/ORDERS_BIND_PORT=8080/' /etc/orders-api/orders.env
cat /etc/orders-api/orders.env
sudo systemctl restart orders-api.service
```
```text
ORDERS_BIND_PORT=8080
```

### 6. Verification & Persistence Test
```bash
systemctl status orders-api.service --no-pager
```
```text
● orders-api.service - Training orders API
     Loaded: loaded (/etc/systemd/system/orders-api.service; enabled; preset: enabled)
     Active: active (running)
   Main PID: 4886 (python3)
      Tasks: 1 (limit: 1753)
     Memory: 9.0M (peak: 9.1M)
     CGroup: /system.slice/orders-api.service
             └─4886 /usr/bin/python3 /opt/orders-api/app.py
```

```bash
curl -i http://127.0.0.1:8080/health
```
```text
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: application/json
Content-Length: 16

{"status":"ok"}
```

```bash
sudo systemctl restart orders-api.service
sleep 1
systemctl is-active orders-api.service
curl -i http://127.0.0.1:8080/health
```
```text
active
HTTP/1.0 200 OK
Server: BaseHTTP/0.6 Python/3.12.3
Content-Type: application/json
Content-Length: 16

{"status":"ok"}
```

```bash
python3 labctl.py check lnx-101
```
```text
HTTP checks passed
HTTP smoke test passed. Instructor should still evaluate persistence and RCA.
```

---

