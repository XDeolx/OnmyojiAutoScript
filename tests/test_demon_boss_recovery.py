from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from tasks.DemonEncounter import script_task as dm


class BossRecoveryTest(TestCase):
    def setUp(self):
        self.clock = 0
        self.actions = []
        self.ready = None
        self.task = SimpleNamespace(
            best_demon_enable=True, I_DE_BOSS_BEST='extreme', I_DE_BOSS='normal',
            I_BOSS_FIRE='fire', I_BEST_BOSS_FIRE='best_fire', I_JADE_50='purchase',
            I_DE_LOCATION='map', C_DM_BOSS_CLICK='center', screenshot=self.shot,
            appear=self.appear, click=self.actions.append,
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
        self.assertEqual(self.actions, batch * 2 + [dm.page_demon_encounter, dm.page_rwt] + batch + [False])

    def test_delayed_dialog_after_third_tap(self):
        self.task.best_demon_enable = False
        self.ready = 16
        dm.ScriptTask._find_boss(self.task)
        self.assertEqual(self.actions, ['normal'] + ['center'] * 3)

    def test_already_open(self):
        self.ready = 0
        dm.ScriptTask._find_boss(self.task)
        self.assertEqual(self.actions, [])
