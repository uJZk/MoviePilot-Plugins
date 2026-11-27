import importlib.util
import sys
import threading
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(version):
    logger = types.SimpleNamespace(warning=lambda *_: None, info=lambda *_: None)
    spec = importlib.util.spec_from_file_location('anticap_test_' + version, ROOT / ('plugins.' + version) / 'sehuatangsignin/anticap_helper.py')
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'app': types.ModuleType('app'), 'app.log': types.SimpleNamespace(logger=logger)}):
        spec.loader.exec_module(module)
    return module


class AntiCAPTests(unittest.TestCase):
    def test_three_types_and_angles(self):
        class Handler:
            def Slider_Match(self, **kw):
                assert kw['simple_target'] is True
                return {'target': [133, 12, 198, 77]}
            def Double_Rotate(self, **kw):
                return {'raw_angle': 61, 'inner_angle': 30.5}
            def ClickText_Order(self, **kw):
                return [[1, 2, 3, 4], [0, 0, 0, 0]]
        for version in ('v3',):
            module = load(version)
            module._handler = Handler()
            module._model = lambda name: name
            data = {'master_b64': 'm', 'thumb_b64': 't'}
            self.assertEqual(module._recognize({**data, 'type': 'slide'}), 133)
            self.assertEqual(module._recognize({**data, 'type': 'rotate'}), 299)
            boxes = module._recognize({**data, 'type': 'click'})
            self.assertEqual(boxes, [[1, 2, 3, 4], [0, 0, 0, 0]])
            with self.assertRaises(ValueError):
                module.answer_from_suggestion({'type': 'click', 'master_width': 300, 'master_height': 220}, {'state': 'ready', 'value': boxes})

    def test_stale_results_are_never_stored(self):
        for version in ('v3',):
            logger = types.SimpleNamespace(debug=lambda *_: None, info=lambda *_: None,
                                           warning=lambda *_: None, error=lambda *_: None)
            flask = types.SimpleNamespace(Flask=None, redirect=None, render_template_string=None, request=None)
            spec = importlib.util.spec_from_file_location('server_' + version, ROOT / ('plugins.' + version) / 'sehuatangsignin/captcha_server.py')
            server = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, {'app.log': types.SimpleNamespace(logger=logger), 'app.sdk.logging': types.SimpleNamespace(logger=logger),
                                         'requests': types.ModuleType('requests'), 'flask': flask}):
                spec.loader.exec_module(server)
            with tempfile.TemporaryDirectory() as directory:
                server._LEGACY_SESSION_STORE_PATH = ''
                server.set_session_store_path(directory + '/sessions.json')
                server.init_session('id', 'account')
                with server._sessions_lock, server._session_store_lock():
                    server._load_sessions_unlocked()
                    server._captcha_sessions['id'].update(anticap_token='new', site_expires_at=time.time() + 30)
                    server._save_sessions_unlocked()
                server._save_anticap_suggestion('id', 'old', {'state': 'ready', 'value': 10})
                with server._sessions_lock, server._session_store_lock():
                    session = server._load_sessions_unlocked()['id']
                    self.assertNotIn('anticap_suggestion', session)
                    session['site_expires_at'] = time.time() - 1
                    server._save_sessions_unlocked()
                server._save_anticap_suggestion('id', 'new', {'state': 'ready', 'value': 10})
                with server._sessions_lock, server._session_store_lock():
                    self.assertNotIn('anticap_suggestion', server._load_sessions_unlocked()['id'])

    def test_disable_and_reenable_discards_inflight_result(self):
        for version in ('v3',):
            module = load(version)
            module._enabled = True
            started, release, finished = threading.Event(), threading.Event(), threading.Event()
            def recognize(data):
                started.set()
                release.wait(2)
                return 1
            module._recognize = recognize
            results = []
            module.recognize_async({}, results.append)
            self.assertTrue(started.wait(1))
            module.configure(False, '/tmp/unused')
            # Simulate a later enable without starting a real prewarm thread.
            with patch.object(module.threading.Thread, 'start'):
                module.configure(True, '/tmp/unused')
            release.set()
            self.assertTrue(module._busy.acquire(timeout=2))
            module._busy.release()
            self.assertEqual(results, [])

    def test_async_fallback_and_bounded_concurrency(self):
        for version in ('v3',):
            module = load(version)
            module._enabled = True
            started, release, done = threading.Event(), threading.Event(), threading.Event()
            def recognize(data):
                started.set()
                release.wait(2)
                return 299
            module._recognize = recognize
            results = []
            module.recognize_async({}, lambda result: (results.append(result), done.set()))
            self.assertTrue(started.wait(1))
            rejected = []
            module.recognize_async({}, rejected.append)
            self.assertEqual(rejected, [{'state': 'unavailable'}])
            release.set()
            self.assertTrue(done.wait(1))
            self.assertEqual(results, [{'state': 'ready', 'value': 299}])


if __name__ == '__main__':
    unittest.main()
