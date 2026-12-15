from pathlib import Path
import tempfile
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from lab import stage
from prepare import prepare
from server import make_handler, ThreadingHTTPServer


class LabTest(unittest.TestCase):
    def test_preserve_package_catalog_and_prior_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            root, catalog_path = p / 'public', p / 'catalog.json'
            catalog = prepare(root, catalog_path)
            before = catalog_path.read_bytes()
            source = p / 'build'
            source.write_bytes(b'\x01\x03\x00Tandy test build')
            self.assertEqual(stage(root, 'tnd-fix1', source), source.stat().st_size)
            (p / 'build2').write_bytes(b'different file')
            with self.assertRaises(FileExistsError):
                stage(root, 'tnd-fix1', p / 'build2')
            self.assertEqual(before, catalog_path.read_bytes())
            self.assertEqual((root / 'lab' / 'tnd-fix1').read_bytes(), source.read_bytes())
            for name in ('../../escape', 'a/b', 'index.html', '.hidden', 'has space', 'a' * 15):
                with self.assertRaises(ValueError):
                    stage(root, name, source)
            (p / 'link').symlink_to(source)
            with self.assertRaises(ValueError):
                stage(root, 'linked', p / 'link')
            (root / 'lab' / '.hidden').write_text('not public')
            (root / 'lab' / 'private').symlink_to(source)
            with ThreadingHTTPServer(('127.0.0.1', 0), make_handler(root, catalog)) as server:
                worker = Thread(target=server.serve_forever, daemon=True)
                worker.start()
                origin = 'http://127.0.0.1:' + str(server.server_port)
                try:
                    with urlopen(origin + '/lab/tnd-fix1', timeout=3) as response:
                        self.assertEqual(response.read(), source.read_bytes())
                        self.assertEqual(int(response.headers['Content-Length']), source.stat().st_size)
                    for target in ('/lab/', '/lab/private', '/lab/.hidden', '/lab/a?url=http://example.test'):
                        with self.assertRaises(HTTPError):
                            urlopen(origin + target, timeout=3)
                    with urlopen(origin + '/neofetch-1.1', timeout=3) as response:
                        self.assertEqual(len(response.read()), catalog['neofetch-1.1']['size'])
                finally:
                    server.shutdown()
                    worker.join()


if __name__ == '__main__':
    unittest.main()
