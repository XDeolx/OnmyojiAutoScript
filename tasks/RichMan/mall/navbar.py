# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey
import re
import time

from module.atom.click import RuleClick
from module.atom.image import RuleImage
from module.base.timer import Timer
from module.logger import logger
from module.exception import TaskEnd

from tasks.GameUi.page import page_main, page_guild, page_mall
from tasks.GameUi.game_ui import GameUi
from tasks.Component.Buy.buy import Buy
from tasks.RichMan.assets import RichManAssets



class MallNavbar(GameUi, RichManAssets):

    def _enter_consignment(self):
        """
        进入寄售屋
        :return:
        """
        self.ui_click(self.I_MALL_CONSIGNMENT, self.I_MALL_CONSIGNMENT_CHECK)

    def _enter_scales(self):
        """
        进入密卷屋 蛇皮
        :return:
        """
        self.ui_click(self.I_MALL_SCCALES, self.I_MALL_SCCALES_CHECK)

    def _enter_bondlings(self):
        """
        进入契灵
        :return:
        """
        self._enter_scales()
        self.ui_click(self.I_MALL_BONDLINGS_SURE, self.I_MALL_BONDLINGS_ON)

    def _enter_sundry(self):
        """
        进入杂货铺
        :return:
        """
        self.ui_click(self.I_MALL_SUNDRY, self.I_MALL_SUNDRY_CHECK)

    def _enter_special(self) -> bool:
        """
        进入特殊
        :return:
        """
        self._enter_sundry()
        return self.click_and_check('special', 'RM_NAVBAR_SPECIAL', self.I_SIDE_CHECK_SPECIAL)

    def _mall_tap(self, pos, name, adb=False):
        device = self.device
        if not adb:
            device.click(*pos, control_name=name)
            return
        key = device.config.script.device.control_method
        previous = device.click_methods[key]
        try:
            device.click_methods[key] = device.click_adb
            device.click(*pos, control_name=name)
        finally:
            device.click_methods[key] = previous

    def click_and_check(self, target, control_name, check_rule: RuleImage) -> bool:
        self.screenshot()
        if self.appear(check_rule):
            return True
        if not self.list_find(self.L_RM_NAVBAR, name=target, max_swipe=3):
            return False
        for attempt in range(3):
            # Tab positions shift as the previous section expands or collapses.
            if attempt == 2:
                self.device._retry_frame_count = 2
            self.screenshot()
            if self.appear(check_rule):
                return True
            pos = self.L_RM_NAVBAR.image_appear(
                self.device.image, name=target, frame_id=self.device.image_frame_id)
            if pos:
                if isinstance(target, str):
                    x, y, w, h = self.L_RM_NAVBAR._target.roi_front
                    area = (x + w // 4, y + h // 4, w // 2, h // 2)
                    pos = RuleClick(roi_front=area, roi_back=area, name=control_name).coord()
                self._mall_tap(pos, control_name, attempt == 2)
            time.sleep(1.3)
        self.screenshot()
        return self.appear(check_rule)

    def _enter_honor(self) -> bool:
        """
        进入荣誉 屋
        :return:
        """
        self._enter_sundry()
        img_names = ['honor', 'duel']
        return self.click_and_check(img_names, 'RM_NAVBAR_HONOR', self.I_SIDE_CHECK_HONOR)

    def _enter_friendship(self):
        """
        友情点
        :return:
        """
        self._enter_sundry()
        return self.click_and_check('friendship', 'RM_NAVBAR_FRIENDSHIP', self.I_SIDE_CHECK_FRIENDS)

    def _enter_medal(self):
        """
        勋章
        :return:
        """
        self._enter_sundry()
        return self.click_and_check('medal', 'RM_NAVBAR_MEDAL', self.I_SIDE_CHECK_MEDAL)

    def _enter_charisma(self):
        """
        魅力
        :return:
        """
        self._enter_sundry()
        return self.click_and_check('charm', 'RM_NAVBAR_CHARM', self.I_SIDE_CHECK_CHARISMA)

    def back_mall(self):
        """
        返回商城
        :return:
        """
        shop_pages = (
            self.I_MALL_SUNDRY_CHECK,
            self.I_MALL_CONSIGNMENT_CHECK,
            self.I_MALL_SCCALES_CHECK,
            self.I_MALL_BONDLINGS_CHECK,
        )
        for attempt in range(5):
            if attempt == 2:
                self.device._retry_frame_count = 3
            self.screenshot()
            if self.confirm_page(page_main):
                return
            if not any(self.appear(rule) for rule in shop_pages) and self.match_page_once(page_mall):
                return
            if attempt == 4:
                break
            if self.appear(self.I_UI_BACK_YELLOW):
                self._mall_tap(self.I_UI_BACK_YELLOW.coord(), self.I_UI_BACK_YELLOW.name,
                               attempt >= 2)
            time.sleep(1.5)
        logger.warning('Mall exit not confirmed, stop retrying and reschedule RichMan')
        self.set_next_run(task='RichMan', success=False, finish=True, server=False)
        raise TaskEnd('RichMan')

    def mall_resource(self, index: int) -> int:
        """
        获取商城资源，
        :param index: 从左开始数
        :return:
        """
        match = {
            1: self.O_MALL_RESOURCE_1,
            2: self.O_MALL_RESOURCE_2,
            3: self.O_MALL_RESOURCE_3,
            4: self.O_MALL_RESOURCE_4,
            5: self.O_MALL_RESOURCE_5,
            6: self.O_MALL_RESOURCE_6,
        }
        self.screenshot()
        result = match[index].ocr(self.device.image)
        # match = re.search(r'\d+', result)
        # result = int(match.group())
        if not isinstance(result, int):
            logger.warning(f'Get mall resource {index} error, result: {result}')
        if result == 0:
            logger.warning(f'Get mall resource {index} error, result: {result}')
        return result

    def mall_check_money(self, index: int, least: int) -> bool:
        return self.mall_resource(index) >= least

if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    c = Config('oas1')
    d = Device(c)
    t = MallNavbar(c, d)
