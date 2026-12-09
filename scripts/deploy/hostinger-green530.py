#!/usr/bin/env python3
"""Sthira-owned, route-neutral Compose lane; intentionally not a Manager client."""
import argparse
import fcntl
from functools import partial
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import tempfile
import time
import urllib.request
import uuid

PROJECT = 'aethos-ps-green530'
FIRST = 'cef629d2445d7805bcfbc8108608f674fb561f40'
BASE = '0b178c9b15524d4b90be6628afd12dfb422bf6c3'
ROOT = Path('/var/lib/aethos-green530')
NETWORK, BRIDGE, SUBNET = PROJECT + '-app', 'br-aethos-g530', '172.31.253.0/27'
SERVICES = ('api', 'frontend', 'timesheet')
PORTS = {'frontend': 18080, 'timesheet': 18081}
RESERVED = {18011, *PORTS.values()}
OWNER = 'tech.ishirock.aethos.deploy-owner'
GENERATION = 'tech.ishirock.aethos.green-generation'
PLATFORM = 'linux/amd64'
STARTUP = {
    # Dark app-only stage: the legacy app.main:app exports the broker route.
    # Private callback admission belongs to a separately reviewed split launcher.
    'api': (['/app/.venv/bin/uvicorn'], ['app.main:create_web_app', '--factory',
                                         '--host', '0.0.0.0', '--port', '8080',
                                         '--workers', '1', '--no-proxy-headers']),
    'frontend': (['/usr/sbin/nginx'], ['-g', 'daemon off;']),
    'timesheet': (['/usr/sbin/nginx'], ['-g', 'daemon off;']),
}
MANIFEST_TYPES = ('application/vnd.oci.image.manifest.v1+json',
                  'application/vnd.docker.distribution.manifest.v2+json')
EMPTY = {'network': None, 'network_generation': None, 'services': {}}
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
    for s, pin in pins.items():
        require(set(pin) == {'manifest', 'config_digest', 'image_entrypoint', 'image_cmd', 'argv'}
                and all(hexval(pin[k], 64, 'sha256:') for k in ('manifest', 'config_digest'))
                and pin['argv'] == list(sum(STARTUP[s], []))
                and (s != 'api' or pin['image_cmd'] == ['/app/.venv/bin/python', '-m', 'app.green530'])
                and all(pin[k] is None or (isinstance(pin[k], list) and
                        all(isinstance(x, str) and x.isprintable() for x in pin[k]))
                        for k in ('image_entrypoint', 'image_cmd')), 'Invalid image/startup seal')
    return pins


def app_env(values):
    require(isinstance(values, dict) and REQUIRED <= values.keys() <= REQUIRED | OPTIONAL
            and all(isinstance(v, str) and v.strip() and v.isprintable() for v in values.values()),
            'Owner API env is missing, malformed, or has disallowed keys')
    return values


def image_ref(service, sha, pin):
    return f'ghcr.io/venkateshbr/aethos-ps-{service}:{sha}@{pin["manifest"]}'


