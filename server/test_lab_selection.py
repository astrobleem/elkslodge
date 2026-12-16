"""Offline exercises of the guest-facing HTTP/1.0 route; no sockets opened."""
import contextlib
import http.client
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import lab
from prepare import prepare
import server


class MemoryRequest:
    def __init__(self, data):
        self.input = io.BytesIO(data)
        self.output = io.BytesIO()

    def makefile(self, *args):
        return self.input

    def sendall(self, data):
        self.output.write(data)


def request(handler, path, method='GET'):
    req = MemoryRequest(f'{method} {path} HTTP/1.0\r\n\r\n'.encode('ascii'))
    with contextlib.redirect_stderr(io.StringIO()):
        handler(req, ('127.0.0.1', 3240), None)
    response = http.client.HTTPResponse(MemoryRequest(req.output.getvalue()), method=method)
    response.begin()
    return response


def invoke(main, *args):
    with patch.object(sys, 'argv', ['test', *(str(a) for a in args)]), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        main()
        return sys.stdout.getvalue()


class LabSelection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'shelf'
        self.root.mkdir()
        self.build = Path(temp.name) / 'build'
        self.build.write_bytes(b'\x01\x03\x00ELKS\x1a' + bytes(range(256)) * 261)
        invoke(lab.main, '--root', self.root, 'tnd1', self.build)
        self.options = ('--root', self.root, '--bind', '192.168.0.5', '--lan', '192.168.0.0/24')

    def test_no_package_prep_or_catalog_needed(self):
        with patch.object(server.ThreadingHTTPServer, '__init__', return_value=None) as init, \
                patch.object(server.ThreadingHTTPServer, 'serve_forever') as launch, \
                patch.object(server, 'load_catalog') as loader:
            invoke(server.main, *self.options, '--lab-only', 'tnd1')
            loader.assert_not_called()
            launch.assert_called_once()
            handler = init.call_args.args[1]
        data = self.build.read_bytes()
        for method in ('GET', 'HEAD'):
            res = request(handler, '/lab/tnd1', method)
            self.assertEqual(res.status, 200)
            self.assertEqual(int(res.getheader('Content-Length')), len(data))
            self.assertEqual(res.read(), data if method == 'GET' else b'')
        self.assertEqual([p.name for p in self.root.iterdir()], ['lab'])

    def test_selected_pair_without_legacy_routes(self):
        catalog_path = self.root.parent / 'catalog.json'
        catalog = prepare(self.root, catalog_path)
        before = catalog_path.read_bytes()
        second = self.root / 'neofetch-1.1'
        lab.stage(self.root, 'cp2', second)
        lab.stage(self.root, 'old3', self.build)
        selection = server.lab_selection(self.root, ['tnd1', 'cp2'])
        handler = server.make_handler(self.root, catalog, lab_only=selection)
        with patch.object(server, 'download') as fetch:
            for path in ('/', '/get', '/elkslodge', '/lab/old3', '/neofetch-1.1'):
                self.assertEqual(request(handler, path).status, 404)
            self.assertEqual(request(handler, '/lab/tnd1').read(), self.build.read_bytes())
            self.assertEqual(request(handler, '/lab/cp2').read(), second.read_bytes())
            fetch.assert_not_called()
        normal = server.make_handler(self.root, catalog)
        for path in ('get', 'elkslodge', 'neofetch-1.1', 'lab/old3'):
            self.assertEqual(request(normal, '/' + path).read(), (self.root / path).read_bytes())
        self.assertEqual(catalog_path.read_bytes(), before)

    def test_read_only_labcheck(self):
        # Check the exact guest command printed by the staging CLI on
        # both a real ELKS program and a payload above the 16-bit boundary.
        project = Path(__file__).resolve().parents[1]
        for name, source in [('neo', project / 'packages/neofetch/bin/neofetch'),
                             ('big', self.build)]:
            command = invoke(lab.main, '--root', self.root, name, source).splitlines()[1].split()
            self.assertEqual(command[:3], ['sh', 'labcheck', '/tmp/' + name])
            handler = server.make_handler(self.root, {},
                                          lab_only=server.lab_selection(self.root, [name]))
            response = request(handler, '/lab/' + name)
            self.assertEqual(response.status, 200)
            payload = response.read()
            self.assertEqual(payload, source.read_bytes())
            output = self.root.parent / name
            command[2] = str(output)
            for body, rc, line in [
                    (payload[:-1], 1, 'Wrong lab build length'),
                    (payload + b'x', 1, 'Wrong lab build length'),
                    (payload[:-1] + bytes([payload[-1] ^ 1]), 1, 'Lab build contents differ'),
                    (payload, 0, 'Lab transfer OK')]:
                output.write_bytes(body)
                output.chmod(0o600)
                run = subprocess.run(command, cwd=project / 'client',
                                     capture_output=True, text=True)
                self.assertEqual((run.returncode, run.stdout.strip()), (rc, line), run.stderr)
                self.assertEqual(output.read_bytes(), body)
                self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    def test_restage_keeps_selected_bytes(self):
        before = self.build.read_bytes()
        self.build.write_bytes(b'replacement')
        with self.assertRaises(FileExistsError):
            lab.stage(self.root, 'tnd1', self.build)
        self.assertEqual((self.root / 'lab' / 'tnd1').read_bytes(), before)
        self.assertEqual([p.name for p in (self.root / 'lab').iterdir()], ['tnd1'])

    def test_bad_selection_never_starts(self):
        with patch.object(server.ThreadingHTTPServer, '__init__', return_value=None) as init, \
                patch.object(server.ThreadingHTTPServer, 'serve_forever') as launch:
            for args in (('--lab-only', 'absent'), ('--lab-only', 'tnd1', '--lab-only', 'absent'),
                         ('--lab-only', 'tnd1', '--catalog', 'catalog.json')):
                with self.assertRaises(SystemExit) as exc:
                    invoke(server.main, *self.options, *args)
                self.assertEqual(exc.exception.code, 2)
            init.assert_not_called()
            launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
