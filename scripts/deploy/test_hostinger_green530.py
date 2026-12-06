"""Daemon-free tests; never use the real Docker socket."""
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    'green', Path(__file__).with_name('hostinger-green530.py')
)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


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
