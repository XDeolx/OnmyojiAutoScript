from types import SimpleNamespace as NS
import unittest
from test_bondling_stability import load
from test_invite_panel_retry import Timer

class RoomRecoveryTest(unittest.TestCase):
    def setUp(self): Timer.clock = 0
    def fake(self):
        calls = []
        device=NS(config=NS(script=NS(device=NS(control_method='touch'))),
                  click_methods={'touch':'normal'}, click_adb='adb')
        def shot(): Timer.clock += 1
        fake=NS(device=device,screenshot=shot,is_in_room=lambda *_:True,
                appear=lambda *a,**k: True, I_FIRE='fire', I_BACK_YELLOW='back', I_GI_SURE='sure', I_ROOM_EXIT_PROMPT='prompt',
                _cooperation_should_stop=lambda:False,
                _use_bondling_adb_screenshots=lambda:calls.append('fresh'),
                click=lambda rule:calls.append((rule,device.click_methods['touch'])))
        return fake,calls
    def test_fire_has_bounded_adb_retry(self):
        fake,calls=self.fake()
        fn=load('_bondling_room_action',{'Timer':Timer,'RuleClick':lambda **kw:kw})
        with self.assertRaises(RuntimeError): fn(fake,'fire')
        taps=[c for c in calls if isinstance(c,tuple)]
        self.assertEqual(len(taps),4)
        self.assertEqual(taps[-1][1],'adb')
        self.assertEqual(fake.device.click_methods['touch'],'normal')
        self.assertEqual(taps[0][0]['roi_front'],(1185,608,40,27))
    def test_exit_does_not_repeat_forever(self):
        fake,calls=self.fake();fake.appear=lambda rule,**k:rule=='back'
        with self.assertRaises(RuntimeError):
            load('_bondling_room_action',{'Timer':Timer,'RuleClick':lambda **kw:kw})(fake,'exit')
        self.assertEqual(len([c for c in calls if isinstance(c,tuple)]),4)
    def test_exit_prompt_after_adb_refresh(self):
        fake,calls=self.fake()
        fake.appear=lambda rule,**k: rule==('prompt' if calls and calls[-1]=='fresh' else 'back')
        fake.is_in_room=lambda *_:len(calls)<5
        self.assertTrue(load('_bondling_room_action',{'Timer':Timer,'RuleClick':lambda **kw:kw})(fake,'exit'))
        self.assertEqual(calls[-1][0]['name'],'bondling_exit_confirm')

    def test_room_disappearance_needs_two_frames(self):
        fake,calls=self.fake();fake.is_in_room=lambda *_:False
        self.assertTrue(load('_bondling_room_action',{'Timer':Timer,'RuleClick':lambda **kw:kw})(fake,'fire'))
        self.assertEqual(Timer.clock,2)
        self.assertFalse(calls)
    def test_spectating_waits_and_then_times_out(self):
        clock=[0];fake=NS(device=NS(image=None));context=object()
        fn=load('_wait_teammate_result',{'RuleOcr':lambda **kw:NS(detect_and_ocr=lambda _:[NS(ocr_text='观战队友挑战中')]),'monotonic':lambda:clock[0]})
        self.assertTrue(fn(fake,context))
        clock[0]=181
        with self.assertRaises(RuntimeError):fn(fake,context)
    def test_main_retry_once_with_new_frame(self):
        calls=[]; main=object()
        def goto(*args):
            calls.append(args)
            if len(calls)==1:raise RuntimeError('unknown')
            return True
        fake=NS(_use_bondling_adb_screenshots=lambda:None)
        fn=load('goto_page',{'super':lambda:NS(goto_page=goto),'page_main':main})
        self.assertTrue(fn(fake,main))
        self.assertEqual(len(calls),2)
        self.assertFalse(calls[-1][2])