def model(sha, pins, values, generation, network_generation):
    # Escape every literal dollar in JSON Compose environment values. Never source dotenv.
    environment = {k: v.replace('$', '$$') for k, v in app_env(values).items()}
    environment.update(BUILD_SHA=sha, PORT='8080', ENVIRONMENT='production', DEBUG='false',
                       QUEUE_REQUIRED='true', QUEUE_DB_POOL_MIN_SIZE='1', QUEUE_DB_POOL_MAX_SIZE='1',
                       QUEUE_DB_APPLICATION_NAME=PROJECT, ATLAS_AI_RUNTIME='hermes_agent',
                       ATLAS_HERMES_FALLBACK_TO_BASIC='false',
                       ATLAS_HERMES_API_BASE_URL='http://127.0.0.1:1', NO_PROXY='*', no_proxy='*')
    services = {}
    for s in SERVICES:
        entrypoint, command = STARTUP[s]
        item = dict(image=image_ref(s, sha, pins[s]), platform=PLATFORM, restart='no',
                    entrypoint=entrypoint, command=command, healthcheck={'disable': True},
                    labels={OWNER: 'sthira-ssh-v1', GENERATION: generation, 'traefik.enable': 'false'}, networks=['app'],
                    security_opt=['no-new-privileges:true'], pids_limit=256,
                    logging={'driver': 'none'})
        if s == 'api':
            item['environment'] = environment
        else:
            item['ports'] = [f'127.0.0.1:{PORTS[s]}:80']
        services[s] = item
    return {'services': services, 'networks': {'app': {
        'name': NETWORK, 'driver': 'bridge', 'enable_ipv6': False,
        'driver_opts': model_network_options(),
        'labels': {OWNER: 'sthira-ssh-v1', GENERATION: network_generation},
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
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, prefix=f'.{path.name}.', delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(obj, f)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def run(*argv, lock_fd=None):
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'HOME': str(ROOT), 'LANG': 'C',
           'DOCKER_HOST': 'unix:///var/run/docker.sock', 'DOCKER_CONFIG': str(ROOT / 'docker-client')}
    try:
        p = subprocess.run(argv, env=env, cwd='/', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           check=True, timeout=180, pass_fds=() if lock_fd is None else (lock_fd,))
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
        return self.compose_file(self.root / 'compose.json', *args)

    def render(self, candidate):
        return self.compose_file(candidate, 'config', '--format', 'json')

    def compose_file(self, path, *args):
        return self.docker('compose', '--project-name', PROJECT, '--project-directory', str(self.root),
                           '--env-file', '/dev/null', '-f', str(path), *args)

    def inventory(self, partial=False):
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
        result = dict(EMPTY, network=network['Id'], network_generation=network['Labels'][GENERATION],
                      services={}) if network else dict(EMPTY, services={})
        require(not network or (hexval(network['Id'], 64) and hexval(result['network_generation'], 32)),
                'Invalid scoped network identity')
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
                    and c['Name'] == f'/{PROJECT}-{svc}-1' and hexval(c['Id'], 64)
                    and hexval(labs.get(GENERATION), 32)
                    and (c['State']['Running'] or (partial and c['State']['Status'] in ('created', 'exited')))
                    and c['HostConfig']['NetworkMode'] == NETWORK
                    and not c['Mounts'] and not c['HostConfig']['Privileged']
                    and c['HostConfig']['RestartPolicy']['Name'] == 'no', 'Unowned or drifted green container')
            running = c['State']['Running']
            endpoints = c['NetworkSettings']['Networks']
            endpoint = endpoints.get(NETWORK, {})
            require(set(endpoints) <= {NETWORK} and not endpoint.get('GlobalIPv6Address')
                    and (not endpoint.get('NetworkID') or endpoint['NetworkID'] == network['Id'])
                    and (not running or (endpoint.get('NetworkID') == network['Id']
                         and endpoint.get('EndpointID') and svc in (endpoint.get('Aliases') or []))),
                    'Green endpoint drifted')
            bindings = {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(PORTS[svc])}]} if svc in PORTS else {}
            actual = {k: v for k, v in (c['NetworkSettings']['Ports'] or {}).items() if v}
            require((c['HostConfig']['PortBindings'] or {}) == bindings
                    and (actual == bindings if running else not actual), 'Green port binding drifted')
            desc = c['ImageManifestDescriptor']
            result['services'][svc] = dict(id=c['Id'], image=c['Image'], manifest=desc['digest'],
                                          media_type=desc['mediaType'], platform=desc.get('platform'),
                                          ref=c['Config']['Image'], pid=c['State']['Pid'], running=running,
                                          entrypoint=c['Config']['Entrypoint'], cmd=c['Config']['Cmd'],
                                          argv=[c['Path'], *(c['Args'] or [])], generation=labs[GENERATION],
                                          endpoint=endpoint.get('EndpointID'), started=c['State']['StartedAt'])
        if network:
            members = set(network.get('Containers') or {})
            require({x['id'] for x in result['services'].values() if x['running']} <= members
                    <= {x['id'] for x in result['services'].values()}, 'Unexpected network member')
        return result

    def check_reservations(self, current):
        rows = json.loads(self.call('/usr/sbin/ip', '-4', '-j', 'route', 'show', 'table', 'all'))
        for row in rows:
            dst = row.get('dst', 'default')
            if dst != 'default' and ipaddress.ip_network(dst, strict=False).overlaps(ipaddress.ip_network(SUBNET)):
                require(current['network'] and row.get('dev') == BRIDGE, 'Host route collides with green subnet')
        links = json.loads(self.call('/usr/sbin/ip', '-j', 'link', 'show'))
        require(any(x['ifname'] == BRIDGE for x in links) == bool(current['network']), 'Host bridge collision')
        for s in SERVICES:
            expected = current['services'].get(s)
            require(self.docker('ps', '-aq', '--no-trunc', '--filter',
                                f'name=^/{PROJECT}-{s}-1$').split() == ([expected['id']] if expected else []),
                    'Green name collision')
        require(not self.docker('ps', '-q', '--filter', f'name=^/{PROJECT}-route$').strip(),
                'Published route carrier is still running')
        for port in sorted(RESERVED - {PORTS[s] for s, item in current['services'].items()
                                       if s in PORTS and item['running']}):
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
            # Containerd-store inspect with an explicit platform returns the selected
            # manifest in Id and Descriptor, NOT the OCI config digest. Unsupported
            # stores/versions must HOLD, never fall back to matching either digest.
            (img,) = json.loads(self.docker('image', 'inspect', '--platform', PLATFORM, ref))
            manifest = pin['manifest']
            raw, digest = private_json(self.root / f'manifest-{manifest[7:]}.json')
            desc = img.get('Descriptor') or {}
            require(manifest == f'sha256:{digest}' == desc.get('digest') == img['Id']
                    and type(raw['schemaVersion']) is int and raw['schemaVersion'] == 2
                    and raw['mediaType'] == desc.get('mediaType') and raw['mediaType'] in MANIFEST_TYPES
                    and raw['config']['digest'] == pin['config_digest']
                    and img['Os'] == 'linux' and img['Architecture'] == 'amd64' and not img.get('Variant'),
                    'Selected platform manifest or config identity mismatch')
            config = img['Config']
            labels = config.get('Labels') or {}
            require(labels.get('org.opencontainers.image.revision') == sha
                    and labels.get('tech.ishirock.aethos.build-target') == 'green530'
                    and not config.get('Volumes')
                    and config.get('Entrypoint') == pin['image_entrypoint'] and config.get('Cmd') == pin['image_cmd']
                    and not any(k.lower().startswith('traefik.') or k.startswith('com.docker.compose.')
                                or k in (OWNER, GENERATION) for k in labels)
                    and f'{ref.split(":")[0]}@{manifest}' in img['RepoDigests'],
                    'Pre-cached image identity or image defaults mismatch')


