"""Daemon-free tests; never use the real Docker socket."""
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
PINS = {s: {'digest': 'sha256:' + d * 64, 'id': 'sha256:' + i * 64, 'manifest': 'sha256:' + m * 64}
        for s, d, i, m in zip(g.SERVICES, '123', '456', '789', strict=True)}
SEALS = {sha: dict(base=g.BASE, green_contract=g.FIRST, artifact_sha256='c' * 64,
                   artifact_id=1, images=PINS) for sha in (A, B)}
ENV = {k: 'synthetic-$x-${NAME}' for k in g.REQUIRED}


class FakeDocker:
    """Fake command transport, including Compose recreation and inspect readback."""

    def __init__(self, root):
        self.root = root
        self.calls = []
        self.sequence = 0
        self.net = None
        self.containers = []
        self.foreign_ports = {}
        self.carrier = False
        self.fail_up = False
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
                return ''
            ids = [c['Id'] for c in self.containers]
            if '--filter' not in args:
                ids += ['retained-api', 'sole-worker', 'exited']
            return '\n'.join(ids)
        if args[:2] == ('ps', '-q'):
            return 'carrier-id' if self.carrier else ''
        if args[:2] == ('network', 'ls'):
            return 'net-id' if self.net else ''
        if args[:2] == ('network', 'inspect'):
            assert args[2:] == ('net-id',)
            return json.dumps([self.net])
        if args[:3] == ('container', 'inspect', '--format'):
            assert args[3] == '{{json .HostConfig.PortBindings}}'
            return '\n'.join(json.dumps(self.foreign_ports.get(i)) for i in args[4:])
        if args[:2] == ('container', 'inspect'):
            assert set(args[2:]) == {c['Id'] for c in self.containers}
            return json.dumps(self.containers)
        if args[:2] == ('image', 'inspect'):
            ref = args[2]
            svc = ref.split(':')[0].rsplit('-', 1)[-1]
            sha = ref.split(':')[1].split('@')[0]
            pin = PINS[svc]
            return json.dumps([{'Id': pin['id'], 'Os': 'linux', 'Architecture': 'amd64',
                                'Config': {'Labels': {'org.opencontainers.image.revision': sha}},
                                'RepoDigests': [ref.split(':')[0] + '@' + pin['digest']]}])
        assert args[:9] == ('compose', '--project-name', g.PROJECT, '--project-directory', str(self.root),
                            '--env-file', '/dev/null', '-f', str(self.root / 'compose.json')), args
        if args[9:] == ('config', '--quiet'):
            return ''
        assert args[9:] == ('up', '-d', '--no-build', '--pull', 'never', '--no-deps',
                            '--force-recreate', *g.SERVICES), args
        if self.fail_up:
            raise g.Hold('Injected interrupted apply')
        self.sequence += 1
        model = json.loads((self.root / 'compose.json').read_text())
        net = model['networks']['app']
        members = {}
        ipam = [{k.capitalize(): v for k, v in item.items()} for item in net['ipam']['config']]
        self.net = dict(Id='net-id', Name=net['name'], Driver='bridge', Scope='local', Options=net['driver_opts'],
                        IPAM={'Config': ipam}, EnableIPv6=False, Internal=False,
                        Labels={**net['labels'], 'com.docker.compose.project': g.PROJECT,
                                'com.docker.compose.network': 'app'}, Containers=members)
        self.containers = []
        for svc, model_svc in model['services'].items():
            cid = f'{self.sequence}-{svc}'
            members[cid] = {}
            labs = {**model_svc['labels'], **{'com.docker.compose.' + k: v for k, v in {
                'service': svc, 'project': g.PROJECT, 'oneoff': 'False', 'container-number': '1',
                'project.working_dir': str(self.root), 'project.config_files': str(self.root / 'compose.json'),
            }.items()}}
            binds = {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': str(g.PORTS[svc])}]} if svc in g.PORTS else {}
            endpoint = dict(NetworkID='net-id', EndpointID=cid, GlobalIPv6Address='', Aliases=[svc])
            self.containers.append(dict(
                Id=cid, Image=PINS[svc]['id'], Name=f'/{g.PROJECT}-{svc}-1', Mounts=[],
                Config=dict(Labels=labs, Image=model_svc['image']), State=dict(Running=True, Pid=100, StartedAt=cid),
                NetworkSettings=dict(Ports=binds, Networks={g.NETWORK: endpoint}),
                HostConfig=dict(Privileged=False, RestartPolicy={'Name': 'no'}, PortBindings=binds),
                ImageManifestDescriptor={'digest': PINS[svc]['manifest']},
            ))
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

    def test_stage_update_rollback(self):
        blue = self.fake.blue.copy()
        self.prepare('stage', A)
        first = self.apply('stage', A)
        self.assertEqual(self.apply('status', A), first)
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


@unittest.skipUnless(os.getenv('GREEN530_OFFLINE_COMPOSE') == '1', 'opt in to local Compose parser (no Docker socket)')
class OfflineCompose(unittest.TestCase):
    def test_effective_model(self):
        with tempfile.TemporaryDirectory() as parent:
            root = Path(parent)
            compose = root / 'synthetic.json'
            compose.write_text(json.dumps(g.model(A, PINS, ENV)))
            socket = f'unix://{root / "absent.sock"}'
            result = subprocess.run(['/usr/bin/docker', '--host', socket, 'compose', '--project-name', g.PROJECT,
                                     '--project-directory', parent, '--env-file', '/dev/null', '-f', str(compose),
                                     'config', '--format', 'json'], cwd=parent,
                                    env={'HOME': parent, 'PATH': '/usr/bin:/bin', 'DOCKER_HOST': socket},
                                    capture_output=True, check=True, timeout=20)
            model = json.loads(result.stdout)
            self.assertEqual(model['name'], g.PROJECT)
            self.assertEqual(set(model['services']), set(g.SERVICES))
            self.assertFalse(model.get('volumes'))
            services = model['services']
            self.assertFalse(services['api'].get('ports'))
            # Compose re-escapes dollars when serializing config for reuse as input.
            self.assertEqual(services['api']['environment']['DATABASE_URL'], ENV['DATABASE_URL'].replace('$', '$$'))
            self.assertEqual(set(model['networks']), {'app'})
            for name, service in services.items():
                self.assertEqual(service['image'], g.image_ref(name, A, PINS[name]))
                self.assertEqual(service['labels']['traefik.enable'], 'false')
                self.assertFalse(service.get('build') or service.get('volumes'))
                if name != 'api':
                    self.assertFalse(service.get('environment'))
                    (port,) = service['ports']
                    self.assertEqual((port['host_ip'], port['published'], port['target']),
                                     ('127.0.0.1', str(g.PORTS[name]), 80))


class Contract(unittest.TestCase):
    def test_no_unpublished_revision(self):
        with self.assertRaisesRegex(g.Hold, 'published and approved'):
            g.release(g.FIRST, {})

    def test_fixed_model(self):
        images = {s: {'digest': 'sha256:' + 'a'*64, 'id': 'sha256:' + 'b'*64,
                      'manifest': 'sha256:' + 'c'*64} for s in g.SERVICES}
        model = g.model(g.FIRST, images, {key: 'synthetic' for key in g.REQUIRED})
        self.assertEqual(set(model['services']), {'api', 'frontend', 'timesheet'})
        self.assertNotIn('ports', model['services']['api'])
        self.assertTrue(all(x['labels']['traefik.enable'] == 'false'
                            for x in model['services'].values()))

    def test_operator_credential_not_app_input(self):
        with self.assertRaises(g.Hold):
            g.app_env({**{k: 'synthetic' for k in g.REQUIRED}, 'HOSTINGER_API_TOKEN': 'synthetic'})


if __name__ == '__main__':
    unittest.main()
