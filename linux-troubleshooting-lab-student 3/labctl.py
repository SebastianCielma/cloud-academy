#!/usr/bin/env python3
"""Self-service EC2 Linux incident labs. Keep Terraform/Ansible sources off the lab VM."""
from __future__ import annotations
import argparse
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
TF = ROOT / 'terraform'
RUNS = ROOT / '.runs'
ALLOWED = ('lnx-101', 'lnx-102', 'lnx-201', 'lnx-202', 'lnx-203', 'lnx-204', 'lnx-301', 'lnx-302', 'lnx-303', 'lnx-304')


def execute(args, *, capture=False, env=None):
    print('+', args[0], args[1] if len(args)>1 else '', flush=True)
    return subprocess.run([str(x) for x in args], cwd=ROOT, env=env, check=True,
                          text=True, capture_output=capture)


def load_config():
    cfgfile = ROOT/'config.json'
    if not cfgfile.is_file():
        raise ValueError('Copy config.example.json to config.json and edit it')
    cfg=json.loads(cfgfile.read_text(encoding='utf-8'))
    cidr=ipaddress.ip_network(cfg['allowed_ssh_cidr'], strict=False)
    if cidr.version != 4 or cidr.prefixlen < 24:
        raise ValueError('allowed_ssh_cidr must be a restricted IPv4 CIDR /24 or narrower')
    key=Path(cfg['student_private_key']).expanduser().resolve()
    pub=Path(str(key)+'.pub')
    if not key.is_file() or not pub.is_file():
        raise ValueError('Missing SSH key pair; generate one with ssh-keygen')
    if os.stat(key).st_mode & 0o077 and os.name != 'nt':
        raise ValueError('Private SSH key must have chmod 600')
    public=pub.read_text(encoding='utf-8').strip()
    if not (public.startswith('ssh-ed25519 ') or public.startswith('ssh-rsa ')):
        raise ValueError('Public key should be in OpenSSH format')
    return cfg,key,public


def run_dir(scenario):
    return RUNS/scenario


def tfvars(cfg,scenario,public):
    return [f'-var=aws_region={cfg["aws_region"]}', f'-var=lab_id={scenario}',
            f'-var=allowed_ssh_cidr={cfg["allowed_ssh_cidr"]}',
            f'-var=student_public_key={public}',
            f'-var=instance_type={cfg.get("instance_type","t3.small")}']


def output(scenario):
    state=run_dir(scenario)/'terraform.tfstate'
    if not state.exists():
        raise ValueError('Lab not started (Terraform state not found)')
    resp=execute(['terraform', f'-chdir={TF}', 'output', f'-state={state}', '-json'],capture=True)
    return {k:v['value'] for k,v in json.loads(resp.stdout).items()}


def inventory(scenario,key,ip):
    p=run_dir(scenario)/'inventory.ini'
    p.write_text('[lab]\n'+ip+' ansible_user=ubuntu ansible_ssh_private_key_file='+str(key)+'\n',encoding='utf-8')
    return p


def ansible(scenario,key,ip,playbook):
    env=os.environ.copy()
    # Ephemeral lab: do not persist cloud IP as a long-lived trust anchor.
    env['ANSIBLE_HOST_KEY_CHECKING']='False'
    inv=inventory(scenario,key,ip)
    execute(['ansible-playbook','-i',str(inv),'-u','ubuntu','--private-key',str(key),
             '-e','ansible_python_interpreter=/usr/bin/python3',
             str(ROOT/'ansible'/'playbooks'/playbook),'-e',f'scenario={scenario}'],env=env)


def start(scenario,cfg,key,public):
    d=run_dir(scenario)
    d.mkdir(parents=True,exist_ok=True)
    state=d/'terraform.tfstate'
    if state.exists():
        raise ValueError('This lab already has state; use status, destroy or reset')
    execute(['terraform',f'-chdir={TF}','init','-input=false'])
    # Note: never delete state on failed provisioning; use destroy to clean up.
    execute(['terraform',f'-chdir={TF}','apply','-input=false','-auto-approve',f'-state={state}',*tfvars(cfg,scenario,public)])
    ip=output(scenario)['public_ip']
    inv=inventory(scenario,key,ip)
    env=os.environ.copy(); env['ANSIBLE_HOST_KEY_CHECKING']='False'
    execute(['ansible','-i',str(inv),'lab','-m','wait_for_connection','-a','timeout=300 sleep=5'],env=env)
    ansible(scenario,key,ip,'bootstrap.yml')
    ansible(scenario,key,ip,'inject.yml')
    ansible(scenario,key,ip,'preflight.yml')
    print('LAB READY:',scenario)
    print('SSH: ssh -i',key,'ubuntu@'+ip)
    print('IMPORTANT: Work on the EC2 instance, not on the provisioning code.')


def destroy(scenario,cfg,public):
    d=run_dir(scenario)
    state=d/'terraform.tfstate'
    if not state.exists():
        print('No local Terraform state. If deployment was interrupted, check AWS manually.')
        return
    execute(['terraform',f'-chdir={TF}','destroy','-input=false','-auto-approve',f'-state={state}',*tfvars(cfg,scenario,public)])
    # Keep state file (now empty) to avoid losing audit/recovery data; start will require reset cleanup.
    state.unlink()
    print('Destroyed:',scenario)


def check(scenario,key):
    ip=output(scenario)['public_ip']
    # A generic black-box health check; the full instructor validator is not included.
    env=os.environ.copy(); env['ANSIBLE_HOST_KEY_CHECKING']='False'
    inv=inventory(scenario,key,ip)
    endpoint = '/health' if scenario in ('lnx-101','lnx-102') else ('/work' if scenario == 'lnx-201' else '/orders')
    count = 400 if scenario in ('lnx-101','lnx-102') else (3 if scenario == 'lnx-201' else 20)
    script = ('import urllib.request\n'
              'for i in range(%d):\n'
              '    with urllib.request.urlopen("http://127.0.0.1:8080%s",timeout=10) as r:\n'
              '        if r.status != 200: raise RuntimeError("Bad response")\n'
              'print("HTTP checks passed")\n') % (count, endpoint)
    execute(['ansible','-i',str(inv),'lab','-b','-m','shell',
             '-a','python3 -c '+__import__('shlex').quote(script)],env=env)
    print('HTTP smoke test passed. Instructor should still evaluate persistence and RCA.')


def main():
    ap=argparse.ArgumentParser(description='EC2 Linux Troubleshooting Self-service Lab')
    ap.add_argument('action',choices=['start','status','check','reset','destroy'])
    ap.add_argument('scenario',choices=ALLOWED)
    args=ap.parse_args()
    cfg,key,pub=load_config()
    if args.action=='start': start(args.scenario,cfg,key,pub)
    elif args.action=='status': print(json.dumps(output(args.scenario),indent=2))
    elif args.action=='check': check(args.scenario,key)
    elif args.action=='destroy': destroy(args.scenario,cfg,pub)
    elif args.action=='reset':
        destroy(args.scenario,cfg,pub)
        start(args.scenario,cfg,key,pub)

if __name__=='__main__':
    try: main()
    except (ValueError,FileNotFoundError,subprocess.CalledProcessError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        sys.exit(1)