def model_network_options():
    return {'com.docker.network.bridge.name': BRIDGE,
            'com.docker.network.bridge.host_binding_ipv4': '127.0.0.1',
            'com.docker.network.bridge.gateway_mode_ipv4': 'nat'}


def check_render(rendered, desired):
    require(set(rendered) == {'name', 'services', 'networks'} and rendered['name'] == PROJECT
            and set(rendered['services']) == set(SERVICES) and set(rendered['networks']) == {'app'},
            'Unexpected Compose service profile')
    require(rendered['networks']['app'] == desired['networks']['app'], 'Unexpected rendered green network')
    for s, service in rendered['services'].items():
        expected = desired['services'][s]
        # Compose normalizes network membership and the short port syntax.
        normalized = {**expected, 'networks': {'app': None}}
        if s in PORTS:
            normalized['ports'] = [dict(mode='ingress', host_ip='127.0.0.1', target=80,
                                        published=str(PORTS[s]), protocol='tcp')]
        require(service == normalized, 'Unexpected rendered green startup or service options')


def check_container(s, actual, sha, pin, generation):
    require(actual['ref'] == image_ref(s, sha, pin) and actual['manifest'] == actual['image'] == pin['manifest']
            and actual['media_type'] in MANIFEST_TYPES
            # A top-level single-manifest descriptor may omit platform. The
            # immutable digest binds the config whose OS/architecture were checked.
            and actual['platform'] in (None, {'os': 'linux', 'architecture': 'amd64'})
            and (actual['entrypoint'], actual['cmd']) == STARTUP[s] and actual['argv'] == pin['argv']
            and actual['generation'] == generation, 'Green container does not match sealed image and startup')


def readback(inventory, sha, pins, generation):
    require(inventory['network'] and set(inventory['services']) == set(SERVICES), 'Missing green service')
    for s, actual in inventory['services'].items():
        check_container(s, actual, sha, pins[s], generation)
        require(actual['running'] and actual['pid'] > 0, 'Green process not running')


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


