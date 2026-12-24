from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from tasks.DemonEncounter import script_task as dm


class BossRecoveryTest(TestCase):
    def setUp(self):
        self.clock = 0
        self.actions = []
        self.ready = None
        self.extreme = SimpleNamespace(roi_back=(900,644,45,50))
        self.normal = SimpleNamespace(roi_back=(1001,645,45,45))
        self.task = SimpleNamespace(
            best_demon_enable=True, I_DE_BOSS_BEST=self.extreme, I_DE_BOSS=self.normal,
            I_BOSS_FIRE='fire', I_BEST_BOSS_FIRE='best_fire', I_JADE_50='purchase',
            I_DE_LOCATION='map', C_DM_BOSS_CLICK='center', screenshot=self.shot,
            appear=self.appear, click=lambda rule: self.actions.append(
                'center' if rule == 'center' else ('normal' if rule.roi_back[0] == 996 else 'extreme')),
            _reopen_encounter_map=lambda: self.actions.append('reopen') or True,
            goto_page=lambda page, **kw: self.actions.append(page),
            set_next_run=lambda **kw: self.actions.append(kw['success']))
        clock = patch.object(dm, 'time', SimpleNamespace(monotonic=lambda: self.clock))
        clock.start()
        self.addCleanup(clock.stop)

    def shot(self):
        self.clock += 1

    def appear(self, rule):
        if rule in ('fire', 'best_fire'):
            return self.ready is not None and self.clock >= self.ready
        return rule != 'purchase'

    def test_unresponsive_map_reschedules(self):
        with self.assertRaises(dm.TaskEnd):
            dm.ScriptTask._find_boss(self.task)
        batch = ['extreme'] + ['center'] * 3
        self.assertEqual(self.actions, batch * 2 + ['reopen'] + batch + [False])

    def test_delayed_dialog_after_third_tap(self):
        self.task.best_demon_enable = False
        self.ready = 16
        dm.ScriptTask._find_boss(self.task)
        self.assertEqual(self.actions, ['normal'] + ['center'] * 3)

    def test_already_open(self):
        self.ready = 0
        dm.ScriptTask._find_boss(self.task)
        self.assertEqual(self.actions, [])

    def test_direct_town_return(self):
        self.task.I_CHECK_DEMON_ENCOUNTER = 'map'
        self.task.I_UI_BACK_YELLOW = 'back'
        self.task.I_CHECK_TOWN = 'town'
        self.task.I_CHECK_DEMON_ENCOUNTER_2 = 'lobby'
        self.task.click = self.actions.append
        self.task.appear = lambda rule: rule in (('map', 'back') if not self.actions else ('town',))
        self.assertTrue(dm.ScriptTask._reopen_encounter_map(self.task))
        self.assertEqual(self.actions, ['back', dm.page_rwt])
