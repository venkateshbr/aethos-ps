#!/usr/bin/env python3
"""Sthira-owned, route-neutral Compose lane; intentionally not a Manager client."""
import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import time
import urllib.request

PROJECT = 'aethos-ps-green530'
FIRST = 'cef629d2445d7805bcfbc8108608f674fb561f40'
BASE = '0b178c9b15524d4b90be6628afd12dfb422bf6c3'
ROOT = Path('/var/lib/aethos-green530')
NETWORK, BRIDGE, SUBNET = PROJECT + '-app', 'br-aethos-g530', '172.31.253.0/27'
SERVICES = ('api', 'frontend', 'timesheet')
PORTS = {'frontend': 18080, 'timesheet': 18081}
RESERVED = {18011, *PORTS.values()}
OWNER = 'tech.ishirock.aethos.deploy-owner'
# Populate only by reviewed source change with exact artifact and image evidence.
APPROVED = {}
REQUIRED = {'SUPABASE_URL', 'SUPABASE_ANON_KEY', 'SUPABASE_SERVICE_ROLE_KEY',
            'SUPABASE_JWT_SECRET', 'DATABASE_URL'}
OPTIONAL = {'FRONTEND_BASE_URL', 'CORS_ORIGINS', 'EXTRACTION_MODE', 'RATE_LIMIT_BACKEND',
            'UPSTASH_REDIS_URL', 'RATE_LIMIT_WINDOW_SECONDS', 'RATE_LIMIT_SIGNUP_MAX_REQUESTS',
            'RATE_LIMIT_PUBLIC_INVOICE_MAX_REQUESTS', 'STRIPE_SECRET_KEY',
            'STRIPE_WEBHOOK_SECRET', 'STRIPE_CONNECT_CLIENT_ID', 'RESEND_API_KEY',
            'OPENEXCHANGERATES_APP_ID'} | {
                f'STRIPE_PRICE_{tier}_{period}_{currency}'
                for tier in ('STARTER', 'GROWTH', 'PRO') for period in ('MONTHLY', 'ANNUAL')
                for currency in ('USD', 'GBP', 'SGD', 'INR', 'AUD')}
GATES = ('owner_stage_approval', 'prahari_exact_head_review', 'artifact_provenance',
         'blue_inventory_and_both_hosts_verified', 'carrier_withdrawn_and_drained',
         'hermes_held_denied_and_revoked', 'network_port_and_capacity_preflight',
         'schema_worker_session_compatibility', 'exclusive_host_writers',
         'stage_entrypoint_and_broker_absence_verified', 'synthetic_rehearsal')


class Hold(Exception):
    pass


def require(predicate, message):
    if not predicate:
        raise Hold(message)


def hexval(value, size, prefix=''):
    return isinstance(value, str) and re.fullmatch(prefix + f'[a-f0-9]{{{size}}}', value)


def release(sha, approved):
    require(hexval(sha, 40) and sha in approved, 'No published and approved green seal for revision')
    seal = approved[sha]
    pins = seal['images']
    require(seal['base'] == BASE and seal['green_contract'] == FIRST
            and hexval(seal['artifact_sha256'], 64)
            and isinstance(seal['artifact_id'], int) and seal['artifact_id'] > 0
            and set(pins) == set(SERVICES), 'Invalid reviewed seal')
    for pin in pins.values():
        require(set(pin) == {'digest', 'id', 'manifest'} and all(
            hexval(value, 64, 'sha256:') for value in pin.values()), 'Invalid image pin tuple')
    return pins


def app_env(values):
    require(isinstance(values, dict) and REQUIRED <= values.keys() <= REQUIRED | OPTIONAL
            and all(isinstance(v, str) and v.strip() and v.isprintable() for v in values.values()),
            'Owner API env is missing, malformed, or has disallowed keys')
    return values


