import ast
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'tasks/BondlingFairyland/script_task.py'
class End(Exception): pass

def load(name, **extra):
    node = next(n for n in ast.walk(ast.parse(SOURCE.read_text(encoding='utf-8')))
                if isinstance(n, ast.FunctionDef) and n.name == name)
    env = dict(logger=NS(info=lambda *a: None, hr=lambda *a: None, warning=lambda *a: None),
               datetime=datetime, TaskEnd=End, page_main='main',
               UserStatus=NS(handoff1='h1', handoff2='h2', ALONE='alone'),
               BondlingClass=NS(get_index=lambda _: 1), BondlingMode=NS(MODE1='search'))
    env.update(extra)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'), env)
    return env[name]

class CaptureContinueTest(unittest.TestCase):
    def test_search_return_keeps_role_and_count(self):
        class Fake:
            current_count = 15
            def __getattr__(self, key):
                if key.startswith('I_'): return key
                raise AttributeError(key)
            def screenshot(self): pass
            def _handle_low_plate_warning(self): return False
            def _cooperation_should_stop(self): return False
            def appear(self, rule, **kw): return rule == 'I_BALL_AREA'
            def appear_then_click(self, *a, **kw): return False
            def check_and_invite(self, *a): return False
            def exit_room(self): raise AssertionError('must not finish phase')
        fake = Fake()
        with patch('tasks.BondlingFairyland.cooperation.publish_phase') as publish:
            self.assertTrue(load('run_leader')(fake))
            self.assertEqual(fake.current_count, 15)
            self.assertEqual([c.args[1] for c in publish.call_args_list], ['leader'])

    def test_limits_checked_before_selecting_or_summoning(self):
        for count, elapsed in ((50, 0), (1, 100)):
            fake = NS(config=NS(bondling_fairyland=NS(
                bondling_config=NS(bondling_stone_class='test', user_status='leader'), battle_config=NS())),
                current_count=count, limit_count=50, limit_time=timedelta(seconds=60),
                start_time=datetime.now()-timedelta(seconds=elapsed),
                _cooperation_should_stop=lambda: False,
                in_search_ui=lambda **kw: self.fail('selected after limit'),
                goto_page=lambda *a: None, set_next_run=lambda **kw: None)
            with self.assertRaises(End): load('switch_ball')(fake)

if __name__ == '__main__': unittest.main()