def check_pending(state, current, approved):
    before = state['inventory']
    require(current['network_generation'] in (None, state['network_generation'])
            and (not before['network'] or current['network'] == before['network']
                 or (state.get('withdrawing') and not current['network'])),
            'Pending network ownership mismatch')
    previous = state['previous']
    candidate = release(state['sha'], approved)
    prior_pins = release(previous['sha'], approved) if previous else None
    for s, actual in current['services'].items():
        old = before['services'].get(s)
        sha, pin, generation = state['sha'], candidate[s], state['generation']
        if previous and prior_pins and old and actual['id'] == old['id']:
            sha, pin, generation = previous['sha'], prior_pins[s], old['generation']
        elif previous and prior_pins and state.get('recovering') and actual['ref'] == image_ref(s, previous['sha'], prior_pins[s]):
            sha, pin = previous['sha'], prior_pins[s]
        check_container(s, actual, sha, pin, generation)


def deadline(expires):
    now = time.time()
    require(type(expires) is int and now < expires <= now + 900, 'Missing or expired owner operation receipt')


def authorize(root, action, source, target, env_hash, current, generation):
    recovery = action in ('recover', 'withdraw')
    path = root / ('recovery.json' if recovery else 'apply.json')
    approval, digest = private_json(path)
    expected = dict(action=action, from_sha=source, to_sha=target, env_sha256=env_hash,
                    expires=approval.get('expires'), gates=approval.get('gates'), inventory=current)
    if recovery:
        expected['generation'] = generation
    gates = {*GATES, 'separate_green_recovery_approval'} if recovery else set(GATES)
    require(approval == expected and set(approval['gates']) == gates
            and all(isinstance(x, str) and x.strip() for x in approval['gates'].values()),
            'Missing or mismatched owner operation receipt')
    deadline(approval['expires'])
    return path, digest, approval['expires']


def remove_drained(d, current, expires):
    # Work only by full ID; explicitly remove drained containers instead of
    # letting Compose replace/scale existing containers or create temp names.
    remaining = {**current, 'services': dict(current['services'])}
    for svc, item in current['services'].items():
        d.check_reservations(remaining)
        require(d.inventory(partial=True) == remaining, 'Green inventory changed before scoped removal')
        deadline(expires)
        d.docker('container', 'rm', '--force', item['id'])
        del remaining['services'][svc]
    require(d.inventory(partial=True) == remaining, 'Green inventory changed after scoped removal')
    return remaining