def image_ref(service, sha, pin):
    return f'ghcr.io/venkateshbr/aethos-ps-{service}:{sha}@{pin["digest"]}'


def model(sha, pins, values):
    # Escape every literal dollar in JSON Compose environment values. Never source dotenv.
    environment = {k: v.replace('$', '$$') for k, v in app_env(values).items()}
    environment.update(BUILD_SHA=sha, PORT='8080', ENVIRONMENT='production', DEBUG='false',
                       QUEUE_REQUIRED='true', QUEUE_DB_POOL_MIN_SIZE='1', QUEUE_DB_POOL_MAX_SIZE='1',
                       QUEUE_DB_APPLICATION_NAME=PROJECT, ATLAS_AI_RUNTIME='hermes_agent',
                       ATLAS_HERMES_FALLBACK_TO_BASIC='false',
                       ATLAS_HERMES_API_BASE_URL='http://127.0.0.1:1', NO_PROXY='*', no_proxy='*')
    services = {}
    for s in SERVICES:
        item = dict(image=image_ref(s, sha, pins[s]), platform='linux/amd64', restart='no',
                    labels={OWNER: 'sthira-ssh-v1', 'traefik.enable': 'false'}, networks=['app'],
                    security_opt=['no-new-privileges:true'], pids_limit=256,
                    logging={'driver': 'none'})
        if s == 'api':
            item['environment'] = environment
        else:
            item['ports'] = [f'127.0.0.1:{PORTS[s]}:80']
        services[s] = item
    return {'services': services, 'networks': {'app': {
        'name': NETWORK, 'driver': 'bridge', 'internal': False, 'enable_ipv6': False,
        'driver_opts': {'com.docker.network.bridge.name': BRIDGE,
                        'com.docker.network.bridge.host_binding_ipv4': '127.0.0.1',
                        'com.docker.network.bridge.gateway_mode_ipv4': 'nat'},
        'labels': {OWNER: 'sthira-ssh-v1'},
        'ipam': {'config': [{'subnet': SUBNET, 'gateway': '172.31.253.1'}]},
    }}}


def unique_object(pairs):
    result = dict(pairs)
    require(len(pairs) == len(result), 'Duplicate JSON fields')
    return result


def private_json(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and st.st_nlink == 1
                and stat.S_IMODE(st.st_mode) == 0o600 and st.st_size <= 65536,
                'Expected root-owned single-link 0600 JSON input')
        data = f.read(65537)
        require(len(data) <= 65536, 'Private JSON input too large')
        return json.loads(data, object_pairs_hook=unique_object), hashlib.sha256(data).hexdigest()


def save(path, obj):
    # Atomic replace and directory fsync. A leftover pending state is a hold, not retry authority.
    tmp = path.with_suffix('.next')
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        json.dump(obj, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def run(*argv):
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': str(ROOT), 'LANG': 'C',
           'DOCKER_HOST': 'unix:///var/run/docker.sock', 'DOCKER_CONFIG': str(ROOT / 'docker-client')}
    try:
        p = subprocess.run(argv, env=env, cwd='/', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           check=True, timeout=180)
    except (subprocess.SubprocessError, OSError):
        raise Hold('Host command failed or timed out; do not retry without reconciliation') from None
    return p.stdout.decode()


