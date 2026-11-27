"""Offline tests for automatic sign-in; all site interactions are mocked."""
import unittest
import sys
import types
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from test_sehuatang_anticap import load
from test_sehuatang_auto_reply import _load_plugin_module_with_stubs, _RecordingScheduler


class AutoAnswerTests(unittest.TestCase):
    def setUp(self):
        self.helper = load('v3')
        self.data = {'master_width': 300, 'master_height': 200, 'thumb_width': 50,
                     'thumb_height': 50, 'display_y': 25}

    def answer(self, kind, value, **data):
        return self.helper.answer_from_suggestion(
            {**self.data, 'type': kind, **data}, {'state': 'ready', 'value': value})

    def test_slide_and_rotate_use_site_format(self):
        self.assertEqual(self.answer('slide', 120), '120,25')
        self.assertEqual(self.answer('rotate', 299), '299')

    def test_click_centers_preserve_order(self):
        self.assertEqual(self.answer('click', [[10, 20, 30, 40], [50, 60, 70, 80]],
                                     expected_count=2), '20,30,60,70')

    def test_invalid_answers_are_not_accepted(self):
        cases = [('slide', -1, {}), ('slide', 251, {}), ('rotate', 360, {}),
                 ('click', [], {}), ('click', [[-1, 0, 10, 10]], {}),
                 ('click', [[0, 0, 10, 10], [0, 0, 10, 10]], {}),
                 ('click', [[0, 0, 10, 10]], {'expected_count': 2})]
        for kind, value, extra in cases:
            with self.subTest(kind=kind, value=value), self.assertRaises((ValueError, TypeError)):
                self.answer(kind, value, **extra)
        with self.assertRaises((ValueError, TypeError)):
            self.helper.answer_from_suggestion({**self.data, 'type': 'slide'}, {'state': 'unavailable'})


class AutoRetriesTests(unittest.TestCase):
    def setUp(self):
        self.module = _load_plugin_module_with_stubs()
        self.plugin = self.module.SehuatangSignin()
        self.plugin._max_retries = 2

    def test_retry_budget_is_per_account_and_stops_on_success(self):
        self.plugin._signin_single = Mock(side_effect=[
            {'success': False, 'retryable': True}, {'success': True},
            {'success': False, 'retryable': True}, {'success': False, 'retryable': True},
            {'success': False, 'retryable': True}])
        with patch.object(self.module.time, 'sleep'):
            results = self.plugin._do_signin_serial([(0, {}, 'a'), (1, {}, 'b')])
        self.assertEqual(self.plugin._signin_single.call_count, 5)
        self.assertTrue(results[0]['success'])
        self.assertFalse(results[1]['success'])

    def test_zero_retries_and_nonretryable_failure_stop(self):
        self.plugin._signin_single = Mock(return_value={'success': False, 'retryable': False})
        with patch.object(self.module.time, 'sleep') as sleep:
            self.plugin._do_signin_serial([(0, {}, 'a')])
        self.plugin._signin_single.assert_called_once()
        sleep.assert_not_called()
        self.plugin._max_retries = 0
        self.plugin._signin_single = Mock(return_value={'success': False, 'retryable': True})
        with patch.object(self.module.time, 'sleep') as sleep:
            self.plugin._do_signin_serial([(0, {}, 'a')])
        self.plugin._signin_single.assert_called_once()
        sleep.assert_not_called()