def transaction(d, action, sha, approved, probe=readiness):
    root = d.root
    release(sha, approved)
    state_path = root / 'state.json'
    state = private_json(state_path)[0] if state_path.exists() or state_path.is_symlink() else None
    phase = state['status'] if state else 'absent'
    require(phase in ('absent', 'withdrawn', 'verified', 'pending'), 'Unknown local transaction phase')
    recovery = action in ('recover', 'withdraw')
    require(phase != 'pending' or action == 'status' or recovery, 'Pending transaction; reconcile, never auto-retry')
    current = d.inventory(partial=phase == 'pending')
    if phase == 'pending':
        check_pending(state, current, approved)
    else:
        require(current == (state['inventory'] if phase == 'verified' else EMPTY), 'No matching Sthira ownership receipt')
        if phase == 'verified':
            readback(current, state['sha'], release(state['sha'], approved), state['generation'])
    if action == 'status':
        require(state and sha == state['sha'], 'Not the recorded green revision')
        return dict(status=phase, generation=state['generation'], inventory=current,
                    restore_sha=state['previous']['sha'] if phase == 'pending' and state['previous'] else None)

    source = state['sha'] if phase in ('pending', 'verified') else None
    if recovery:
        require(phase in ('pending', 'verified') and sha == source, 'Recovery must name the recorded green revision')
        previous = state['previous']
        require((action == 'recover' and phase == 'pending' and previous) or (action == 'withdraw' and not previous),
                'Recovery requires pending replacement; withdrawal requires a first stage')
        target = previous['sha'] if action == 'recover' else None
        pending = dict(state, status='pending', recovering=action == 'recover', withdrawing=action == 'withdraw')
        if action == 'withdraw':
            # Bind a network first observed after the original stage intent.
            pending['inventory'] = current
    else:
        require((action == 'stage') == (phase in ('absent', 'withdrawn')), 'Stage requires absence; update/rollback require ownership')
        require(sha != source, 'No same-release recreation')
        previous = {k: state[k] for k in ('sha', 'env_sha256')} if source else None
        generation = uuid.uuid4().hex
        target = sha
        pending = dict(status='pending', sha=sha, previous=previous, inventory=current, generation=generation,
                       network_generation=current['network_generation'] or generation,
                       source_previous=state['previous'] if source else None)

    env_hash = None
    desired, pins = {}, {}
    if target:
        values, env_hash = private_json(root / f'api-{target}.json')
        if action == 'rollback':
            prior = state['previous']
            require(prior and target == prior['sha'], 'Rollback requires the immediately previous sealed revision')
            require(env_hash == prior['env_sha256'], 'Prior sealed green env has changed')
        if action == 'recover':
            require(env_hash == previous['env_sha256'], 'Prior sealed green env has changed')
        pins = release(target, approved)
        desired = model(target, pins, values, pending['generation'], pending['network_generation'])
    receipt, digest, expires = authorize(root, action, source, target, env_hash, current, pending['generation'])
    if target:
        d.check_images(target, pins)
        # Render exactly the generated bytes before recording intent or changing Engine state.
        with tempfile.TemporaryDirectory(dir=root) as folder:
            candidate = Path(folder) / 'compose.json'
            save(candidate, desired)
            require(private_json(candidate)[0] == desired, 'Invalid generated Compose input')
            check_render(json.loads(d.render(candidate)), desired)
    d.check_reservations(current)
    require(d.inventory(partial=True) == current, 'Green inventory changed before recording intent')
    require(private_json(receipt)[1] == digest, 'Owner operation receipt changed during preflight')
    deadline(expires)
    if not recovery:
        pending['env_sha256'] = env_hash
    # Consume first; the pending journal's directory fsync commits both before
    # Docker writes. A crash here needs a fresh receipt, even without a journal.
    receipt.unlink()
    save(state_path, pending)
    if target:
        save(root / 'compose.json', desired)
    remaining = remove_drained(d, current, expires)
    if action == 'withdraw':
        if remaining['network']:
            d.check_reservations(remaining)
            require(d.inventory(partial=True) == remaining, 'Green network changed before withdrawal')
            deadline(expires)
            d.docker('network', 'rm', remaining['network'])
        require(d.inventory() == EMPTY, 'Green withdrawal incomplete')
        save(state_path, dict(status='withdrawn', sha=sha, generation=pending['generation'], inventory=EMPTY))
        return EMPTY

    assert target is not None
    d.check_images(target, pins)
    d.check_reservations(remaining)
    require(d.inventory(partial=True) == remaining, 'Green inventory changed before up')
    require(private_json(root / 'compose.json')[0] == desired, 'Green Compose input changed before up')
    deadline(expires)
    d.compose('up', '-d', '--no-build', '--pull', 'never', '--no-deps', *SERVICES)
    result = d.inventory()
    readback(result, target, pins, pending['generation'])
    require((not remaining['network'] or result['network'] == remaining['network'])
            and result['network_generation'] == pending['network_generation'], 'Green network was replaced')
    probe(target)
    require(d.inventory() == result, 'Green inventory changed during readiness checks')
    save(state_path, dict(status='verified', sha=target, previous=pending['source_previous'] if recovery else previous,
                          generation=pending['generation'], network_generation=pending['network_generation'],
                          inventory=result, env_sha256=env_hash))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('stage', 'update', 'rollback', 'status', 'recover', 'withdraw'))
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
        lock = os.open(ROOT, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fcntl.flock(lock, (fcntl.LOCK_SH if args.action == 'status' else fcntl.LOCK_EX) | fcntl.LOCK_NB)
            result = transaction(Docker(call=partial(run, lock_fd=lock)), args.action, args.sha, APPROVED)
        finally:
            os.close(lock)
        print(json.dumps(dict(revision=args.sha, **result)))
    except Hold as exc:
        parser.exit(1, f'HOLD: {exc}\n')
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        parser.exit(1, 'HOLD: Missing, invalid or inaccessible local input/state; no automatic repair\n')


if __name__ == '__main__':
    main()
