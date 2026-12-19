# This Python file uses the following encoding: utf-8
# @author runhey
# github https://github.com/runhey

from time import sleep, monotonic

import random
import copy
import cv2
from cached_property import cached_property
from datetime import datetime
from datetime import timedelta, time
from module.atom.ocr import RuleOcr
from module.atom.click import RuleClick
from module.atom.image import RuleImage
from module.base.timer import Timer
from module.exception import TaskEnd, GameStuckError, GamePageUnknownError, ScriptError
from module.logger import logger
from tasks.BondlingFairyland.assets import BondlingFairylandAssets
from tasks.BondlingFairyland.config import BondlingMode, BondlingClass, BondlingSwitchSoul, BondlingConfig, UserStatus
from tasks.Component.GeneralBattle.config_general_battle import GeneralBattleConfig
from tasks.Component.GeneralBattle.general_battle import BattleAction, BattleContext, ExitMatcher, GeneralBattle
from tasks.Component.GeneralInvite.general_invite import GeneralInvite
from tasks.Component.GeneralRoom.general_room import GeneralRoom
from tasks.Component.SwitchSoul.switch_soul import SwitchSoul, switch_parser
from tasks.GameUi.default_pages import page_battle_result, random_click
from tasks.GameUi.game_ui import GameUi
from tasks.GameUi.matcher import any_of
from tasks.GameUi.page import page_main, page_bondling_fairyland, page_shikigami_records, page_mall
from tasks.RichMan.assets import RichManAssets


class BondlingNumberMax(Exception):
    pass