class AutoScheduleTests(unittest.TestCase):
    def setUp(self):
        self.module = _load_plugin_module_with_stubs()
        self.plugin = self.module.SehuatangSignin()
        self.plugin._enabled = self.plugin._auto_signin_enabled = True
        self.plugin._signin_window_start, self.plugin._signin_window_end = '09:00', '12:00'
        self.plugin._scheduler = _RecordingScheduler()
        self.now = datetime(2026, 8, 25, 8, tzinfo=timezone.utc)
        self.plugin._auto_reply_now = lambda: self.now

    def test_random_plan_in_window_is_reused_after_restart(self):
        with patch.object(self.module.random, 'uniform', return_value=3600) as draw:
            self.plugin._schedule_auto_signin()
            key = 'auto_signin_plan_2026-08-25'
            plan = self.plugin.data_store[key].copy()
            self.assertEqual(datetime.fromisoformat(plan['run_at']), self.now.replace(hour=10))
            self.plugin._scheduler = _RecordingScheduler()
            self.plugin._schedule_auto_signin()
            self.assertEqual(self.plugin.data_store[key], plan)
            self.assertEqual(draw.call_count, 1)
            self.assertEqual(len(self.plugin._scheduler.added), 1)

    def test_started_job_is_not_replayed(self):
        self.plugin.data_store['plan'] = {'status': 'scheduled'}
        self.plugin._do_signin = Mock(side_effect=lambda **kwargs: self.plugin._signin_lock.release())
        self.plugin._run_auto_signin('plan')
        self.plugin._run_auto_signin('plan')
        self.plugin._do_signin.assert_called_once()
        self.assertEqual(self.plugin.data_store['plan']['status'], 'finished')

    def test_missed_plan_is_not_executed_after_restart(self):
        self.plugin.data_store['auto_signin_plan_2026-08-25'] = {
            'status': 'scheduled', 'run_at': self.now.replace(hour=9).isoformat(),
            'start': '09:00', 'end': '12:00'}
        self.now = self.now.replace(hour=10)
        self.plugin._schedule_auto_signin()
        self.assertEqual(self.plugin.data_store['auto_signin_plan_2026-08-25']['status'], 'missed')
        self.assertFalse(self.plugin._scheduler.added)

    def test_cross_midnight_window(self):
        self.plugin._signin_window_start, self.plugin._signin_window_end = '23:00', '02:00'
        self.now = self.now.replace(hour=23, minute=30)
        with patch.object(self.module.random, 'uniform', return_value=3600):
            self.plugin._schedule_auto_signin()
        run_at = datetime.fromisoformat(self.plugin.data_store['auto_signin_plan_2026-08-25']['run_at'])
        self.assertEqual(run_at, datetime(2026, 8, 26, 0, 30, tzinfo=timezone.utc))

    def test_changed_window_reschedules_within_new_bounds(self):
        with patch.object(self.module.random, 'uniform', return_value=3600):
            self.plugin._schedule_auto_signin()
        self.plugin._signin_window_start, self.plugin._signin_window_end = '14:00', '16:00'
        with patch.object(self.module.random, 'uniform', return_value=1800):
            self.plugin._schedule_auto_signin()
        plan = self.plugin.data_store['auto_signin_plan_2026-08-25']
        self.assertEqual(datetime.fromisoformat(plan['run_at']).hour, 14)
        self.assertEqual(plan['start'], '14:00')

    def test_local_timezone_is_preserved(self):
        self.now = datetime(2026, 8, 25, 8, tzinfo=timezone(timedelta(hours=8)))
        with patch.object(self.module.random, 'uniform', return_value=3600):
            self.plugin._schedule_auto_signin()
        run_at = datetime.fromisoformat(self.plugin.data_store['auto_signin_plan_2026-08-25']['run_at'])
        self.assertEqual(run_at.hour, 10)
        self.assertEqual(run_at.utcoffset(), timedelta(hours=8))

    def test_locked_run_retries_later_without_marking_started(self):
        self.plugin.data_store['plan'] = {'status': 'scheduled', 'start': '09:00', 'end': '12:00',
                                         'run_at': self.now.replace(hour=9).isoformat()}
        self.plugin._signin_lock.acquire()
        try:
            self.plugin._run_auto_signin('plan')
        finally:
            self.plugin._signin_lock.release()
        self.assertEqual(self.plugin.data_store['plan']['status'], 'scheduled')
        self.assertEqual(len(self.plugin._scheduler.added), 1)

    def test_cross_midnight_lock_contention_stays_inside_window(self):
        self.now = self.now.replace(hour=23, minute=30)
        self.plugin.data_store['plan'] = {'status': 'scheduled', 'start': '22:00', 'end': '02:00',
                                         'run_at': self.now.isoformat()}
        self.plugin._signin_lock.acquire()
        try:
            self.plugin._run_auto_signin('plan')
        finally:
            self.plugin._signin_lock.release()
        self.assertEqual(self.plugin.data_store['plan']['status'], 'scheduled')
        self.assertEqual(datetime.fromisoformat(self.plugin.data_store['plan']['run_at']),
                         self.now + timedelta(minutes=1))


class AutoTimeoutTests(unittest.TestCase):
    def test_timeout_never_submits(self):
        module = _load_plugin_module_with_stubs()
        plugin = module.SehuatangSignin()
        plugin._build_cookies = Mock(return_value=[])
        helper = types.ModuleType(module.__name__ + '.anticap_helper')
        helper.enabled = lambda: True
        helper.recognize_async = Mock()  # Simulate an inference which never completes.
        submit = Mock()
        event = Mock()
        event.wait.return_value = False
        patches = {
            'fs_create_session': Mock(return_value='fake'),
            'check_sign_status': Mock(return_value=(False, '今日未签到')),
            'fetch_captcha_for_account': Mock(return_value={'type': 'slide'}),
            'submit_check': submit,
            'site_captcha_lock': lambda: nullcontext(),
        }
        with patch.dict(sys.modules, {module.__name__: module, helper.__name__: helper}), patch.multiple(module, **patches), \
                patch.object(module.threading, 'Event', return_value=event):
            result = plugin._signin_single({}, 'a')
        self.assertFalse(result['success'])
        self.assertIn('超时', result['message'])
        submit.assert_not_called()

    def test_captcha_expired_while_waiting_for_lock_is_not_submitted(self):
        module = _load_plugin_module_with_stubs()
        plugin = module.SehuatangSignin()
        plugin._build_cookies = Mock(return_value=[])
        clock = [100.0]
        class FetchLock:
            count = 0
            def __enter__(self):
                self.count += 1
                if self.count == 3:
                    clock[0] += 100
            def __exit__(self, *args):
                return False
        plugin._captcha_fetch_lock = FetchLock()
        helper = types.ModuleType(module.__name__ + '.anticap_helper')
        helper.enabled = lambda: True
        helper.recognize_async = lambda data, callback: callback({'state': 'ready', 'value': 10})
        helper.answer_from_suggestion = lambda data, suggestion: '10,20'
        submit = Mock()
        patches = {'fs_create_session': Mock(return_value='fake'),
                   'check_sign_status': Mock(return_value=(False, '今日未签到')),
                   'fetch_captcha_for_account': Mock(return_value={'type': 'slide', 'fetched_at': 100.0}),
                   'submit_check': submit, 'site_captcha_lock': lambda: nullcontext()}
        with patch.dict(sys.modules, {module.__name__: module, helper.__name__: helper}), \
                patch.multiple(module, **patches), patch.object(module.time, 'time', side_effect=lambda: clock[0]):
            result = plugin._signin_single({}, 'a')
        self.assertFalse(result['success'])
        self.assertIn('过期', result['message'])
        submit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
