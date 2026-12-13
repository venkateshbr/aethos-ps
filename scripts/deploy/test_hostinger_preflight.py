import contextlib
import io
import json
import unittest
from unittest.mock import patch

import hostinger_preflight as preflight


class PreflightTest(unittest.TestCase):
    def setUp(self):
        self.running = {'id': 'a' * 12, 'image': 'registry/example:v1', 'state': 'running'}
        self.stopped = {'id': 'b' * 64, 'image': 'registry/example:v1', 'state': 'exited'}
        self.project = {'name': 'aethos-ps', 'path': '/private/compose.yml',
                        'containers': [self.running, self.stopped]}
        self.responses = {
            preflight.VM: {'id': 1695814},
            preflight.PROJECTS: [{'name': 'unrelated'}, self.project],
            preflight.CONTAINERS: [dict(self.running, id='a' * 64)],
            preflight.CONTENTS: {'content': preflight.BASELINE_REF, 'environment': 'SECRET_CANARY'},
        }
        self.calls = []
        self.proof = {'path': '/private/compose.yml',
                      'running': {'a' * 64: 'registry/example:v1'}}

    def run_check(self, proof=None):
        def fetch(path):
            self.calls.append(path)
            return self.responses[path]

        return preflight.inspect(fetch, proof)

    def test_exact_project_host_inventory_and_pinned_reference(self):
        result = self.run_check(self.proof)
        self.assertEqual(self.calls, [preflight.VM, preflight.PROJECTS, preflight.CONTAINERS,
                                      preflight.CONTENTS])
        self.assertEqual(result, dict(vm='match', project='match', manager_running='match',
                                      host_running_and_path='match', source='reference_match',
                                      rollback='not_verifiable_by_get'))

    def test_missing_inventory_never_fetches_contents(self):
        result = self.run_check()
        self.assertEqual(result['manager_running'], 'match')
        self.assertEqual(result['host_running_and_path'], 'unavailable')
        self.assertEqual(result['source'], 'not_checked')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_wrong_inventory_never_fetches_contents(self):
        wrong = dict(self.proof, path='/another/compose.yml')
        self.assertEqual(self.run_check(wrong)['host_running_and_path'], 'mismatch')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_wrong_vm_stops(self):
        self.responses[preflight.VM]['id'] = 1695815
        self.assertEqual(self.run_check(self.proof)['vm'], 'mismatch')
        self.assertEqual(self.calls, [preflight.VM])

    def test_duplicate_project_stops(self):
        self.responses[preflight.PROJECTS].append(self.project)
        self.assertEqual(self.run_check(self.proof)['project'], 'ambiguous')
        self.assertNotIn(preflight.CONTAINERS, self.calls)

    def test_absent_project_stops(self):
        self.responses[preflight.PROJECTS].remove(self.project)
        self.assertEqual(self.run_check(self.proof)['project'], 'not_found')
        self.assertNotIn(preflight.CONTAINERS, self.calls)

    def test_running_set_disagrees(self):
        self.responses[preflight.CONTAINERS][0]['image'] = 'UNTRUSTED_CANARY'
        result = self.run_check(self.proof)
        self.assertEqual(result['manager_running'], 'mismatch')
        self.assertNotIn(preflight.CONTENTS, self.calls)
        self.assertNotIn('UNTRUSTED_CANARY', json.dumps(result))

    def test_conflicting_full_ids_never_match_on_short_prefix(self):
        self.running['id'] = 'a' * 12 + 'c' * 52
        self.assertEqual(self.run_check(self.proof)['manager_running'], 'mismatch')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_empty_running_sets_are_not_a_match(self):
        self.project['containers'] = [self.stopped]
        self.responses[preflight.CONTAINERS] = []
        result = self.run_check(self.proof)
        self.assertEqual(result['manager_running'], 'no_running_containers')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_ambiguous_prefix_is_unavailable(self):
        self.project['containers'].append(dict(self.running, id='a' * 12 + 'b' * 52))
        self.assertEqual(self.run_check(self.proof)['manager_running'], 'unavailable')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_redacted_or_alternate_source_is_not_verified(self):
        for content in (None, 'redacted', 'https://other.invalid/never-follow'):
            with self.subTest(content=content):
                self.responses[preflight.CONTENTS]['content'] = content
                self.calls.clear()
                self.assertEqual(self.run_check(self.proof)['source'], 'unavailable')
                self.assertEqual(len(self.calls), 4)

    def test_exact_inline_bytes(self):
        from hashlib import sha256

        content = 'services: {}\n'
        self.responses[preflight.CONTENTS]['content'] = content
        with patch.object(preflight, 'BASELINE_COMPOSE_SHA256', sha256(content.encode()).hexdigest()):
            self.assertEqual(self.run_check(self.proof)['source'], 'compose_bytes_match')

    def test_main_success_outputs_only_fixed_status_values(self):
        with (patch.dict(preflight.os.environ, {
                  'HOSTINGER_API_KEY': 'TOKEN_CANARY',
                  'HOSTINGER_PREFLIGHT_INVENTORY': json.dumps(self.proof),
              }, clear=True),
              patch.object(preflight, 'get_json', side_effect=lambda _, path: self.responses[path]),
              contextlib.redirect_stdout(io.StringIO()) as output,
              contextlib.redirect_stderr(io.StringIO()) as errors):
            self.assertEqual(preflight.main(), 0)
        self.assertEqual(json.loads(output.getvalue()), self.run_check(self.proof))
        self.assertEqual(len(output.getvalue().splitlines()), 1)
        self.assertEqual(errors.getvalue(), '')

    def test_host_mismatch_uses_full_id_when_supplied(self):
        self.proof['running'] = {'a' * 12 + 'c' * 52: 'registry/example:v1'}
        self.assertEqual(self.run_check(self.proof)['host_running_and_path'], 'mismatch')
        self.assertNotIn(preflight.CONTENTS, self.calls)

    def test_main_logs_only_statuses_and_suppresses_provider_errors(self):
        with (patch.dict(preflight.os.environ, {'HOSTINGER_API_KEY': 'TOKEN_CANARY'}, clear=True),
              patch.object(preflight, 'get_json', side_effect=OSError('PRIVATE_CANARY')),
              contextlib.redirect_stdout(io.StringIO()) as output,
              contextlib.redirect_stderr(io.StringIO()) as errors):
            self.assertEqual(preflight.main(), 1)
        self.assertEqual(json.loads(output.getvalue())['vm'], 'unavailable')
        self.assertEqual(errors.getvalue(), '')
        self.assertNotIn('CANARY', output.getvalue())