class Docker:
    def __init__(self, call=run, root=ROOT):
        self.call = call
        self.root = root

    def docker(self, *args):
        return self.call('/usr/bin/docker', *args)

    def inspect(self, kind, *ids):
        if not ids:
            return []
        return json.loads(self.docker(kind, 'inspect', *ids))

    def compose(self, *args):
        return self.docker('compose', '--project-name', PROJECT, '--project-directory', str(self.root),
                           '--env-file', '/dev/null', '-f', str(self.root / 'compose.json'), *args)

    def inventory(self):
        ids = self.docker('ps', '-aq', '--no-trunc', '--filter',
                          f'label=com.docker.compose.project={PROJECT}').split()
        containers = self.inspect('container', *ids)
        nets = self.inspect('network', *self.docker('network', 'ls', '-q', '--no-trunc').split())
        network = None
        for n in nets:
            labels = n.get('Labels') or {}
            subnet_cfg = n['IPAM'].get('Config') or []
            if n['Name'] == NETWORK:
                require(network is None and labels.get(OWNER) == 'sthira-ssh-v1'
                        and labels.get('com.docker.compose.project') == PROJECT
                        and labels.get('com.docker.compose.network') == 'app'
                        and n['Driver'] == 'bridge' and n['Scope'] == 'local'
                        and not n['EnableIPv6'] and not n['Internal']
                        and n['Options'] == model_network_options()
                        and len(subnet_cfg) == 1 and subnet_cfg[0].get('Subnet') == SUBNET
                        and subnet_cfg[0].get('Gateway') == '172.31.253.1', 'Unowned or drifted app network')
                network = n
            else:
                require(labels.get('com.docker.compose.project') != PROJECT
                        and (n.get('Options') or {}).get('com.docker.network.bridge.name') != BRIDGE,
                        'Unexpected project network or bridge collision')
                for cfg in subnet_cfg:
                    if cfg.get('Subnet'):
                        require(not ipaddress.ip_network(cfg['Subnet']).overlaps(ipaddress.ip_network(SUBNET)),
                                'Docker subnet collision')
        result = {'network': network['Id'] if network else None, 'services': {}}
        for c in containers:
            labs = c['Config']['Labels']
            svc = labs.get('com.docker.compose.service')
            require(svc in SERVICES and svc not in result['services'] and network is not None
                    and labs.get(OWNER) == 'sthira-ssh-v1' and labs.get('traefik.enable') == 'false'
                    and not any(k.lower().startswith('traefik.') and k != 'traefik.enable' for k in labs)
                    and labs.get('com.docker.compose.project') == PROJECT
                    and labs.get('com.docker.compose.oneoff') == 'False'
                    and labs.get('com.docker.compose.container-number') == '1'
                    and labs.get('com.docker.compose.project.working_dir') == str(self.root)
                    and labs.get('com.docker.compose.project.config_files') == str(self.root / 'compose.json')
                    and c['Name'] == f'/{PROJECT}-{svc}-1' and c['State']['Running']
                    and not c['Mounts'] and not c['HostConfig']['Privileged']
                    and c['HostConfig']['RestartPolicy']['Name'] == 'no', 'Unowned or drifted green container')
            endpoints = c['NetworkSettings']['Networks']
            require(set(endpoints) == {NETWORK} and endpoints[NETWORK]['NetworkID'] == network['Id']
                    and endpoints[NETWORK]['EndpointID'] and not endpoints[NETWORK]['GlobalIPv6Address']
                    and (svc != 'api' or 'api' in endpoints[NETWORK]['Aliases']), 'Green endpoint drifted')
            bindings = {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(PORTS[svc])}]} if svc in PORTS else {}
            actual = {k: v for k, v in (c['NetworkSettings']['Ports'] or {}).items() if v}
            require((c['HostConfig']['PortBindings'] or {}) == bindings and actual == bindings,
                    'Green port binding drifted')
            desc = c['ImageManifestDescriptor']
            result['services'][svc] = dict(id=c['Id'], image=c['Image'], manifest=desc['digest'],
                                          ref=c['Config']['Image'], pid=c['State']['Pid'],
                                          endpoint=endpoints[NETWORK]['EndpointID'],
                                          started=c['State']['StartedAt'])
        if network:
            require(set(network.get('Containers') or {}) == {x['id'] for x in result['services'].values()},
                    'Unexpected network member')
        return result

    def check_reservations(self, current):
        rows = json.loads(self.call('/usr/sbin/ip', '-4', '-j', 'route', 'show', 'table', 'all'))
        for row in rows:
            dst = row.get('dst', 'default')
            if dst != 'default' and ipaddress.ip_network(dst, strict=False).overlaps(ipaddress.ip_network(SUBNET)):
                require(current['network'] and row.get('dev') == BRIDGE, 'Host route collides with green subnet')
        links = json.loads(self.call('/usr/sbin/ip', '-j', 'link', 'show'))
        require(any(x['ifname'] == BRIDGE for x in links) == bool(current['network']), 'Host bridge collision')
        if not current['network']:
            for s in SERVICES:
                require(not self.docker('ps', '-aq', '--filter', f'name=^/{PROJECT}-{s}-1$').strip(),
                        'Green name collision')
        require(not self.docker('ps', '-q', '--filter', f'name=^/{PROJECT}-route$').strip(),
                'Published route carrier is still running')
        for port in sorted(RESERVED - (set(PORTS.values()) if current['services'] else set())):
            require(not self.call('/usr/bin/ss', '-H', '-ltn', f'sport = :{port}').strip(),
                    'Reserved green port has a host listener')
        # Docker's publish filter selects container ports, not host ports. Include
        # stopped containers and NAT-only bindings without reading their env.
        foreign = set(self.docker('ps', '-aq', '--no-trunc').split()) - {
            x['id'] for x in current['services'].values()}
        ids = sorted(foreign)
        for offset in range(0, len(ids), 64):
            output = self.docker('container', 'inspect', '--format', '{{json .HostConfig.PortBindings}}',
                                 *ids[offset:offset + 64])
            for line in output.splitlines():
                for bindings in (json.loads(line) or {}).values():
                    for binding in bindings or []:
                        port = binding['HostPort']
                        if port:
                            low, _, high = port.partition('-')
                            require(not any(int(low) <= p <= int(high or low) for p in RESERVED),
                                    'Reserved Docker port collision')

    def check_images(self, sha, pins):
        for s, pin in pins.items():
            ref = image_ref(s, sha, pin)
            (img,) = self.inspect('image', ref)
            config = img['Config']
            labels = config.get('Labels') or {}
            require(img['Id'] in (pin['id'], pin['manifest']) and img['Os'] == 'linux'
                    and img['Architecture'] == 'amd64'
                    and labels.get('org.opencontainers.image.revision') == sha
                    and not config.get('Volumes')
                    and not any(k.lower().startswith('traefik.') or k.startswith('com.docker.compose.')
                                or k == OWNER for k in labels)
                    and f'{ref.split(":")[0]}@{pin["digest"]}' in img['RepoDigests'],
                    'Pre-cached image identity or image defaults mismatch')


