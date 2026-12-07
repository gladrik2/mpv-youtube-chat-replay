# SPDX-License-Identifier: AGPL-3.0-only
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from chat_replay import Replay
from chat_worker import execute, serve, atomic_json
from test_chat_replay import FakeExtractor

class WorkerTests(unittest.TestCase):
    def test_reuse_and_pagination(self):
        client = Replay(FakeExtractor(), 'abcdefghijk')
        client.open()
        page = execute(client, {'id': 1, 'mode': 'seek', 'at_ms': 3600000})
        self.assertEqual(page['requests'], 1)
        self.assertNotIn('tokens', page)
        page = execute(client, {'id': 2, 'mode': 'next', 'at_ms': 3600000})
        self.assertEqual(page['requests'], 1)
        self.assertEqual(page['end_ms'], 3615000)
        page = execute(client, {'id': 3, 'mode': 'seek', 'at_ms': 600000})
        self.assertEqual(page['end_ms'], 610000)
        self.assertEqual(client.requests, 5)

    def test_file_ipc(self):
        clients = []
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / 'session'
            directory.mkdir()
            gate = directory / 'enabled'
            def make():
                client = Replay(FakeExtractor(), 'abcdefghijk')
                clients.append(client)
                return client
            worker = threading.Thread(target=serve, args=(directory, make, .005), daemon=True)
            worker.start()
            try:
                for i, at in enumerate((3600000, 600000, 7200000), 1):
                    atomic_json(directory / 'request.json', {'id': i, 'mode': 'seek', 'at_ms': at})
                    if i == 1:
                        time.sleep(.04)
                        self.assertEqual(clients, [])
                        self.assertFalse((directory / 'response.json').exists())
                    else:
                        time.sleep(.04)
                        self.assertEqual(clients[0].requests, requests_before)
                    gate.touch()
                    deadline = time.monotonic() + 2
                    result = None
                    while time.monotonic() < deadline:
                        try:
                            result = json.loads((directory / 'response.json').read_text())
                            if result['id'] == i:
                                break
                        except FileNotFoundError:
                            pass
                        time.sleep(.005)
                    self.assertIsNotNone(result)
                    self.assertEqual(result['id'], i)
                    self.assertEqual(result['end_ms'], at + 10000)
                    gate.unlink()
                    requests_before = clients[0].requests
                self.assertEqual(len(clients), 1)
            finally:
                for f in directory.iterdir():
                    f.unlink()
                directory.rmdir()
                worker.join(2)
            self.assertFalse(worker.is_alive())

    def test_hide_between_http_calls(self):
        with tempfile.TemporaryDirectory() as parent:
            directory = Path(parent) / 'session'
            directory.mkdir()
            gate = directory / 'enabled'
            gate.touch()
            first_finished = threading.Event()
            proceed = threading.Event()
            calls = []
            class PausingExtractor(FakeExtractor):
                def _download_webpage(self, url, *args, **kwargs):
                    calls.append(url)
                    if len(calls) == 1:
                        first_finished.set()
                        if not proceed.wait(2):
                            raise RuntimeError('Test timed out')
                    return super()._download_webpage(url, *args, **kwargs)
                def _download_json(self, *args, **kwargs):
                    calls.append('json')
                    return super()._download_json(*args, **kwargs)
            atomic_json(directory / 'request.json', {'id': 1, 'mode': 'seek', 'at_ms': 3600000})
            thread = threading.Thread(target=serve, args=(directory, lambda: Replay(PausingExtractor(), 'abcdefghijk'), .005), daemon=True)
            thread.start()
            try:
                self.assertTrue(first_finished.wait(2))
                gate.unlink()
                proceed.set()
                time.sleep(.06)
                self.assertEqual(len(calls), 1)
                self.assertFalse((directory / 'response.json').exists())
                gate.touch()
                deadline = time.monotonic() + 2
                while not (directory / 'response.json').exists() and time.monotonic() < deadline:
                    time.sleep(.005)
                result = json.loads((directory / 'response.json').read_text())
                self.assertEqual(result['end_ms'], 3610000)
                self.assertEqual(len(calls), 3)
            finally:
                proceed.set()
                for f in directory.iterdir():
                    f.unlink()
                directory.rmdir()
                thread.join(2)
            self.assertFalse(thread.is_alive())

if __name__ == '__main__':
    unittest.main()