class TransportTest(unittest.TestCase):
    def test_get_fixed_tls_origin_no_body(self):
        with patch.object(preflight.http.client, 'HTTPSConnection') as connection:
            client = connection.return_value
            response = client.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"id":1695814}'
            self.assertEqual(preflight.get_json('fixture-token', preflight.VM), {'id': 1695814})
            self.assertEqual(connection.call_args.args, ('developers.hostinger.com',))
            args, kwargs = client.request.call_args
            self.assertEqual(args, ('GET', '/api/vps/v1/virtual-machines/1695814'))
            self.assertNotIn('body', kwargs)
            self.assertTrue(connection.call_args.kwargs['context'].check_hostname)
            self.assertEqual(kwargs['headers']['Authorization'], 'Bearer fixture-token')
            client.close.assert_called_once()

    def test_non_200_never_read_or_redirect(self):
        for status in (301, 302, 303, 307, 308, 401, 403, 404, 429, 500):
            with self.subTest(status=status), patch.object(preflight.http.client, 'HTTPSConnection') as conn:
                client = conn.return_value
                response = client.getresponse.return_value.__enter__.return_value
                response.status = status
                with self.assertRaises(ValueError):
                    preflight.get_json('fixture-token', preflight.VM)
                response.read.assert_not_called()
                client.request.assert_called_once()
                client.close.assert_called_once()

    def test_paths_outside_allowlist_never_connect(self):
        for path in ('https://other.invalid/', preflight.VM + '?q=test', preflight.CONTENTS + '/logs'):
            with patch.object(preflight.http.client, 'HTTPSConnection') as conn:
                with self.assertRaises(ValueError):
                    preflight.get_json('fixture-token', path)
                conn.assert_not_called()

    def test_bad_json_duplicate_keys_and_size_limit(self):
        for data in (b'not json', b'{"id":1,"id":2}', b'{"id":NaN}', b'z' * (preflight.MAX_BYTES + 1)):
            with patch.object(preflight.http.client, 'HTTPSConnection') as conn:
                response = conn.return_value.getresponse.return_value.__enter__.return_value
                response.status = 200
                response.read.return_value = data
                with self.assertRaises(ValueError):
                    preflight.get_json('fixture-token', preflight.VM)
                response.read.assert_called_once_with(preflight.MAX_BYTES + 1)


if __name__ == '__main__':
    unittest.main()
