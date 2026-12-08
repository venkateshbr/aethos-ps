"""Daemon-free tests; never use the real Docker socket."""
from collections.abc import Callable
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'green', Path(__file__).with_name('hostinger-green530.py')
)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

A, B = 'a' * 40, 'b' * 40
PLATFORM = {'os': 'linux', 'architecture': 'amd64'}
NET_ID = 'f' * 64
GEN = '4' * 32
MANIFESTS = {s: json.dumps(dict(schemaVersion=2, mediaType=g.MANIFEST_TYPES[0],
    config={'digest': 'sha256:' + i * 64}, layers=[])).encode()
    for s, i in zip(g.SERVICES, '123', strict=True)}
PINS = {s: dict(manifest='sha256:' + hashlib.sha256(raw).hexdigest(),
    config_digest=json.loads(raw)['config']['digest'], image_entrypoint=None,
    image_cmd=(['/app/.venv/bin/python', '-m', 'app.green530'] if s == 'api'
               else ['nginx', '-g', 'daemon off;']), argv=sum(g.STARTUP[s], []))
    for s, raw in MANIFESTS.items()}
SEALS = {sha: dict(base=g.BASE, green_contract=g.FIRST, artifact_sha256='c' * 64,
                   artifact_id=1, images=PINS) for sha in (A, B)}
ENV = {k: 'synthetic-$x-${NAME}' for k in g.REQUIRED}


