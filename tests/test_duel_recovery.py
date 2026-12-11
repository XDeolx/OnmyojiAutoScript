import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'tasks/Duel/script_task.py'
def load(name):
    node=next(n for n in ast.walk(ast.parse(SOURCE.read_text(encoding='utf-8'))) if isinstance(n,ast.FunctionDef) and n.name==name)
    env={'GameStuckError':RuntimeError,'sleep':lambda _:None,'logger':NS(info=lambda *_:None)}
    exec(compile(ast.Module(body=[node],type_ignores=[]),str(SOURCE),'exec'),env)
    return env[name]

class DuelRecoveryTest(unittest.TestCase):
    def test_reminder_confirms_disappearance(self):
        clicks=[]
        fake=NS(I_PASSIVE_WARNING='warning',C_PASSIVE_IGNORE='ignore',appear=lambda _:not clicks,click=clicks.append,screenshot=lambda:None)
        load('dismiss_passive_warning')(fake)
        self.assertEqual(clicks,['ignore'])
    def test_reminder_retry_is_bounded(self):
        clicks=[]
        fake=NS(I_PASSIVE_WARNING='warning',C_PASSIVE_IGNORE='ignore',appear=lambda _:True,click=clicks.append,screenshot=lambda:None)
        with self.assertRaises(RuntimeError):load('dismiss_passive_warning')(fake)
        self.assertEqual(clicks,['ignore']*3)
    def test_no_reminder_no_click(self):
        fake=NS(I_PASSIVE_WARNING='warning',appear=lambda _:False)
        load('dismiss_passive_warning')(fake)
    def test_recovery_waits_for_match_before_navigation(self):
        calls=[]
        fake=NS(screenshot=lambda:None,is_in_battle_prepare=lambda:True,battle_prepare=lambda:calls.append('prepare'),wait_battle=lambda:calls.append('finish'))
        self.assertTrue(load('recover_active_duel')(fake))
        self.assertEqual(calls,['prepare','finish'])
    def test_idle_screen_not_recovered(self):
        fake=NS(screenshot=lambda:None,is_in_battle_prepare=lambda:False,is_in_real_battle=lambda:False,is_battle_end=lambda:False)
        self.assertFalse(load('recover_active_duel')(fake))

if __name__=='__main__':unittest.main()
