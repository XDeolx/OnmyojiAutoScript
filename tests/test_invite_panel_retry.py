import ast
import numpy as np
from pathlib import Path
from types import SimpleNamespace as NS
import unittest

SOURCE = Path(__file__).resolve().parents[1] / 'tasks/Component/GeneralInvite/general_invite.py'
class Timer:
    clock = 0
    def __init__(self, duration): self.duration, self.since = duration, None
    def start(self): self.since = self.clock; return self
    def reset(self): self.start()
    def started(self): return self.since is not None
    def reached(self): return self.clock - self.since >= self.duration

class InvitePanelTest(unittest.TestCase):
    def setUp(self):
        Timer.clock = 0
        node = next(n for n in ast.walk(ast.parse(SOURCE.read_text(encoding='utf-8')))
                    if isinstance(n, ast.FunctionDef) and n.name == '_open_invite_panel_if_needed')
        env = {'np': np, 'Timer': Timer, 'RoomType': NS(BONDLING_FAIRYLAND='bondling'),
               'logger': NS(info=lambda *a: None, warning=lambda *a: None)}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(SOURCE), 'exec'),env)
        self.fn = env[node.name]
        self.clicks = []
        def screenshot(): Timer.clock += 1
        self.fake = NS(_random_point_in_area=lambda area: (area[0], area[1]), screenshot=screenshot, I_LOAD_FRIEND='loading', I_INVITE_ENSURE='panel',
            I_ADD_1='plus', room_type='bondling', appear=lambda r: r == 'plus',
            device=NS(click=lambda **kw: self.clicks.append(kw)))
    def test_clicks_actual_plus_and_confirms_panel(self):
        self.fake.appear = lambda r: r == 'plus' or (r == 'panel' and bool(self.clicks))
        self.assertTrue(self.fn(self.fake, True))
        self.assertEqual(len(self.clicks), 1)
        point = self.clicks[0]
        self.assertLessEqual((point['x']-645)**2 + (point['y']-255)**2, 40**2)
    def test_unresponsive_panel_has_three_attempts(self):
        self.assertFalse(self.fn(self.fake, True))
        self.assertEqual(len(self.clicks),3)
        self.assertLessEqual(Timer.clock,12)
    def test_missing_button_has_total_timeout(self):
        self.fake.appear = lambda r: False
        self.assertFalse(self.fn(self.fake, True))
        self.assertEqual(Timer.clock,12)
        self.assertFalse(self.clicks)
    def test_already_open_does_not_click(self):
        self.fake.appear = lambda r: r == 'panel'
        self.assertTrue(self.fn(self.fake, True))
        self.assertFalse(self.clicks)
    def test_peer_stop_prevents_click(self):
        self.fake._cooperation_should_stop = lambda: True
        self.assertFalse(self.fn(self.fake, True))
        self.assertFalse(self.clicks)
    def test_other_rooms_keep_template_click(self):
        self.fake.room_type = 'normal'
        self.fake.appear_then_click = lambda r: self.clicks.append(r) or True
        self.fake.appear = lambda r: r == 'panel' and bool(self.clicks)
        self.assertTrue(self.fn(self.fake, True))
        self.assertEqual(self.clicks,['plus'])