class FakeDocker:
    """Fake command transport, including Compose recreation and inspect readback."""

    def __init__(self, root):
        self.root = root
        self.calls = []
        self.sequence = 0
        self.net: dict | None = None
        self.containers = []
        self.foreign_ports = {}
        self.carrier = False
        self.fail_up = False
        self.image_override = {}
        self.inspect_override = {}
        self.render_override: Callable[[dict], None] | None = None
        self.running_override: Callable[[dict], None] | None = None
        self.after_mutation: Callable[[], None] | None = None
        self.partial_count: int | None = None
        self.blue = {'api': 'retained-api', 'worker': 'sole-worker', 'migrate': 'exited'}

    def __call__(self, *argv):
        self.calls.append(argv)
        if argv[:4] == ('/usr/sbin/ip', '-4', '-j', 'route'):
            return '[]'
        if argv[:4] == ('/usr/sbin/ip', '-j', 'link', 'show'):
            return json.dumps([{'ifname': g.BRIDGE}] if self.net else [])
        if argv[0] == '/usr/bin/ss':
            return ''
        assert argv[0] == '/usr/bin/docker', argv
        args = argv[1:]
        if args[:2] == ('ps', '-aq'):
            if '--filter' in args and args[-1].startswith('name='):
                return '\n'.join(c['Id'] for c in self.containers if args[-1] == f"name=^{c['Name']}$")
            ids = [c['Id'] for c in self.containers]
            if '--filter' not in args:
                ids += ['retained-api', 'sole-worker', 'exited']
            return '\n'.join(ids)
        if args[:2] == ('ps', '-q'):
            return 'carrier-id' if self.carrier else ''
        if args[:2] == ('network', 'ls'):
            return NET_ID if self.net else ''
        if args[:2] == ('network', 'inspect'):
            assert args[2:] == (NET_ID,)
            return json.dumps([self.net])
        if args[:3] == ('container', 'inspect', '--format'):
            assert args[3] == '{{json .HostConfig.PortBindings}}'
            return '\n'.join(json.dumps(self.foreign_ports.get(i)) for i in args[4:])
        if args[:2] == ('container', 'inspect'):
            assert set(args[2:]) == {c['Id'] for c in self.containers}
            return json.dumps(self.containers)
        if args[:3] == ('container', 'rm', '--force'):
            (cid,) = args[3:]
            assert self.net
            self.net['Containers'].pop(cid, None)
            self.containers = [c for c in self.containers if c['Id'] != cid]
            if self.after_mutation:
                self.after_mutation()
            return ''
        if args[:2] == ('network', 'rm'):
            assert args[2:] == (NET_ID,) and not self.containers
            self.net = None
            return ''
        if args[:2] == ('image', 'inspect'):
            assert args[2:4] == ('--platform', 'linux/amd64')
            ref = args[4]
            svc = ref.split(':')[0].rsplit('-', 1)[-1]
            sha = ref.split(':')[1].split('@')[0]
            pin = PINS[svc]
            return json.dumps([{'Id': pin['manifest'], 'Os': 'linux', 'Architecture': 'amd64',
                                'Descriptor': {'digest': pin['manifest'], 'mediaType': g.MANIFEST_TYPES[0]},
                                'Config': {'Labels': {'org.opencontainers.image.revision': sha,
                                                      'tech.ishirock.aethos.build-target': 'green530'},
                                           'Cmd': pin['image_cmd'], **self.image_override},
                                'RepoDigests': [ref.split(':')[0] + '@' + pin['manifest']], **self.inspect_override}])
        assert args[:8] == ('compose', '--project-name', g.PROJECT, '--project-directory', str(self.root),
                            '--env-file', '/dev/null', '-f'), args
        model = json.loads(Path(args[8]).read_text())
        if args[9:] == ('config', '--format', 'json'):
            rendered = dict(name=g.PROJECT, **model)
            for name, service in rendered['services'].items():
                service['networks'] = {'app': None}
                if name in g.PORTS:
                    service['ports'] = [dict(mode='ingress', host_ip='127.0.0.1', target=80,
                                             published=str(g.PORTS[name]), protocol='tcp')]
            if self.render_override:
                self.render_override(rendered)
            return json.dumps(rendered)
        assert args[8] == str(self.root / 'compose.json')
        assert args[9:] == ('up', '-d', '--no-build', '--pull', 'never', '--no-deps', *g.SERVICES), args
        assert not self.containers
        if self.fail_up:
            raise g.Hold('Injected interrupted apply')
        self.sequence += 1
        net = model['networks']['app']
        members = {}
        ipam = [{k.capitalize(): v for k, v in item.items()} for item in net['ipam']['config']]
        self.net = dict(Id=NET_ID, Name=net['name'], Driver='bridge', Scope='local', Options=net['driver_opts'],
                        IPAM={'Config': ipam}, EnableIPv6=False, Internal=False,
                        Labels={**net['labels'], 'com.docker.compose.project': g.PROJECT,
                                'com.docker.compose.network': 'app'}, Containers=members)
        self.containers = []
        for svc, model_svc in model['services'].items():
            cid = hashlib.sha256(f'{self.sequence}-{svc}'.encode()).hexdigest()
            members[cid] = {}
            labs = {**model_svc['labels'], **{'com.docker.compose.' + k: v for k, v in {
                'service': svc, 'project': g.PROJECT, 'oneoff': 'False', 'container-number': '1',
                'project.working_dir': str(self.root), 'project.config_files': str(self.root / 'compose.json'),
            }.items()}}
            binds = {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(g.PORTS[svc])}]} if svc in g.PORTS else {}
            endpoint = dict(NetworkID=NET_ID, EndpointID=cid, GlobalIPv6Address='', Aliases=[svc])
            self.containers.append(dict(
                Id=cid, Image=PINS[svc]['manifest'], Name=f'/{g.PROJECT}-{svc}-1', Mounts=[],
                Config=dict(Labels=labs, Image=model_svc['image'], Entrypoint=model_svc['entrypoint'],
                            Cmd=model_svc['command']), State=dict(Running=True, Status='running', Pid=100, StartedAt=cid),
                Path=model_svc['entrypoint'][0], Args=model_svc['command'],
                NetworkSettings=dict(Ports=binds, Networks={g.NETWORK: endpoint}),
                HostConfig=dict(NetworkMode=g.NETWORK, Privileged=False, RestartPolicy={'Name': 'no'}, PortBindings=binds),
                ImageManifestDescriptor={'digest': PINS[svc]['manifest'], 'mediaType': g.MANIFEST_TYPES[0], 'platform': PLATFORM},
            ))
            if self.running_override:
                self.running_override(self.containers[-1])
            if len(self.containers) == self.partial_count:
                raise g.Hold('Injected partial recreate')
        return ''


