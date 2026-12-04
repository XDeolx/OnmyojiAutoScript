import ast
from datetime import time as Time
from pathlib import Path
from types import SimpleNamespace
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'tasks/BondlingFairyland/script_task.py'

def load(name, extra=None):
    node = next(n for n in ast.walk(ast.parse(SOURCE.read_text(encoding='utf-8')))
                if isinstance(n, ast.FunctionDef) and n.name == name)
    env = dict(GamePageUnknownError=RuntimeError, GameStuckError=RuntimeError, ScriptError=RuntimeError,
               logger=SimpleNamespace(info=lambda *a: None, warning=lambda *a: None), time=Time)
    env.update(extra or {})
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), env)
    return env[name]

class Timer:
    def __init__(self, seconds): self.seconds, self.calls = seconds, 0
    def start(self): return self
    def reached(self):
        self.calls += 1
        return self.calls > 10

class StabilityTest(unittest.TestCase):
    def test_private_must_be_confirmed_before_create(self):
        fake = SimpleNamespace(ensure_private=lambda: False,
                               create_ensure=lambda **kw: self.fail('created public room'))
        with self.assertRaises(RuntimeError): load('_create_private_bond_team')(fake)

    def test_private_creation_uses_bondling_button(self):
        seen = []
        fake = SimpleNamespace(ensure_private=lambda: True, I_CREATE_TEAM='bondling_create',
                               create_ensure=lambda **kw: seen.append(kw) or True)
        self.assertTrue(load('_create_private_bond_team')(fake))
        self.assertEqual(seen, [{'ensure_rules': ['bondling_create']}])

    def test_settings_disable_marker_clears_before_return(self):
        state = {'disabled': True, 'clicks': 0}
        def click(*a, **kw): state.update(disabled=False, clicks=state['clicks']+1)
        fake = SimpleNamespace(screenshot=lambda: None, I_CAPTION_ENSURE='dialog',
            appear=lambda rule: rule == 'dialog' or state['disabled'], appear_then_click=click)
        load('_enable_capture_option', {'Timer': Timer})(fake, 'disabled')
        self.assertEqual(state['clicks'], 1)

    def test_settings_closed_is_not_success(self):
        fake = SimpleNamespace(screenshot=lambda: None, I_CAPTION_ENSURE='dialog', appear=lambda _: False)
        with self.assertRaises(RuntimeError):
            load('_enable_capture_option', {'Timer': Timer})(fake, 'disabled')

    def test_late_invitation_waits_instead_of_leaving(self):
        class Fake:
            cooperation_runtime = None
            def _cooperation_should_stop(self): return False
            def __getattr__(self, name): return name
            def screenshot(self): pass
            def appear(self, rule): return rule == 'I_CHECK_BONDLING_FAIRYLAND'
            def is_in_room(self, *a): return False
            def _cooperation_should_stop(self): return False
            def exit_room(self): raise AssertionError('must wait for next invite')
        fake = Fake()
        self.assertIsNone(load('wait_battle', {'Timer': Timer})(fake, Time(1, 2, 3)))
        self.assertEqual(fake.timer_wait.seconds, 3723)

    def test_abandon_skipped_on_success(self):
        fake = SimpleNamespace(I_CAP_SUCCESS='success', I_BATTLE_SUCCESS='win', appear=lambda _: True)
        self.assertFalse(load('_handle_battle_fail_abandon', {'Timer': Timer})(fake))

    def test_abandon_budget_survives_repeated_handler_calls(self):
        clock = [0.0]
        clicks = []
        fake = SimpleNamespace(I_CAP_SUCCESS='success', I_BATTLE_SUCCESS='win',
            I_BATTLE_FAIL_ABANDON='abandon', appear=lambda r: r == 'abandon',
            _recover_abandon_with_adb=lambda: None,
            appear_then_click=lambda *a, **k: clicks.append(1) or True,
            screenshot=lambda: None)
        fn = load('_handle_battle_fail_abandon', {'Timer': Timer, 'monotonic': lambda: clock[0]})
        for t in range(20):
            clock[0] = float(t)
            self.assertTrue(fn(fake))
        self.assertEqual(len(clicks), 3)
        clock[0] = 31.0
        with self.assertRaises(RuntimeError): fn(fake)

    def recovery_fake(self, visible):
        old_screen, adb_screen, old_click, adb_click = object(), object(), object(), object()
        device = SimpleNamespace(config=SimpleNamespace(script=SimpleNamespace(device=SimpleNamespace(
            screenshot_method='fast', control_method='touch'))),
            screenshot_methods={'fast': old_screen}, screenshot_adb=adb_screen,
            click_methods={'touch': old_click}, click_adb=adb_click)
        calls = []
        def screenshot():
            self.assertIs(device.screenshot_methods['fast'], adb_screen)
        def click(rule):
            self.assertIs(device.click_methods['touch'], adb_click)
            calls.append(rule)
        fake = SimpleNamespace(device=device, screenshot=screenshot, click=click,
                               appear=lambda _: visible, I_BATTLE_FAIL_ABANDON='abandon')
        fake._use_bondling_adb_screenshots = lambda: load('_use_bondling_adb_screenshots')(fake)
        return fake, calls, old_screen, old_click

    def test_fresh_adb_reward_frame_never_clicks_abandon(self):
        fake, calls, old_screen, old_click = self.recovery_fake(False)
        load('_recover_abandon_with_adb', {'RuleClick': lambda **kw: kw})(fake)
        self.assertFalse(calls)
        self.assertIsNone(fake._abandon_started)
        load('_restore_abandon_screenshot')(fake)
        self.assertIs(fake.device.screenshot_methods['fast'], old_screen)

    def test_visible_abandon_uses_one_adb_click_and_restores_control(self):
        fake, calls, old_screen, old_click = self.recovery_fake(True)
        load('_recover_abandon_with_adb', {'RuleClick': lambda **kw: kw})(fake)
        self.assertEqual(len(calls), 1)
        self.assertIs(fake.device.click_methods['touch'], old_click)
        load('_restore_abandon_screenshot')(fake)
        self.assertIs(fake.device.screenshot_methods['fast'], old_screen)

    def test_locked_room_does_not_click_prepare(self):
        fake = SimpleNamespace(_room_locked=True)
        fn = load('_prepare_click_ready', {'BattleContext': object, 'GeneralBattleConfig': object})
        self.assertFalse(fn(fake, object(), object()))

    def test_private_create_failure_does_not_silently_loop(self):
        fake = SimpleNamespace(ensure_private=lambda: True, I_CREATE_TEAM='create',
                               create_ensure=lambda **kw: False)
        with self.assertRaises(RuntimeError): load('_create_private_bond_team')(fake)

    def test_stale_capture_page_returns_to_search(self):
        state = {'capture': True, 'back': 0}
        def click(*a, **kw):
            state.update(capture=False, back=state['back']+1)
            return True
        fake = SimpleNamespace(goto_page=lambda _: None, screenshot=lambda: None,
            in_catch_ui=lambda: state['capture'], I_BALL_HELP='help', I_UI_BACK_YELLOW='back',
            I_BF_STORE='store', appear=lambda rule: rule == 'store' and not state['capture'],
            appear_then_click=click)
        load('goto_bondling_search', {'Timer': Timer, 'page_bondling_fairyland': 'bondling'})(fake)
        self.assertEqual(state['back'], 1)

    def test_transient_courtyard_does_not_end_wait(self):
        class Fake:
            cooperation_runtime = None
            def _cooperation_should_stop(self): return False
            frame = 0
            def __getattr__(self, name): return name
            def screenshot(self): self.frame += 1
            def appear(self, rule):
                return ((self.frame == 1 and rule == 'I_CHECK_MAIN')
                        or (self.frame >= 3 and rule == 'I_EXIT'))
            def is_in_room(self, *a): return False
            def exit_room(self): raise AssertionError('transient page must not destroy room')
        self.assertTrue(load('wait_battle', {'Timer': Timer})(Fake(), Time(0, 1)))

if __name__ == '__main__': unittest.main()
