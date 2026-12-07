# Linux Troubleshooting Lab — Student Self-service (AWS EC2)

This student package provisions an **Ubuntu 24.04 EC2 instance with a reproducible Linux fault**.
Terraform creates AWS resources; Ansible configures the service and applies a test incident.
Work **inside EC2 by SSH**. Do not solve the assignment by reading or modifying provisioning sources.

> **Important limitation:** this is a standalone, self-service package. The Ansible sources needed to inject the fault are provided in the ZIP, so a student **could inspect them and discover the cause**. Do not use this package for cheat-resistant examinations. For a blind scenario, the instructor must host a separate prebuilt AMI or inject the fault independently after the student has provisioned the machine.

## Prerequisites

- AWS account with permissions for EC2, VPC, Security Groups, key pairs, and EBS; active credentials via `aws configure` or AWS profile/role.
- Default VPC and public default subnets in the chosen region. The EC2 instance must have outbound Internet access for apt.
- Terraform >= 1.6, AWS provider ~= 6; Ansible with SSH support; Python >= 3.10, OpenSSH.
- Windows: run the commands inside **WSL2 Ubuntu**. Linux: run directly in the terminal.
- Be aware of **EC2, EBS and public IPv4 charges**. Do not leave environments running.

## Start

```bash
ssh-keygen -t ed25519 -f ~/.ssh/linuxlab_student
chmod 600 ~/.ssh/linuxlab_student
cp config.example.json config.json
# Change allowed_ssh_cidr to your real public IP with /32, key path, AWS region
python3 labctl.py start lnx-101
```

The start command prints the instance IP and SSH command. Login and troubleshoot:

```bash
ssh -i ~/.ssh/linuxlab_student ubuntu@PUBLIC_IP
systemctl status orders-api
```

Task briefs are in `tasks/lnx-101.pdf`, `lnx-102.pdf`, and `lnx-201.pdf`–`lnx-204.pdf`, and `lnx-301.pdf`–`lnx-304.pdf`.

## Useful commands

```bash
python3 labctl.py status lnx-101
python3 labctl.py check lnx-101
python3 labctl.py destroy lnx-101
python3 labctl.py start lnx-102
python3 labctl.py destroy lnx-102
```

`check` only executes a **basic HTTP smoke test**. It does not grade root cause analysis or prove the fix persists; the instructor's test is stronger.

## Boundaries

- Each scenario has its own EC2. The `reset` command destroys and recreates it.
- Do not modify Terraform or Ansible to shortcut the exercise. On EC2, you have `sudo`.
- The Security Group allows SSH **only from allowed_ssh_cidr**. Never set it to `0.0.0.0/0`.
- If your IP changes, update the CIDR and apply via a clean reset if necessary.
- Terraform state is stored locally under `.runs/`; protect it and do not commit it.
- If Terraform or Ansible fails, inspect AWS resources and run `destroy` to avoid charges.
- This MVP has **no automatic TTL cleanup**. AWS Budgets / spending alerts are recommended.
- No lab scenario should intentionally disable SSH or change AWS nesixrking.

## Part 2 — Memory, Filesystems and Disk I/O

Part 2 adds four independently provisioned EC2 incident labs:

| ID | Symptom | Endpoint |
|---|---|---|
| lnx-201 | OOM under memory-intensive request | `/work` |
| lnx-202 | No space left on isolated filesystem | `/orders` |
| lnx-203 | Inode exhaustion | `/orders` |
| lnx-204 | Isolated filesystem is read-only | `/orders` |

Run **one scenario at a time** to control AWS costs. For example:

```bash
python3 labctl.py start lnx-201
# use printed SSH command, then diagnose and repair EC2
python3 labctl.py check lnx-201
python3 labctl.py destroy lnx-201
python3 labctl.py start lnx-202
```

**Safety:** All Part 2 storage incidents are limited to a small dedicated tmpfs mounted at `/srv/orders-data`; they never intentionally fill or remount the root filesystem. Memory pressure is isolated to a systemd service cgroup. The tmpfs is volatile: a full EC2 reboot can clear the injected storage fault; use `reset` to reproduce the original assignment.

**Known limitations:** This is a self-service learning package, not a cheat-resistant exam. The student can inspect injection playbooks. The `check` command is a smoke test, not full RCA grading. Terraform and Ansible provisioning have not been tested against a live AWS account in this environment. No automatic time-to-live deletion is implemented.

## Part 3: Network & DNS troubleshooting

New scenarios: `lnx-301` DNS resolution failure, `lnx-302` local firewall blocking an upstream, `lnx-303` backend TCP listener mismatch, and `lnx-304` a broken route to an isolated network namespace.

Each EC2 includes `orders-api` on `127.0.0.1:8080` and a `payments-backend` dependency.
`GET /health` should return 200 even during an incident; `GET /orders` fails until the underlying network issue is corrected.

```bash
python3 labctl.py start lnx-301
# Login using the printed SSH command; follow tasks/lnx-301.pdf
python3 labctl.py check lnx-301
python3 labctl.py destroy lnx-301
# Repeat for lnx-302, lnx-303, lnx-304.
```

**Access and safety:** All training traffic faults are scoped away from TCP/22. `lnx-302` changes only local loopback traffic to TCP/9090, and `lnx-304` only affects the isolated test network `10.77.0.0/30`. The DNS scenario intentionally impacts resolution on the lab VM, but SSH by IP remains available. Do not copy these incident playbooks to a production machine.

**Training integrity:** Provisioning/injection playbooks are visible in this student ZIP, and their contents can reveal incident causes. Treat as self-study, not a closed-book exam. Prefer diagnosing exclusively from the EC2 shell and documenting evidence. `check` is a smoke test, not a complete assessment; submit a short root-cause analysis for each lab.