class Transaction(unittest.TestCase):
    # Production inputs require uid 0. This in-memory fixture still tests file mode
    # and persisted transaction behavior, independently of the CI runner's UID.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.fake = FakeDocker(self.root)
        self.d = g.Docker(self.fake, self.root)
        self.probes = []
        for svc, raw in MANIFESTS.items():
            manifest = self.root / f"manifest-{PINS[svc]['manifest'][7:]}.json"
            manifest.write_bytes(raw)
            manifest.chmod(0o600)
        orig = os.fstat
        if os.geteuid() != 0:
            def root_stat(fd):
                out = list(orig(fd))
                out[4] = 0
                return os.stat_result(out)
            uid = patch.object(g.os, 'fstat', side_effect=root_stat)
            uid.start()
            self.addCleanup(uid.stop)

    def prepare(self, action, target, active=None, *, expires=None):
        env_path = self.root / f'api-{target}.json'
        if not env_path.exists():
            g.save(env_path, ENV)
        _, env_hash = g.private_json(env_path)
        g.save(self.root / 'apply.json', dict(action=action, to_sha=target, from_sha=active,
               env_sha256=env_hash, expires=expires if expires is not None else int(time.time()) + 60,
               gates={key: 'synthetic receipt' for key in g.GATES}, inventory=self.d.inventory()))

    def apply(self, action, target):
        return g.transaction(self.d, action, target, SEALS, self.probes.append)

    def assert_no_up(self):
        self.assertFalse(any('up' in call for call in self.fake.calls))

    def test_preflight_rejects_unreviewed_image_cmd(self):
        self.fake.image_override = {'Cmd': ['migrate']}
        self.prepare('stage', A)
        with self.assertRaisesRegex(g.Hold, 'image defaults mismatch'):
            self.apply('stage', A)
        self.assert_no_up()

    def test_preflight_rejects_legacy_target_without_image_write(self):
        self.fake.image_override = {'Labels': {'org.opencontainers.image.revision': A},
                                    'Cmd': PINS['api']['image_cmd']}
        self.prepare('stage', A)
        with self.assertRaisesRegex(g.Hold, 'image defaults mismatch'):
            self.apply('stage', A)
        self.assert_no_up()

    def test_seal_rejects_legacy_api_image_cmd(self):
        bad = {**PINS, 'api': {**PINS['api'], 'image_cmd': ['sh', '-c', 'uvicorn app.main:app']}}
        with self.assertRaisesRegex(g.Hold, 'Invalid image/startup seal'):
            g.release(A, {A: {**SEALS[A], 'images': bad}})

    def test_pending_status_after_readiness_failure_is_read_only(self):
        self.prepare('stage', A)
        with self.assertRaisesRegex(g.Hold, 'readiness interrupted'):
            g.transaction(self.d, 'stage', A, SEALS, lambda _: g.require(False, 'readiness interrupted'))
        before = (self.root / 'state.json').read_bytes()
        result = self.apply('status', A)
        self.assertEqual(result['status'], 'pending')
        self.assertEqual((self.root / 'state.json').read_bytes(), before)

    def mutations(self):
        return [c for c in self.fake.calls if 'up' in c or 'rm' in c]

    def prepare_recovery(self, action, attempted):
        status = self.apply('status', attempted)
        target = status['restore_sha'] if action == 'recover' else None
        env_hash = g.private_json(self.root / f'api-{target}.json')[1] if target else None
        g.save(self.root / 'recovery.json', dict(action=action, from_sha=attempted, to_sha=target,
               env_sha256=env_hash, expires=int(time.time()) + 60, generation=status['generation'],
               inventory=status['inventory'],
               gates={key: 'fixture' for key in (*g.GATES, 'separate_green_recovery_approval')}))

    def test_preflight_identity_and_profile_rejections(self):
        for override in ({'Architecture': 'arm64'}, {'Descriptor': None},
                         {'Id': PINS['api']['config_digest']}, {'Descriptor': {'digest': PINS['timesheet']['manifest']}}):
            with self.subTest(override=override):
                self.fake.inspect_override = override
                self.prepare('stage', A)
                with self.assertRaisesRegex(g.Hold, 'manifest or config identity mismatch'):
                    self.apply('stage', A)
        self.fake.inspect_override = {}
        pins = {**PINS, 'api': {**PINS['api'], 'config_digest': 'sha256:' + 'e' * 64}}
        with self.assertRaisesRegex(g.Hold, 'manifest or config identity mismatch'):
            g.transaction(self.d, 'stage', A, {A: {**SEALS[A], 'images': pins}}, self.probes.append)
        for change in (lambda m: m['services'].update(worker={}),
                       lambda m: m['services']['api'].update(profiles=['migrate']),
                       lambda m: m['services']['api'].update(entrypoint=['migrate'])):
            self.fake.render_override = change
            with self.assertRaisesRegex(g.Hold, 'Unexpected Compose|Unexpected rendered'):
                self.apply('stage', A)
        self.assertEqual(self.mutations(), [])
        self.assertFalse((self.root / 'state.json').exists())

    def test_effective_path_mismatch_is_never_verified(self):
        self.fake.running_override = lambda c: c.update(Path='/wrong')
        self.prepare('stage', A)
        with self.assertRaisesRegex(g.Hold, 'sealed image and startup'):
            self.apply('stage', A)
        self.assertEqual(self.probes, [])
        self.assertEqual(g.private_json(self.root / 'state.json')[0]['status'], 'pending')

    def test_partial_update_and_interrupted_recovery_require_new_receipts(self):
        blue = self.fake.blue.copy()
        self.prepare('stage', A)
        first = self.apply('stage', A)
        self.prepare('update', B, A)
        self.fake.partial_count = 1
        with self.assertRaisesRegex(g.Hold, 'partial recreate'):
            self.apply('update', B)
        status = self.apply('status', B)
        self.assertEqual((status['status'], status['restore_sha']), ('pending', A))
        self.assertEqual(set(status['inventory']['services']), {'api'})
        self.fake.calls.clear()
        with self.assertRaises(FileNotFoundError):
            self.apply('recover', B)
        self.assertEqual(self.mutations(), [])
        self.prepare_recovery('recover', B)
        with self.assertRaisesRegex(g.Hold, 'partial recreate'):
            self.apply('recover', B)
        self.assertFalse((self.root / 'recovery.json').exists())
        self.fake.partial_count = None
        self.prepare_recovery('recover', B)
        restored = self.apply('recover', B)
        self.assertEqual(restored['network'], first['network'])
        self.assertEqual(self.apply('status', A)['status'], 'verified')
        self.assertEqual(self.probes, [A, A])
        self.assertEqual(self.fake.blue, blue)

    def test_first_stage_withdraw_after_full_recreate_before_readiness(self):
        self.prepare('stage', A)
        with self.assertRaisesRegex(g.Hold, 'readiness interrupted'):
            g.transaction(self.d, 'stage', A, SEALS, lambda _: g.require(False, 'readiness interrupted'))
        self.prepare_recovery('withdraw', A)
        self.assertEqual(self.apply('withdraw', A), g.EMPTY)
        self.assertEqual(self.apply('status', A)['status'], 'withdrawn')
        self.assertFalse((self.root / 'recovery.json').exists())

    def test_stopped_created_container_can_be_withdrawn_but_not_adopted(self):
        self.prepare('stage', A)
        self.fake.partial_count = 1
        with self.assertRaisesRegex(g.Hold, 'partial recreate'):
            self.apply('stage', A)
        c = self.fake.containers[0]
        c['State'].update(Running=False, Status='created', Pid=0)
        c['NetworkSettings'].update(Networks={}, Ports=None)
        assert self.fake.net is not None
        self.fake.net['Containers'].clear()
        self.prepare_recovery('withdraw', A)
        before = c['Config']['Labels'][g.GENERATION]
        c['Config']['Labels'][g.GENERATION] = '9' * 32
        self.fake.calls.clear()
        with self.assertRaisesRegex(g.Hold, 'sealed image and startup'):
            self.apply('withdraw', A)
        self.assertEqual(self.mutations(), [])
        c['Config']['Labels'][g.GENERATION] = before
        self.assertEqual(self.apply('withdraw', A), g.EMPTY)

    def test_expiry_between_removals_preserves_recoverable_pending(self):
        self.prepare('stage', A)
        self.apply('stage', A)
        self.prepare('update', B, A, expires=110)
        self.fake.calls.clear()
        with patch.object(g.time, 'time', return_value=100) as clock:
            self.fake.after_mutation = lambda: setattr(clock, 'return_value', 111)
            with self.assertRaisesRegex(g.Hold, 'expired owner operation receipt'):
                self.apply('update', B)
        self.fake.after_mutation = None
        self.assertEqual(len(self.mutations()), 1)
        self.assertEqual(len(self.apply('status', B)['inventory']['services']), 2)
        self.prepare_recovery('recover', B)
        self.apply('recover', B)

    def test_expiry_at_final_up_boundary_blocks_start(self):
        self.prepare('stage', A, expires=110)
        checks = self.d.check_images
        with patch.object(g.time, 'time', return_value=100) as clock:
            def expire_on_final_image_check(*args):
                checks(*args)
                if (self.root / 'state.json').exists():
                    clock.return_value = 111
            with patch.object(self.d, 'check_images', side_effect=expire_on_final_image_check):
                with self.assertRaisesRegex(g.Hold, 'expired owner operation receipt'):
                    self.apply('stage', A)
        self.assertEqual(self.mutations(), [])

    def test_stage_update_rollback(self):
        blue = self.fake.blue.copy()
        self.prepare('stage', A)
        first = self.apply('stage', A)
        self.assertEqual(self.apply('status', A)['inventory'], first)
        self.assertFalse((self.root / 'apply.json').exists())
        self.prepare('update', B, A)
        second = self.apply('update', B)
        self.prepare('rollback', A, B)
        third = self.apply('rollback', A)
        self.assertEqual(self.probes, [A, B, A])
        self.assertEqual(len({first['network'], second['network'], third['network']}), 1)
        for svc in g.SERVICES:
            self.assertEqual(len({i['services'][svc]['id'] for i in (first, second, third)}), 3)
        self.assertEqual(self.fake.blue, blue)

    def test_no_adoption_even_with_matching_labels(self):
        self.prepare('stage', A)
        self.apply('stage', A)
        (self.root / 'state.json').unlink()
        self.fake.calls.clear()
        with self.assertRaisesRegex(g.Hold, 'ownership receipt'):
            self.apply('stage', A)
        self.assert_no_up()

    def test_unknown_project_labels_are_rejected(self):
        self.prepare('stage', A)
        self.apply('stage', A)
        del self.fake.containers[0]['Config']['Labels'][g.OWNER]
        self.fake.calls.clear()
        with self.assertRaisesRegex(g.Hold, 'Unowned or drifted'):
            self.apply('status', A)
        self.assert_no_up()

    def test_carrier_running_refuses_update(self):
        self.prepare('stage', A)
        self.apply('stage', A)
        self.prepare('update', B, A)
        self.fake.calls.clear()
        self.fake.carrier = True
        with self.assertRaisesRegex(g.Hold, 'carrier is still running'):
            self.apply('update', B)
        self.assert_no_up()

    def test_collision_in_foreign_host_binding(self):
        self.prepare('stage', A)
        self.fake.foreign_ports['exited'] = {'80/tcp': [{'HostIp': '', 'HostPort': '18080'}]}
        with self.assertRaisesRegex(g.Hold, 'port collision'):
            self.apply('stage', A)
        self.assert_no_up()

    def test_expired_approval(self):
        self.prepare('stage', A, expires=1)
        with self.assertRaisesRegex(g.Hold, 'operation receipt'):
            self.apply('stage', A)
        self.assert_no_up()

    def test_missing_owner_env(self):
        self.prepare('stage', A)
        (self.root / f'api-{A}.json').unlink()
        with self.assertRaises(FileNotFoundError):
            self.apply('stage', A)
        self.assert_no_up()

    def test_env_symlink_is_rejected(self):
        self.prepare('stage', A)
        path = self.root / f'api-{A}.json'
        moved = path.rename(self.root / 'renamed.json')
        path.symlink_to(moved)
        with self.assertRaises(OSError):
            self.apply('stage', A)
        self.assert_no_up()

    def test_pending_not_auto_retried(self):
        self.prepare('stage', A)
        self.fake.fail_up = True
        with self.assertRaisesRegex(g.Hold, 'interrupted'):
            self.apply('stage', A)
        self.fake.calls.clear()
        with self.assertRaisesRegex(g.Hold, 'Pending'):
            self.apply('stage', A)
        self.assertEqual(self.fake.calls, [])

    def test_rollback_does_not_accept_edited_old_env(self):
        self.prepare('stage', A)
        self.apply('stage', A)
        self.prepare('update', B, A)
        self.apply('update', B)
        g.save(self.root / f'api-{A}.json', {k: 'replacement' for k in ENV})
        self.prepare('rollback', A, B)
        self.fake.calls.clear()
        with self.assertRaisesRegex(g.Hold, 'Prior sealed green env has changed'):
            self.apply('rollback', A)
        self.assert_no_up()