class ScriptTask(GameUi, GeneralInvite, GeneralRoom, GeneralBattle, SwitchSoul, BondlingFairylandAssets, RichManAssets):
    """ 契灵 """

    last_plate_count: int = None  # 上一次识别到的契灵盘子数量
    plate_interval: int = None  # 契灵盘子数量间隔(一般为1)

    def _exit_matcher(self) -> ExitMatcher | None:
        return any_of(self.I_BALL_FIRE, self.I_CHECK_BONDLING_FAIRYLAND, self.I_GI_EMOJI_1, self.I_GI_EMOJI_2, self.I_GI_SURE)

    def check_and_invite(self, default_invite: bool = True) -> bool:
        """Finish the leader's repeat-invite dialog without waiting forever on its checkbox."""
        if not self.appear(self.I_GI_SURE):
            return False
        timeout = Timer(15).start()
        checkbox_wait = Timer(3).start()
        checkbox_clicks = 0
        confirm_clicks = 0
        absent_frames = 0
        while not timeout.reached():
            self.screenshot()
            if not self.appear(self.I_GI_SURE):
                absent_frames += 1
                if absent_frames >= 2:
                    return True
                continue
            absent_frames = 0
            if (default_invite and not self.appear(self.I_I_DEFAULT)
                    and checkbox_clicks < 3 and not checkbox_wait.reached()):
                if self.appear_then_click(self.I_I_NO_DEFAULT, interval=1):
                    checkbox_clicks += 1
                continue
            if confirm_clicks >= 3:
                continue
            if self.appear_then_click(self.I_GI_SURE, interval=1):
                if default_invite and not self.appear(self.I_I_DEFAULT):
                    logger.warning('Default invite checkbox unconfirmed; confirm this invitation only')
                confirm_clicks += 1
        raise GameStuckError('Bondling repeat-invite dialog did not close after bounded confirmation')

    def _register_custom_pages(self) -> None:
        page_result = self.navigator.resolve_page(page_battle_result)
        if page_result is None:
            return
        logger.info('Update page_battle_result')
        page_result.recognizer = any_of(self.I_BATTLE_FAIL_ABANDON, self.I_CAP_AGAIN, self.I_CAP_SUCCESS,
                                        self.I_CAP_FAILURE, self.I_BATTLE_FAIL, self.I_BATTLE_SUCCESS,
                                        page_result.recognizer)
        # 契灵结算弹窗会叠在战斗页面上，需要更高优先级避免被底层战斗页抢先识别。
        page_result.priority = 50

    def _handle_result(self, context: BattleContext, cfg: GeneralBattleConfig) -> BattleAction:
        if getattr(self, "_abandon_context", None) is not context:
            self._abandon_context = context
            self._abandon_started = None
        if self._wait_teammate_result(context):
            return BattleAction.CONTINUE
        context.reward_no_battle_ts = None
        context.outcome_ready = True
        bondling_mode = self.config.bondling_fairyland.bondling_config.bondling_mode
        cap_again = bondling_mode in [BondlingMode.MODE3, BondlingMode.MODE4]
        clicked = False
        if cap_again:
            # 开启连续结契需要重置点击记录(连点10次)
            if self.appear_then_click(self.I_CAP_AGAIN, interval=1):
                clicked = True
            self.device.click_record_clear()
        else:
            clicked = self._handle_battle_fail_abandon()
        context.is_win = self.appear(self.I_CAP_SUCCESS) or self.appear(self.I_BATTLE_SUCCESS)
        if not clicked:
            self.click(random_click(), interval=1.2)
        return BattleAction.CONTINUE

    def _wait_teammate_result(self, context):
        # Expected defeat can leave a member spectating the teammate, not ready to exit.
        rule = RuleOcr(roi=(980, 650, 300, 70), area=(980, 650, 300, 70),
                       mode='Full', method='Default', keyword='', name='bondling_spectating')
        text = ''.join(item.ocr_text for item in (rule.detect_and_ocr(self.device.image) or []))
        if '观战' not in text or '队友' not in text:
            self._spectating_since = None
            return False
        if getattr(self, '_spectating_context', None) is not context:
            self._spectating_context = context
            self._spectating_since = None
        if getattr(self, '_spectating_since', None) is None:
            self._spectating_since = monotonic()
            logger.info('契灵正在观战队友，等待队友结算，不点击安全区')
        elif monotonic() - self._spectating_since > 180:
            raise GameStuckError('契灵等待队友结算超过180秒')
        return True

    def _handle_reward(self, context: BattleContext, config: GeneralBattleConfig) -> BattleAction:
        if self._wait_teammate_result(context):
            self.device.stuck_record_add('BATTLE_STATUS_S')
            return BattleAction.CONTINUE
        is_win = context.is_win
        # 抓捕成功才算成功, 奖励不算成功
        ret = super()._handle_reward(context, config)
        context.is_win = is_win
        return ret

    def click_fire(self):
        # 队友进房后、点开始挑战前, 采样房间锁定状态(契灵锁定后系统会自动开战)
        self.screenshot()
        self._room_locked = self.is_in_room(False) and bool(self.appear(self.I_LOCK))
        logger.info(f'Bondling room locked: {self._room_locked}')
        return self._bondling_room_action('fire')


    def goto_page(self, destination, confirm_wait=0, skip_first_screenshot=True, timeout=30):
        try:
            return super().goto_page(destination, confirm_wait, skip_first_screenshot, timeout)
        except GamePageUnknownError:
            if destination is not page_main:
                raise
            logger.warning('契灵返回庭院识别失败，使用ADB新截图重试一次')
            self._use_bondling_adb_screenshots()
            return super().goto_page(destination, confirm_wait, False, timeout)

    def exit_room(self):
        return self._bondling_room_action('exit')

    I_ROOM_EXIT_PROMPT = RuleImage((510, 296, 260, 39), (498, 284, 284, 63),
                                   "Template matching", 0.88, "./tasks/BondlingFairyland/exit_prompt.png")

    def _bondling_room_action(self, action):
        timeout = Timer(25).start()
        interval = Timer(3)
        attempts = 0
        absent = 0
        refreshed = False
        confirms = 0
        while not timeout.reached():
            self.screenshot()
            if action == 'exit' and (self.appear(self.I_ROOM_EXIT_PROMPT) or self.appear(self.I_GI_SURE)):
                absent = 0
                if not confirms or interval.reached():
                    if confirms >= 3:
                        break
                    roi = (710, 425, 90, 30)
                    self.click(RuleClick(roi_front=roi, roi_back=roi, name='bondling_exit_confirm'))
                    confirms += 1
                    interval.reset()
                continue
            if not self.is_in_room(False):
                absent += 1
                if absent >= 2:
                    return True
                continue
            absent = 0
            if interval.started() and not interval.reached():
                continue
            if attempts >= 4:
                break
            if attempts == 3 and not refreshed:
                refreshed = True
                self._use_bondling_adb_screenshots()
                self.screenshot()
                timeout.reset()
                if action == 'exit' and (self.appear(self.I_ROOM_EXIT_PROMPT) or self.appear(self.I_GI_SURE)):
                    continue
                if not self.is_in_room(False):
                    continue
            if action == 'fire':
                if self._cooperation_should_stop():
                    raise TaskEnd
                if not self.appear(self.I_FIRE, threshold=0.7):
                    continue
                roi = (1185, 608, 40, 27)
            else:
                if not self.appear(self.I_BACK_YELLOW):
                    continue
                roi = (32, 30, 22, 18)
            button = RuleClick(roi_front=roi, roi_back=roi, name='bondling_room_' + action)
            if attempts == 3:
                key = self.device.config.script.device.control_method
                old = self.device.click_methods[key]
                try:
                    self.device.click_methods[key] = self.device.click_adb
                    self.click(button)
                finally:
                    self.device.click_methods[key] = old
            else:
                self.click(button)
            attempts += 1
            interval.reset()
        raise GameStuckError('契灵房间操作未响应，停止重复点击: ' + action)

    def _prepare_click_ready(self, context: BattleContext, config: GeneralBattleConfig) -> bool:
        # 已锁定则跳过准备按钮点击(避免误匹配点到右侧式神), 等系统自动开战
        if getattr(self, '_room_locked', False):
            return False
        return super()._prepare_click_ready(context, config)


    def _handle_battle_fail_abandon(self, timeout: float = 3.0, max_attempts: int = 3) -> bool:
        """等待并点击“放弃结契”，确认按钮消失后再继续处理结算页。"""
        # 成功结算没有“放弃结契”，不要为正常成功页面增加等待。
        if self.appear(self.I_CAP_SUCCESS) or self.appear(self.I_BATTLE_SUCCESS):
            return False

        # Keep retry budget across result-handler calls; expected failure is not an error.
        now = monotonic()
        if not self.appear(self.I_BATTLE_FAIL_ABANDON):
            self._abandon_started = None
            return False
        started = getattr(self, '_abandon_started', None)
        if started is None:
            self._abandon_started = now
            self._abandon_clicks = 0
            self._abandon_adb_attempted = False
            self._abandon_last_click = -100.0
        elif now - started > 30:
            raise GameStuckError('契灵放弃结契持续未响应，重新恢复页面')
        if now - self._abandon_last_click < 3:
            return True
        if self._abandon_clicks >= 3:
            if not self._abandon_adb_attempted:
                self._abandon_adb_attempted = True
                self._recover_abandon_with_adb()
            return True
        self._abandon_last_click = now
        self._abandon_clicks += 1
        max_attempts = 1
        logger.info('Wait for battle fail abandon')
        timeout_timer = Timer(timeout).start()
        attempts = 0
        while not timeout_timer.reached():
            if attempts == 0 and (
                self.appear(self.I_CAP_SUCCESS)
                or self.appear(self.I_BATTLE_SUCCESS)
            ):
                logger.info('Bondling result confirmed successful, skip abandon')
                return False
            if not self.appear(self.I_BATTLE_FAIL_ABANDON):
                if attempts > 0:
                    logger.info('Battle fail abandon disappeared')
                    self._abandon_started = None
                    return True
            elif attempts < max_attempts and self.appear_then_click(
                self.I_BATTLE_FAIL_ABANDON,
                interval=0.5,
            ):
                attempts += 1
                logger.info(f'Click battle fail abandon: {attempts}/{max_attempts}')
            self.screenshot()

        if attempts > 0:
            if self.appear(self.I_BATTLE_FAIL_ABANDON):
                logger.warning(
                    'Battle fail abandon did not disappear after '
                    f'{attempts} click(s)'
                )
            else:
                logger.info('Battle fail abandon disappeared')
            # 已点击过时禁止同一轮再执行安全区随机点击，避免误触其他结算操作。
            return True

        logger.warning(
            f'Battle fail abandon did not appear within {timeout:g} seconds'
        )
        return False


    def _use_bondling_adb_screenshots(self):
        # Use fresh frames for the rest of this task; restore the device mapping on exit.
        key = self.device.config.script.device.screenshot_method
        if not hasattr(self, '_abandon_screenshot_restore'):
            self._abandon_screenshot_restore = (key, self.device.screenshot_methods[key])
            self.device.screenshot_methods[key] = self.device.screenshot_adb

    def _recover_abandon_with_adb(self):
        self._use_bondling_adb_screenshots()
        self.screenshot()
        if not self.appear(self.I_BATTLE_FAIL_ABANDON):
            self._abandon_started = None
            logger.info('ADB fresh frame no longer shows abandon; continue settlement')
            return
        button = RuleClick(roi_front=(450, 612, 85, 25), roi_back=(450, 612, 85, 25),
                           name='bondling_abandon_adb_recovery')
        key = self.device.config.script.device.control_method
        previous = self.device.click_methods[key]
        try:
            self.device.click_methods[key] = self.device.click_adb
            self.click(button)
        finally:
            self.device.click_methods[key] = previous
        logger.info('Abandon did not respond; issued one bounded ADB recovery click')
        self.screenshot()
        if not self.appear(self.I_BATTLE_FAIL_ABANDON):
            self._abandon_started = None

    def _restore_abandon_screenshot(self):
        saved = getattr(self, '_abandon_screenshot_restore', None)
        if saved is not None:
            key, method = saved
            self.device.screenshot_methods[key] = method
            del self._abandon_screenshot_restore

    def _handle_low_plate_warning(self):
        # Scope both the warning and actions to this exact dialog, not exhaustion/shop UI.
        rule = RuleOcr(roi=(420, 244, 445, 101), area=(420, 244, 445, 101),
                       mode="Full", method="Default", keyword="", name="bondling_plate_warning")
        text = ''.join(item.ocr_text for item in rule.detect_and_ocr(self.device.image)).replace(' ', '')
        if not all(word in text for word in ('百物式盘', '较少', '继续挑')):
            return False
        checkbox = RuleClick(roi_front=(556, 356, 10, 10), roi_back=(556, 356, 10, 10), name='bondling_plate_no_tip')
        proceed = RuleClick(roi_front=(711, 423, 90, 30), roi_back=(711, 423, 90, 30), name='bondling_plate_continue')
        def unchecked():
            # The unchecked circle has a solid dark centre; a selected tick breaks it.
            patch = self.device.image[353:369, 553:569, :3]
            return bool((patch.max(axis=2) < 120).mean() > 0.90)
        if unchecked():
            self.click(checkbox)
            timer = Timer(3).start()
            while not timer.reached():
                self.screenshot()
                if not unchecked():
                    break
            else:
                raise GameStuckError('契灵今日不再提示勾选未确认')
        self.click(proceed, interval=3)
        logger.info('契灵式盘较少提示：已确认今日不再提示，继续挑战')
        return True

    def _create_private_bond_team(self):
        if not self.ensure_private():
            raise ScriptError('契灵建房失败：未能确认不公开，取消创建房间')
        logger.info('Bondling private confirmed, create team')
        if not self.create_ensure(ensure_rules=[self.I_CREATE_TEAM]):
            raise ScriptError('Bondling private room creation was not confirmed')
        return True


    def goto_bondling_search(self) -> None:
        """进入契灵后先确认探查主页，处理上次未完成的抓捕页。"""
        self.goto_page(page_bondling_fairyland)
        wait = Timer(10).start()
        while not wait.reached():
            self.screenshot()
            if self.in_catch_ui() or self.appear(self.I_BALL_HELP):
                if self.appear_then_click(self.I_UI_BACK_YELLOW, interval=0.8):
                    logger.info('退出上次的契灵抓捕页，返回探查主页')
                continue
            if self.appear(self.I_BF_STORE):
                return
        raise GamePageUnknownError('Cannot confirm Bondling Fairyland search page')


    def run(self):
        from tasks.BondlingFairyland.cooperation import prepare_handoff, finish_run
        prepare_handoff(self)
        try:
            return self._run_handoff_task()
        finally:
            self._restore_abandon_screenshot()
            finish_run(self)

    def _cooperation_should_stop(self):
        from tasks.BondlingFairyland.cooperation import peer_stopped
        return peer_stopped(self)

    def _run_handoff_task(self):
        self._room_locked = False
        cong = self.config.bondling_fairyland

        if cong.bondling_config.check_enable:
            logger.hr('第一步, 检查契忆数量', 2)
            self.goto_page(page_mall, confirm_wait=2.5)
            self.ui_click(self.I_MALL_SCCALES, self.I_MALL_SCCALES_CHECK)
            self.ui_click(self.I_MALL_BONDLINGS_SURE, self.I_MALL_BONDLINGS_ON)
            MAX_COUNT = cong.bondling_config.limit_num
            cu, re, total = self.O_BL_CHECK_MONEY.ocr_digit_counter(self.device.image)
            if cu > 10000:  # 识别出现问题进行补正
                cu = int(str(cu)[1:])
            if cu >= MAX_COUNT:
                logger.info(f'契忆数量: {cu} 大于 {MAX_COUNT}')
                self.goto_page(page_main)
                self.set_next_run(task='BondlingFairyland', finish=True, success=True)
                raise TaskEnd
            logger.info(f'契忆数量: {cu} 小于 {MAX_COUNT}, 继续任务')
        logger.hr('第二步, 切换御魂', 2)
        self.switch_soul()
        logger.hr('第三步, 前往契灵主界面', 2)
        self.goto_bondling_search()
        logger.hr('第四步, 开始战斗准备', 2)
        self.current_count = 0
        self.limit_count = cong.bondling_config.limit_count  # 默认limit_count值
        logger.hr('Goto bondling area')
        self.goto_ball_area(BondlingClass.get_index(cong.bondling_config.bondling_stone_class))

        if cong.bondling_config.bondling_mode == BondlingMode.MODE1:  # model1只刷探查
            if cong.bondling_config.user_status != UserStatus.ALONE:
                raise ValueError(
                    f'Now is model1, but user status is not alone, current: {cong.bondling_config.user_status.value}')
            self.run_search(cong.bondling_config)
            self.goto_page(page_main)
            self.set_next_run(task='BondlingFairyland', finish=True, success=True)
            raise TaskEnd
        match cong.bondling_config.user_status:
            case UserStatus.handoff1:
                self.limit_count //= 2
                self.switch_ball()
            case UserStatus.handoff2:
                self.limit_count //= 2
                self.run_member()
                from tasks.BondlingFairyland.cooperation import require_handoff
                require_handoff(self)
                self.current_count = 0
                self.goto_page(page_bondling_fairyland)
                self.switch_ball()
            case UserStatus.LEADER | UserStatus.ALONE:
                self.switch_ball()
            case UserStatus.MEMBER:
                self.run_member()
            case _:
                logger.error(f'Unknown user status: {cong.bondling_config.user_status}')

    def run_leader(self):
        """  点击 求援， 组队模式  """
        logger.hr('Start run leader', 2)
        from tasks.BondlingFairyland.cooperation import publish_phase
        publish_phase(self, 'leader')
        phase_completed = False
        success = True
        is_first = True
        no_plate = False
        while 1:
            if self._cooperation_should_stop():
                success = False
                break
            def create_bond_team():
                nonlocal no_plate
                click_count = 0
                while 1:
                    self.screenshot()
                    if self._cooperation_should_stop():
                        return False
                    if self.appear(self.I_GI_IN_ROOM):
                        return True
                    if self._handle_low_plate_warning():
                        continue
                    if self.appear_then_click(self.I_C_PLATE_LESS, interval=1):
                        logger.info('棋盘不足,准备退出')
                        no_plate = True
                        return False
                    if click_count >= 6:
                        logger.error('Click fire failed')
                        logger.error(
                            'You might need to check your bondling number. It most possibly arrived to the max 500')
                        raise BondlingNumberMax
                    if self.check_and_invite(True):
                        continue
                    # 某些活动的时候出现 “选择共鸣的阴阳师”
                    if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                        continue
                    if self.appear(self.I_CREATE_TEAM, interval=1):
                        self._create_private_bond_team()
                        continue
                    # 求援
                    if self.appear(self.I_BALL_AREA, interval=1):
                        return False
                    if self.appear(self.I_BALL_HELP, interval=1):
                        cu, res, total = self.O_B_BALL_NUMBER.ocr(self.device.image)
                        logger.info(f'ball is cu {cu}, total {total}')
                        if cu <= 0 and total == 99:
                            logger.info('ball is not enough')
                            return False
                        if self.appear_then_click(self.I_BALL_HELP, interval=2):
                            sleep(1)
                            click_count += 1
                            continue

            self.screenshot()
        
            
            if success:
                is_first = True
                if not create_bond_team() and not no_plate:
                    if self._cooperation_should_stop():
                        break
                    # Capture success may return to search or exhaust the current batch.
                    # Let switch_ball select/summon again; this is not a role handoff.
                    logger.info('契灵本批结契结束，返回探查检查下一只，不交接身份')
                    return True
            
            if no_plate:
                #  TODO 不知为何无法识别，但会自动切换页面，不用也行
                #  if self.appear(self.I_C_PLATE_BUY):
                #     self.click(random_click(ltrb=(True, False, False, False)), interval=1.2)
                logger.info('棋盘不足，退出')
                phase_completed = True
                break

            self.check_and_invite(True)

            if self.current_count >= self.limit_count:
                if self.appear(self.I_GI_IN_ROOM):
                    # 次数达到也要邀请好友进房间,然后退出,不然队员无法判断是否完成契灵,出现异常
                    self.invite_friends(self.config.bondling_fairyland.invite_config)
                    # 等待三秒让队员进房间,避免队员没进房间出现异常
                    sleep(3)
                    phase_completed = True
                    logger.info(f'契灵次数:{self.current_count}已完成,退出')
                    break

            if datetime.now() - self.start_time >= self.limit_time:
                if self.appear(self.I_GI_IN_ROOM):
                    phase_completed = True
                    logger.info('bondling_fairyland time limit out')
                    break

            if self.appear(self.I_GI_IN_ROOM):
                # 点击挑战
                if not is_first:
                    if self.run_invite(config=self.config.bondling_fairyland.invite_config):
                        success = self.run_general_battle(self.config.bondling_fairyland.battle_config)
                        is_first = False
                    else:
                        # 邀请失败，退出任务
                        logger.warning('Invite failed and exit this bondling_fairyland task')
                        success = False
                        break

                # 第一次会邀请队友
                elif is_first:
                    if not self.run_invite(config=self.config.bondling_fairyland.invite_config, is_first=is_first):
                        logger.warning('Invite failed and exit this bondling_fairyland task')
                        success = False
                        break
                    else:
                        is_first = False
                        success = self.run_general_battle(self.config.bondling_fairyland.battle_config)
                        continue
        # 当结束或者是失败退出循环的时候只有两个UI的可能，在房间或者是在组队界面
        # 如果在房间就退出
        if self.exit_room():
            pass
        # 如果在组队界面就退出
        if self.exit_team():
            pass

        self.goto_page(page_bondling_fairyland)
        if phase_completed:
            publish_phase(self, 'leader_done')
        elif self.config.bondling_fairyland.bondling_config.user_status in (UserStatus.handoff1, UserStatus.handoff2):
            self.goto_page(page_main)
            self.config.task_delay(task='BondlingFairyland', success=False, server=False)
            raise TaskEnd
        # 引用配置
        if UserStatus.handoff1 == self.config.bondling_fairyland.bondling_config.user_status:
            self.current_count = 0
            self.run_member()
            from tasks.BondlingFairyland.cooperation import require_handoff
            require_handoff(self)
        self.goto_page(page_main)
        self.set_next_run(task='BondlingFairyland', finish=True, success=True)
        raise TaskEnd

    def run_member(self):
        logger.hr('Start run member', 2)
        from tasks.BondlingFairyland.cooperation import peer_finished

        # 开始等待队长拉人
        wait_time = self.config.bondling_fairyland.invite_config.wait_time
        wait_timer = Timer(wait_time.hour * 3600 + wait_time.minute * 60 + wait_time.second)
        wait_timer.start()
        success = True

        # 进入战斗流程
        self.device.stuck_record_add('BATTLE_STATUS_S')

        while 1:

            self.screenshot()

            if peer_finished(self):
                logger.info("契灵收到本轮队长交接确认")
                break

            if self._cooperation_should_stop():
                logger.info("契灵对端任务已终止，退出房间并收尾")
                break

            if wait_timer.reached():
                logger.info(f"队员等待超时:{wait_timer.current()}, 退出")
                break

            # if self.current_count >= self.limit_count:
            #     logger.info('Orochi count limit out')
            #     breakpush_n
            if datetime.now() - self.start_time >= self.limit_time:
                logger.info('BondlingFairyland time limit out')
                break

            if self.appear_accept():
                accepted = self.check_then_accept()
                self.device.stuck_record_add('BATTLE_STATUS_S')
                if accepted:
                    continue

            if self.is_in_room(False):
                logger.info("契灵：已经在组队房间中")
                self.screenshot()
                self._room_locked = bool(self.appear(self.I_LOCK))
                battle_state = self.wait_battle(wait_time=self.config.bondling_fairyland.invite_config.wait_time)
                if battle_state is True:
                    self.run_general_battle(self.config.bondling_fairyland.battle_config, battle_confirmed=True)
                    wait_timer.reset()
                    # 进入战斗流程
                    self.device.stuck_record_add('BATTLE_STATUS_S')
                elif battle_state is None:
                    logger.info('Late bondling invitation; wait for next invite')
                    wait_timer.reset()
                    self.device.stuck_record_add('BATTLE_STATUS_S')
                    continue
                else:
                    # A lost room or restarting leader is not a completed phase.
                    if peer_finished(self):
                        break
                    continue
            # 队长秒开的时候，检测是否进入到战斗中
            elif self.is_in_battle(False):
                self.run_general_battle(self.config.bondling_fairyland.battle_config, battle_confirmed=True)
                wait_timer.reset()
                # 进入战斗流程
                self.device.stuck_record_add('BATTLE_STATUS_S')
                continue

        while 1:
            self.screenshot()
            # 有一种情况是本来要退出的，但是队长邀请了进入的战斗的加载界面
            if self.appear(self.I_CHECK_MAIN) or self.appear(self.I_CHECK_EXPLORATION) or self.appear(
                    self.I_BALL_AREA) or self.appear(self.I_BALL_HELP):
                break
            # 如果可能在房间就退出
            if self.exit_room():
                pass
            # 如果还在战斗中，就退出战斗
            if self.exit_battle():
                pass
                # 引用配置
        self.goto_page(page_main)
        if UserStatus.MEMBER == self.config.bondling_fairyland.bondling_config.user_status:
            self.goto_page(page_main)
            self.set_next_run(task='BondlingFairyland', finish=True, success=True)
            raise TaskEnd

    def switch_ball(self):
        logger.hr('Start switch ball', 2)
        cong = self.config.bondling_fairyland

        bondling_config = cong.bondling_config
        battle_config = cong.battle_config

        logger.info(f'抓捕契灵: [{bondling_config.bondling_stone_class}] ')
        idx = BondlingClass.get_index(bondling_config.bondling_stone_class)
        current_ball_index = idx if idx is not None else 1
        capture_setting_checked = False
        while 1:
            if self._cooperation_should_stop():
                break
            # Check the effective per-role limit before selecting or spending stones.
            if self.current_count >= self.limit_count:
                logger.info('契灵当前身份次数已完成，停止选择下一只')
                break
            if datetime.now() - self.start_time >= self.limit_time:
                logger.info('契灵运行时间已到，停止选择下一只')
                break
            if not self.in_search_ui(screenshot=True):
                self.goto_bondling_search()
                self.goto_ball_area(current_ball_index)
                continue
            if bondling_config.bondling_mode != BondlingMode.MODE1:
                if self.ball_click(current_ball_index):
                    logger.info(f'Current ball index: {current_ball_index} ')
                else:
                    if self.run_stone(bondling_config.bondling_stone_enable):
                        continue
                    elif bondling_config.bondling_search_enable and bondling_config.user_status == UserStatus.ALONE:
                        if self.run_search(bondling_config, limit_cnt=random.randint(5, 20)):
                            logger.info('Bondling search finish, try to run catch')
                            continue
                        else:
                            break  # 时间到了或次数到了直接退出
                    else:
                        logger.info('No bondling stone, exit')
                        break
                # 检查结契设置
                if not capture_setting_checked:
                    self.capture_setting(bondling_config.bondling_mode)
                    capture_setting_checked = True
                try:
                    # 执行捕捉
                    if self.run_catch(bondling_config, battle_config):
                        logger.info(f'Catch successful and current ball number: {current_ball_index} ')
                    else:
                        break
                except BondlingNumberMax:
                    logger.error('Bondling number max, exit')
                    break
            else:
                # 否则就是模式1
                break

        if (bondling_config.user_status == UserStatus.handoff1
                and not self._cooperation_should_stop()):
            from tasks.BondlingFairyland.cooperation import publish_phase, require_handoff
            self.goto_page(page_bondling_fairyland)
            publish_phase(self, 'leader_done')
            self.current_count = 0
            self.run_member()
            require_handoff(self)
        elif (bondling_config.user_status == UserStatus.handoff2
              and not self._cooperation_should_stop()):
            from tasks.BondlingFairyland.cooperation import publish_phase
            publish_phase(self, 'leader_done')
        logger.info('BondlingFairyland task finished')
        self.goto_page(page_main)
        self.set_next_run(task='BondlingFairyland', finish=True, success=True)
        raise TaskEnd

    def _read_stone_stock(self):
        # Keep the full counter width; enlarge and isolate bright digits from the background.
        rule = copy.copy(self.O_B_STONE_NUMBER)
        previous = None
        for _ in range(5):
            self.screenshot()
            if not self.appear(self.I_STONE_SURE):
                raise GamePageUnknownError('Stone summon dialog disappeared while reading stock')
            crop = self.O_B_STONE_NUMBER.crop(self.device.image, self.O_B_STONE_NUMBER.roi)
            crop = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
            _, mask = cv2.threshold(gray, 120, 255, cv2.THRESH_BINARY)
            rule.roi = (0, 0, mask.shape[1], mask.shape[0])
            current, remaining, total = rule.ocr(cv2.cvtColor(mask, cv2.COLOR_GRAY2RGB))
            value = (current, remaining, total)
            valid = total > 0 and 0 <= current <= total and current + remaining == total
            if valid and value == previous:
                return current
            previous = value if valid else None
            sleep(0.3)
        raise GameStuckError('Cannot reliably read stone stock; stock exhaustion not confirmed')

    def run_stone(self, bondling_stone_enable: bool):
        """
        使用结契石 进行召唤 契灵
        :param bondling_stone_enable:
        :return:
        (0) 不开启使用结契石，(探查界面)返回False
        (1) 没有结契石了，(探查界面)返回False
        """
        # 没有启用使用石头购买契灵或者当前不在购买界面则直接退出
        if not bondling_stone_enable or not self.appear(self.I_STONE_SURE):
            self.ui_click_until_disappear(self.I_STONE_CLOSE, interval=1.2)
            return False
        cu = self._read_stone_stock()
        # 如果没有石头了
        if cu == 0:
            self.ui_click_until_disappear(self.I_STONE_CLOSE, interval=1.2)
            logger.warning(f'已经没有鸣契石召唤契灵了')
            return False
        while 1:
            self.screenshot()
            if not self.appear(self.I_STONE_SURE):
                sleep(random.uniform(1.5, 2))  # 等待购买后的动画, 否则已经买了但是下次再点击还会出现该界面
                return True
            for i in range(3):
                if self.appear_then_click(self.I_BUY_PLUS, interval=1):
                    sleep(0.5)
            if self.appear_then_click(self.I_GI_SURE, interval=1):
                continue
            if self.appear_then_click(self.I_STONE_SURE, interval=1):
                continue

    def run_search(self, bondling_config: BondlingConfig, limit_cnt: int = None):
        """
        运行探查
        :return:
        (1) 超出战斗的次数的了，(探查页面)返回False
        (2) 超过时间限制了，(探查页面)返回False
        (3) 打满五只球了，(探查界面)返回True
        (4) 打满对应limit_cnt次, (探查界面)返回True
        """
        self.lock_team()
        while 1:
            # 检查是不是在探查界面，
            if not self.in_search_ui(screenshot=True):
                continue
            # 检查是否打满limit_cnt次
            if limit_cnt is not None and limit_cnt <= 0:
                return True
            # 检查是否有挑战次数
            if self.current_count >= bondling_config.limit_count:
                logger.warning(f'No challenge count, exit')
                return False
            # 检查是否到了限制时间
            if datetime.now() - self.start_time >= self.limit_time:
                logger.warning(f'No time, exit')
                return False
            if self.click_search():
                self.run_general_battle(self.general_battle_config, exit_matcher=self.I_BF_STORE)
                if limit_cnt is not None:
                    limit_cnt = limit_cnt - 1
                    logger.info(f'Remain search battle: {limit_cnt}')
            else:
                logger.warning(f'Full five ball')
                return True

    def run_catch(self, bondling_config: BondlingConfig, battle_config: GeneralBattleConfig):
        """
        执行捕捉的(确保进入了结契界面)
        :return:
        (1) 盘子没了，返回False (退出页面是结契界面)
        (2) 时间到了，返回False (退出页面是结契界面)
        (3) 挑战次数到了，返回False (退出页面是结契界面)
        (4) 捕获成功，返回True (退出页面是捕获的页面)
        """
        logger.hr('Start run catch', 2)
        self.lock_team()

        def check_ball_number():
            self.screenshot()
            cu, res, total = self.O_B_BALL_NUMBER.ocr(self.device.image)
            if cu == 0 and cu + res == total and total == 99:
                logger.warning(f'No ball number, exit')
                return False
            return True

        # 检查抓捕契灵剩余数量
        if not check_ball_number():
            return False

        # 开始执行循环
        success = True
        logger.hr(f'开始执行战斗循环', 2)
        while 1:
            self.screenshot()

            if self.appear(self.I_BALL_AREA):
                return True

            # 如果不在结契界面，就等待
            if not self.in_catch_ui():
                continue

            # 检查是否有挑战次数
            if self.current_count >= bondling_config.limit_count:
                logger.warning(f'No challenge count, exit')
                return False
            # 检查是否到了限制时间
            if datetime.now() - self.start_time >= self.limit_time:
                logger.warning(f'No time, exit')
                return False

            # 引用配置
            cong = self.config.bondling_fairyland
            match cong.bondling_config.user_status:
                case UserStatus.ALONE:
                    if not self.run_alone():
                        # TODO 不知为何无法识别，但会自动切换页面，不用也行
                        # if self.appear(self.I_C_PLATE_BUY):
                        #     self.click(random_click(ltrb=(True, False, False, False)), interval=1.2)
                        logger.info('棋盘不足，退出')
                        return False
                    self.run_general_battle(battle_config)
                case _:
                    if self.run_leader():
                        return success
                    return False

    def is_room_dead(self) -> bool:
        # 如果在探索界面或者是出现在组队界面，那就是可能房间死了
        sleep(0.5)
        if self.appear(self.I_MATCHING) or self.appear(self.I_CHECK_EXPLORATION):
            sleep(0.5)
            if self.appear(self.I_MATCHING) or self.appear(self.I_CHECK_EXPLORATION):
                return True
        return False

    def ball_click(self, index: int) -> bool:
        """
        点击球, 进去结契战斗的界面
        :param index:
        :return:
        """

        def get_click_target(ind: int):
            """获取对应契灵点击位置"""
            match = {
                1: self.C_STONE_1,
                2: self.C_STONE_2,
                3: self.C_STONE_3,
                4: self.C_STONE_4,
                5: self.C_STONE_5,
            }
            return match[(ind - 1) % 4 + 1]

        click_target = get_click_target(index)
        click_count = 0
        logger.info(f'Click ball index: {index}')
        while 1:
            self.screenshot()
            if self.appear(self.I_BALL_HELP):
                return True
            if click_count >= 3:
                return False
            # 点击
            if self.click(click_target, interval=1):
                click_count += 1

    def goto_ball_area(self, index: int):
        """进入契灵对应地域,最终在探查界面"""

        def get_click_area(ind: int):
            """获取对应契灵地域点击位置"""
            if 1 <= ind <= 4:  # 平安京
                return self.C_AREA_1
            if 5 <= ind <= 8:  # 逢魔之原
                return self.C_AREA_2
            return None

        # 进入地域页面
        while True:
            self.screenshot()
            if self.appear(self.I_CHECK_AREA, interval=0.6):
                break
            if self.appear_then_click(self.I_BALL_AREA, interval=1.2):
                continue
        # 点击对应地域并返回契灵主界面
        self.ui_click(get_click_area(index), self.I_BALL_AREA, interval=0.8)

    def _enable_capture_option(self, disabled_rule, interval: float = 1) -> None:
        timeout = Timer(10).start()
        absent_frames = 0
        while not timeout.reached():
            self.screenshot()
            if not self.appear(self.I_CAPTION_ENSURE):
                raise GamePageUnknownError('Bondling capture settings dialog disappeared')
            if not self.appear(disabled_rule):
                absent_frames += 1
                if absent_frames >= 2:
                    return
            else:
                absent_frames = 0
                self.appear_then_click(disabled_rule, interval=interval)
        raise GameStuckError('Bondling capture option did not switch on')

    def capture_setting(self, mode: BondlingMode) -> None:
        """
        第一次进入任务的时候触发这一项方法：为了确保用户的选择默认是正确的
        在结契的跳转页面，进入结契设置，按照模式来勾选
        :param mode:
        :return:
        """
        if mode == BondlingMode.MODE1:
            return None
        logger.info(f'Capture setting mode: {mode}')
        self.ui_click(self.I_CLICK_CAPTION, self.I_CAPTION_ENSURE, interval=1)  # 打开结契设置
        self._enable_capture_option(self.I_C_AUTO_FALSE, interval=1)
        self._enable_capture_option(self.I_C_MINIMAL_MODE_DISABLE, interval=0.8)

        target_true = None
        target_false = None
        target_first = None
        target_continuous = None
        if mode == BondlingMode.MODE3:
            target_true = self.I_C_MIDUM_TRUE
            target_false = self.I_C_MIDUM_FALSE
            target_first = self.I_C_FIRST_ENABLE
            target_continuous = self.I_C_CONTINUOUS_ENABLE
        elif mode == BondlingMode.MODE2:
            target_true = self.I_C_LOW_TRUE
            target_false = self.I_C_LOW_FALSE
            target_first = self.I_C_FIRST_DISABLE
            target_continuous = self.I_C_CONTINUOUS_DISABLE
        elif mode == BondlingMode.MODE4:  # 高级盘子不需要设置连续结契和羁绊式神
            target_true = self.I_C_HIGH_TRUE
            target_false = self.I_C_HIGH_FALSE
        if target_true is not None:  # 切换盘子
            self.ui_click(target_false, target_true, interval=1)
        if target_continuous is not None:  # 是否连续结契
            self.ui_click_until_disappear(target_continuous, interval=1)
        if target_first is not None:  # 是否使用羁绊式神
            self.ui_click_until_disappear(target_first, interval=1)
        # 点击确定退出
        self.ui_click_until_disappear(self.I_CAPTION_ENSURE, interval=1)
        return None

    def lock_team(self):
        """
        锁定队伍(在探查或者是结契的界面)
        :return:
        """
        while 1:
            self.screenshot()
            if self.appear(self.I_BALL_LOCK):
                break
            if self.appear(self.I_BF_LOCK):
                break
            if self.appear_then_click(self.I_BALL_UNLOCK, interval=1):
                continue
            if self.appear_then_click(self.I_BF_UNLOCK, interval=1):
                continue

    @cached_property
    def limit_time(self) -> timedelta:
        if not self.config.bondling_fairyland.bondling_config.limit_time:
            return timedelta(minutes=20)
        limit_time = self.config.bondling_fairyland.bondling_config.limit_time
        return timedelta(hours=limit_time.hour, minutes=limit_time.minute, seconds=limit_time.second)

    def run_alone(self):
        """
        单人 挑战， 主要是结契时的挑战
        """
        click_count = 0
        while 1:
            self.screenshot()
            if not self.appear(self.I_BALL_FIRE, threshold=0.7):
                return True
            # 盘子少于10个停止,略过具体数量防止ocr识别错误导致退出
            if self.appear_then_click(self.I_C_PLATE_LESS, interval=1):
                return False
            if self.appear_then_click(self.I_BALL_FIRE, interval=1):
                click_count += 1
                continue
            if click_count >= 3:
                logger.error('Click fire failed')
                logger.error('You might need to check your bondling number. It most possibly arrived to the max 500')
                raise BondlingNumberMax
            # 某些活动的时候出现 “选择共鸣的阴阳师”
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue

    def wait_battle(self, wait_time: time) -> bool | None:
        """
        在房间等待,(要求保证在房间里面) 队长开启战斗
        如果队长跑路了，或者的等待了很久还没开始
        :return: 如果成功进入战斗（反正就是不在房间 ）返回 True
                 如果失败了，（退出房间）返回 False
                 如果接受邀请过慢而回到契灵主界面，返回 None，继续等待下一轮邀请
        """
        wait_second = wait_time.hour * 3600 + wait_time.minute * 60 + wait_time.second
        self.timer_wait = Timer(wait_second)
        self.timer_wait.start()
        logger.info(f'Wait battle {wait_second} seconds')
        success = True
        while 1:
            self.screenshot()

            if self.appear(self.I_EXIT):
                success = True
                logger.info("契灵：已经在战斗场景中")
                break

            from tasks.BondlingFairyland.cooperation import peer_finished
            if peer_finished(self) or self._cooperation_should_stop():
                success = False
                break

            # 队员接受邀请过慢时，队长可能已经开始战斗。游戏会短暂显示
            # 房间后把队员退回契灵主界面；该状态应继续等待下一轮邀请，
            # 不能按房间销毁结束整个队员任务。
            if not self.is_in_room(False) and (
                    self.appear(self.I_CHECK_BONDLING_FAIRYLAND)
                    or self.appear(self.I_BALL_AREA)
                    or self.appear(self.I_BALL_HELP)):
                self.screenshot()
                if not self.is_in_room(False) and (
                        self.appear(self.I_CHECK_BONDLING_FAIRYLAND)
                        or self.appear(self.I_BALL_AREA)
                        or self.appear(self.I_BALL_HELP)):
                    logger.warning('Late invitation: returned to bondling fairyland, wait for next invite')
                    success = None
                    break

            # 只有稳定回到庭院或探索页，才按房间确实已经销毁处理。
            if self.appear(self.I_CHECK_MAIN) or self.appear(self.I_CHECK_EXPLORATION):
                self.screenshot()
                if self.appear(self.I_CHECK_MAIN) or self.appear(self.I_CHECK_EXPLORATION):
                    logger.warning('Room destroyed')
                    success = False
                    break

            if self.timer_wait.reached():
                logger.warning('Wait battle time out')
                success = False
                break

        # 调出循环只有这些可能性：
        # 1. 进入战斗（ui是战斗）
        # 2. 队长跑路（自己还是在房间里面）
        # 3. 等待时间到没有开始（还是在房间里面）
        # 4. 房间的时间到了被迫提出房间（这个时候来到了探索界面）
        # 5. 接受邀请过慢，回到契灵主界面等待下一轮邀请
        if success is False:
            logger.info('Leave room')
            self.exit_room()

        return success


    def in_catch_ui(self, screenshot=False) -> bool:
        """
        判断是否在结契的总界面
        :return:
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_BALL_FIRE)

    def in_search_ui(self, screenshot=False) -> bool:
        """
        判断是否在探查的总界面
        :return:
        """
        if screenshot:
            self.screenshot()
        return self.appear(self.I_BF_STORE) and not (
            self.in_catch_ui() or self.appear(self.I_BALL_HELP))

    def click_search(self) -> bool:
        """
        点击探查
        :return: 如果五个球满了 就返回False。如果进入战斗不出现点击按钮那就是返回True
        """
        count = 0
        while 1:
            self.screenshot()
            if count >= 3:
                return False
            if not self.appear(self.I_BF_SEARSH):
                return True
            if self.appear_then_click(self.I_UI_CONFIRM, interval=1):
                continue
            if self.appear_then_click(self.I_UI_CONFIRM_SAMLL, interval=1):
                continue
            if self.appear_then_click(self.I_BF_SEARSH, interval=2):
                count += 1
                continue
        return False

    @cached_property
    def general_battle_config(self):
        gbc = GeneralBattleConfig()
        gbc.lock_team_enable = True
        gbc.preset_enable = False
        gbc.green_enable = False
        gbc.random_click_swipt_enable = False
        return gbc

    def switch_soul(self):
        def do_switch_soul(ts: str, g: str | int, te: str | int):
            if ts is None:
                raise ValueError(f'Invalid switch soul config on {bondling_config.bondling_stone_class.value}')
            if ts == 'int':
                self.run_switch_soul((g, te))
            if ts == 'str':
                self.run_switch_soul_by_name(g, te)

        cong = self.config.bondling_fairyland
        if not cong.bondling_switch_soul.enable:
            return
        bondling_config = cong.bondling_config
        bondling_switch_soul = cong.bondling_switch_soul
        self.goto_page(page_shikigami_records)
        # 单刷探查配置
        if bondling_config.bondling_mode == BondlingMode.MODE1:
            type_str, (group, team) = bondling_switch_soul.get_switch_by_name('search_switch')
            do_switch_soul(type_str, group, team)
            return
        # 刷契灵配置
        type_str, (group, team) = bondling_switch_soul.get_switch_by_enum(bondling_config.bondling_stone_class)
        do_switch_soul(type_str, group, team)
        # 启用了刷契灵时开启探查且是单人模式
        if bondling_config.bondling_search_enable and bondling_config.user_status == UserStatus.ALONE:
            type_str, (group, team) = bondling_switch_soul.get_switch_by_name('search_switch')
            do_switch_soul(type_str, group, team)


if __name__ == '__main__':
    from module.config.config import Config
    from module.device.device import Device

    config = Config('SWITCH')
    device = Device(config)
    t = ScriptTask(config, device)
    t.run()
    # image = task.screenshot()

    # con = config.bondling_fairyland
    # task.lock_team()
    # t.switch_ball()
    # t.run_stone(True,BondlingClass.TOMB_GUARD)
    # task.run_invite(config=config.bondling_fairyland.invite_config, is_over=False, is_first=True)
