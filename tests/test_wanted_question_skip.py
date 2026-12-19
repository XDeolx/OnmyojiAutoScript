import ast
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
import numpy as np
SOURCE=Path(__file__).resolve().parents[1]/'tasks/WantedQuests/script_task.py'
class QuestionSkipTest(unittest.TestCase):
    def setUp(self):
        names={'_progress_has_question_icon','find_wq'}
        nodes=[n for n in ast.walk(ast.parse(SOURCE.read_text(encoding='utf-8'))) if isinstance(n,ast.FunctionDef) and n.name in names]
        cls=ast.ClassDef(name='Task',bases=[],keywords=[],body=nodes,decorator_list=[])
        env={'List':list,'logger':NS(info=lambda *a:None,warning=lambda *a:None)}
        exec(compile(ast.fix_missing_locations(ast.Module(body=[cls],type_ignores=[])),str(SOURCE),'exec'),env)
        self.task=env['Task']()
    def row(self,text,y,h=20):
        return NS(ocr_text=text,box=np.array([[30,y],[65,y],[65,y+h],[30,y+h]]))
    def find(self,rows):
        self.task.O_WQ_TEXT_ALL=NS(roi=(9,113,97,404),detect_and_ocr=lambda _:rows)
        return self.task.find_wq(None)
    def test_skips_question_but_selects_other_bounty(self):
        self.assertEqual(self.find([self.row('？',144,47),self.row('0/6',194),self.row('0/10',322)])[2],10)
    def test_question_does_not_hide_distant_progress(self):
        self.assertEqual(self.find([self.row('?',144,47),self.row('0/10',322)])[2],10)
    def test_only_mystery_has_no_eligible_target(self):
        self.assertEqual(self.find([self.row('?',144,47),self.row('0/6',194)])[1],-1)

    def test_invalid_cooperation_progress_does_not_hide_next_target(self):
        self.assertEqual(self.find([self.row('127121',194),self.row('0/10',322)])[:3],(0,1,10))
    def test_slash_misread_still_allows_valid_progress(self):
        self.assertEqual(self.find([self.row('2712',194)])[:3],(2,1,12))