class SyntheticReadiness(unittest.TestCase):
    class Response(io.BytesIO):
        status = 200

    def test_both_proxies_are_checked_without_a_socket(self):
        class LocalOnly:
            def __init__(self):
                self.urls = []

            def open(self, url, timeout):
                self.urls.append(url)
                return SyntheticReadiness.Response(json.dumps({'status': 'ready', 'build_sha': A}).encode())

        fixture = LocalOnly()
        with patch.object(g.urllib.request, 'build_opener', return_value=fixture):
            g.readiness(A)
        self.assertEqual(fixture.urls, [f'http://127.0.0.1:{p}/health/ready' for p in (18080, 18081)])

    def test_one_stale_nginx_blocks(self):
        first = self.Response(json.dumps({'status': 'ready', 'build_sha': A}).encode())
        stale = self.Response(json.dumps({'status': 'ready', 'build_sha': B}).encode())
        with (patch.object(g.urllib.request, 'build_opener') as opener,
              patch.object(g.time, 'monotonic', side_effect=[0, 1, 91]), patch.object(g.time, 'sleep')):
            opener.return_value.open.side_effect = [first, stale]
            with self.assertRaisesRegex(g.Hold, 'Both nginx chains'):
                g.readiness(A)


class OfflineCompose(unittest.TestCase):
    def test_effective_model(self):
        binary = os.getenv('GREEN530_COMPOSE_BIN')
        if not binary:
            self.skipTest('SKIPPED: pinned offline Compose not requested (set GREEN530_COMPOSE_BIN)')
        path = Path(binary)
        checksum = 'a0298760c9772d2c06888fc8703a487c94c3c3b0134adeef830742a2fc7647b4'
        if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
            self.fail('UNAVAILABLE: pinned Compose executable missing')
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != checksum:
            self.fail('UNAVAILABLE: Compose binary checksum mismatch (expected Linux x86_64 v5.1.3)')
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent)
            compose = root / 'synthetic.json'
            desired = g.model(A, PINS, ENV, GEN, GEN)
            compose.write_text(json.dumps(desired))
            socket = f'unix://{root / "absent.sock"}'
            result = subprocess.run([binary, '--project-name', g.PROJECT, '--project-directory', parent,
                                     '--env-file', '/dev/null', '-f', str(compose), 'config', '--format', 'json'],
                                    cwd=parent, env={'HOME': parent, 'PATH': '/usr/bin:/bin', 'DOCKER_HOST': socket},
                                    capture_output=True, check=True, timeout=20)
            model = json.loads(result.stdout)
            g.check_render(model, desired)
            self.assertFalse(Path(socket.removeprefix('unix://')).exists())