def model_network_options():
    return model(FIRST, {s: {'digest': ''} for s in SERVICES}, {k: 'fixture' for k in REQUIRED})[
        'networks']['app']['driver_opts']


def readback(inventory, sha, pins):
    require(inventory['network'] and set(inventory['services']) == set(SERVICES), 'Missing green service')
    for s, actual in inventory['services'].items():
        pin = pins[s]
        require(actual['ref'] == image_ref(s, sha, pin) and actual['manifest'] == pin['manifest']
                and actual['image'] in (pin['id'], pin['manifest']) and actual['pid'] > 0,
                'Running green service is not the sealed image/endpoint')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def readiness(sha):
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            for port in PORTS.values():
                with client.open(f'http://127.0.0.1:{port}/health/ready', timeout=2) as response:
                    payload = json.loads(response.read(16384))
                    require(response.status == 200 and payload.get('status') == 'ready'
                            and payload.get('build_sha') == sha, 'nginx upstream build/readiness mismatch')
            return
        except (Hold, OSError, ValueError):
            time.sleep(1)
    raise Hold('Both nginx chains did not reach sealed API before deadline')


def transaction(d, action, sha, approved, probe=readiness):
    root = d.root
    pins = release(sha, approved)
    state_path = root / 'state.json'
    state = private_json(state_path)[0] if state_path.exists() else None
    require(state is None or state['status'] == 'verified', 'Pending transaction; reconcile, never auto-retry')
    current = d.inventory()
    empty = {'network': None, 'services': {}}
    require(current == (state['inventory'] if state else empty), 'No matching Sthira ownership receipt')
    if state:
        readback(current, state['sha'], release(state['sha'], approved))
    if action == 'status':
        require(state and sha == state['sha'], 'Not the active sealed green revision')
        return current
    require((action == 'stage') == (state is None), 'Stage requires absence; update/rollback require ownership')
    require(state is None or sha != state['sha'], 'No same-release recreation')
    prior = state['previous'] if state else None
    if action == 'rollback':
        require(prior and sha == prior['sha'],
                'Rollback requires the immediately previous sealed revision')
    values, env_hash = private_json(root / f'api-{sha}.json')
    if action == 'rollback':
        require(prior and env_hash == prior['env_sha256'], 'Prior sealed green env has changed')
    desired = model(sha, pins, values)
    approval, _ = private_json(root / 'apply.json')
    now = time.time()
    require(approval == dict(action=action, from_sha=state['sha'] if state else None, to_sha=sha,
                             env_sha256=env_hash, expires=approval.get('expires'),
                             gates=approval.get('gates'), inventory=current)
            and type(approval['expires']) is int and now < approval['expires'] <= now + 900
            and set(approval['gates']) == set(GATES)
            and all(isinstance(x, str) and x.strip() for x in approval['gates'].values()),
            'Missing, expired or mismatched owner operation receipt')
    d.check_images(sha, pins)
    d.check_reservations(current)
    previous = {k: state[k] for k in ('sha', 'env_sha256')} if state else None
    save(state_path, dict(status='pending', sha=sha, previous=previous, inventory=current,
                          env_sha256=env_hash))
    (root / 'apply.json').unlink()
    save(root / 'compose.json', desired)
    d.compose('config', '--quiet')
    require(d.inventory() == current, 'Green inventory changed before apply')
    d.check_reservations(current)
    d.compose('up', '-d', '--no-build', '--pull', 'never', '--no-deps', '--force-recreate', *SERVICES)
    result = d.inventory()
    readback(result, sha, pins)
    require(not current['network'] or result['network'] == current['network'], 'Green network was replaced')
    probe(sha)
    require(d.inventory() == result, 'Green inventory changed during readiness checks')
    save(state_path, dict(status='verified', sha=sha, previous=previous, inventory=result,
                          env_sha256=env_hash))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('stage', 'update', 'rollback', 'status'))
    parser.add_argument('sha', help='Exact published and reviewed Git revision (40 lowercase hex)')
    args = parser.parse_args()
    try:
        release(args.sha, APPROVED)  # Draft stops here, before reading env or contacting Docker.
        require(os.geteuid() == 0 and socket.gethostname() in ('srv1695814', 'srv1695814.hstgr.cloud'),
                'Not the approved local operator/host')
        st = ROOT.lstat()
        require(ROOT.resolve() == ROOT and stat.S_ISDIR(st.st_mode) and st.st_uid == 0
                and stat.S_IMODE(st.st_mode) == 0o700, 'Missing protected green owner directory')
        require(not (ROOT / 'docker-client').exists() and not (ROOT / 'docker-client').is_symlink(),
                'Refuse alternate Docker client configuration')
        os.umask(0o077)
        with os.fdopen(os.open(ROOT / 'lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600), 'rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = transaction(Docker(), args.action, args.sha, APPROVED)
        print(json.dumps(dict(revision=args.sha, **result)))
    except Hold as exc:
        parser.exit(1, f'HOLD: {exc}\n')
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.exit(1, 'HOLD: Missing, invalid or inaccessible local input/state; no automatic repair\n')


if __name__ == '__main__':
    main()