class Contract(unittest.TestCase):
    def test_integrated_green_stage_never_starts_legacy_combined_broker(self):
        entry, args = g.STARTUP['api']
        self.assertEqual(entry, ['/app/.venv/bin/uvicorn'])
        self.assertEqual(args, ['app.main:create_web_app', '--factory', '--host', '0.0.0.0',
                                '--port', '8080', '--workers', '1', '--no-proxy-headers'])
        self.assertNotIn('app.main:app', sum((list(x) for x in g.STARTUP['api']), []))

    def test_publisher_explicitly_builds_all_green_targets(self):
        workflow = Path(__file__).resolve().parents[2] / '.github/workflows/publish-hostinger-530.yml'
        text = workflow.read_text()
        self.assertIn('docker buildx build --platform linux/amd64 --target green530 --push', text)
        self.assertIn('bp api backend Dockerfile', text)
        self.assertIn('bp frontend frontend Dockerfile.prod', text)
        self.assertIn('bp timesheet frontend Dockerfile.timesheet.prod', text)
        for dockerfile in ('backend/Dockerfile', 'frontend/Dockerfile.prod',
                           'frontend/Dockerfile.timesheet.prod'):
            source = (workflow.parents[2] / dockerfile).read_text()
            stage = source.split('FROM runtime AS green530\n', 1)[1].split('FROM runtime AS legacy', 1)[0]
            self.assertIn('LABEL tech.ishirock.aethos.build-target="green530"', stage)
        for dockerfile in ('frontend/Dockerfile.prod', 'frontend/Dockerfile.timesheet.prod'):
            source = (workflow.parents[2] / dockerfile).read_text()
            stage = source.split('FROM runtime AS green530\n', 1)[1].split('FROM runtime AS legacy', 1)[0]
            self.assertIn('COPY nginx.green530-deny.conf /etc/nginx/aethos/green530.conf', stage)

    def test_no_unpublished_revision(self):
        with self.assertRaisesRegex(g.Hold, 'published and approved'):
            g.release(g.FIRST, {})

    def test_fixed_model(self):
        model = g.model(A, PINS, ENV, GEN, GEN)
        self.assertEqual(set(model['services']), {'api', 'frontend', 'timesheet'})
        self.assertNotIn('ports', model['services']['api'])
        self.assertTrue(all(x['labels']['traefik.enable'] == 'false'
                            for x in model['services'].values()))

    def test_operator_credential_not_app_input(self):
        with self.assertRaises(g.Hold):
            g.app_env({**{k: 'synthetic' for k in g.REQUIRED}, 'HOSTINGER_API_TOKEN': 'synthetic'})


if __name__ == '__main__':
    unittest.main()
