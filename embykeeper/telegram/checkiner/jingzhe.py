import asyncio
import re

from pyrogram.errors import DataInvalid, MessageIdInvalid
from pyrogram.types import InlineKeyboardMarkup, Message

from embykeeper.utils import to_iterable

from ._base import default_keywords
from ._templ_a import TemplateACheckin
from ._templ_ai import TemplateAICheckin


class JingzheCheckin(TemplateAICheckin):
    name = "惊蛰"
    bot_username = "JingzheProbot"
    templ_panel_keywords = ["请选择功能"]
    bot_checkin_caption_pat = r"签到图片验证|请计算(?:上方)?图片?中的?算式"
    bot_success_keywords = ["签到成功", "簽到成功"]
    bot_checked_keywords = ["今天已经签到", "今天已签到", "今日已签到", "今日已经签到"]
    bot_fail_keywords = ["失败", "错误", "超时", "过期"]
    result_pattern = re.compile(
        r"^[^\w\n]*(?:恭喜)?[您你]?(?:(?:今[天日])?[签簽]到成功|今[天日]已(?:经)?签到(?:过了?|了)?)"
        r"[ \t]*(?=$|[!！,，。|｜:：~～+])",
        re.MULTILINE,
    )
    ai_prompt = "请计算图片中的算式，从候选数字按钮中选择计算结果。无法看清算式时不要猜测。"
    captcha_timeout = 45

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._captcha_lock = asyncio.Lock()
        self._handled_challenges = set()
        self._latest_challenge = None

    async def message_handler(self, client, message: Message):
        if self.finished.is_set():
            return

        text = message.caption or message.text or ""
        if not text:
            return
        if message.photo and re.search(self.bot_checkin_caption_pat, text):
            if self.bot_use_captcha:
                await self.on_photo(message)
            return

        if self.should_process_callback_text(text) and await self.on_text(message, text):
            return

        # 主菜单也带图片，不能交给 AI 模板当作验证码处理。
        return await TemplateACheckin.message_handler(self, client, message)

    async def on_text(self, message: Message, text: str) -> bool:
        """返回是否已处理结果，菜单中的签到说明仍需交给菜单模板。"""
        if self.finished.is_set():
            return True
        priority = (
            *to_iterable(self.bot_text_ignore),
            *(to_iterable(self.bot_account_fail_keywords) or default_keywords["account_fail"]),
            *(to_iterable(self.bot_too_many_tries_fail_keywords) or default_keywords["too_many_tries_fail"]),
        )
        if any(word in text for word in priority):
            await super().on_text(message, text)
        elif any(word in text for word in to_iterable(self.bot_fail_keywords)) or re.search(
            r"(?:未|没有|沒有)(?:能)?[签簽]到成功", text
        ):
            self.log.info("签到未成功, 正在重试.")
            await self.retry()
        elif self.result_pattern.search(text) or (
            self.t_config.bot_success_keywords
            and any(word in text for word in to_iterable(self.bot_success_keywords))
            and not any(word in text for word in self.bot_checked_keywords)
        ):
            await super().on_text(message, text)
        else:
            return False
        return True

    async def on_unexpected_text(self, message: Message):
        # 未知题面不能回退到通用文本 AI 的模糊点击或文字回复。
        self.log.debug("忽略未识别的惊蛰消息, 等待签到结果.")

    async def on_button_answer(self, answer):
        if not self.finished.is_set():
            return await super().on_button_answer(answer)

    async def retry(self):
        self._latest_challenge = None
        return await super().retry()

    def match_button(self, answer, options):
        return answer if answer in options else None

    def build_prompt(self, options, prompt=None):
        instruction = "请计算图片中的算式，只选择与计算结果相等的数字按钮；不要猜测缺失的数字或运算符。"
        return super().build_prompt(options, f"{prompt or self.ai_prompt}\n{instruction}")

    async def on_photo(self, message: Message):
        if self.finished.is_set():
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.captcha_timeout

        markup = message.reply_markup
        buttons = (
            [
                (button, x, y)
                for y, row in enumerate(markup.inline_keyboard)
                for x, button in enumerate(row)
                if button.callback_data and re.fullmatch(r"[+-]?[0-9]+", button.text)
            ]
            if isinstance(markup, InlineKeyboardMarkup)
            else []
        )
        photo = message.photo
        fingerprint = (
            message.id,
            photo.file_unique_id or photo.file_id,
            tuple((button.text, button.callback_data) for button, _, _ in buttons),
        )
        if fingerprint in self._handled_challenges:
            return
        self._latest_challenge = fingerprint

        async with self._captcha_lock:
            if (
                self.finished.is_set()
                or fingerprint in self._handled_challenges
                or fingerprint != self._latest_challenge
            ):
                return
            # 同一消息可被编辑为新题，去重必须同时包含图片和按钮内容。
            self._handled_challenges.add(fingerprint)
            options = [button.text for button, _, _ in buttons]
            if not options or len({int(option) for option in options}) != len(options):
                self.log.warning("签到失败: 算式验证缺少唯一的数字候选按钮, 正在重试.")
                return await self.retry()

            try:
                if loop.time() >= deadline:
                    raise TimeoutError
                async with asyncio.timeout_at(deadline):
                    image = await self.client.download_media(message, in_memory=True)
                    if image is None:
                        raise OSError("未能下载算式图片")
                    with image:
                        answer = await self.solve_with_llm(image, options)
            except (OSError, TimeoutError):
                if not self.finished.is_set() and fingerprint == self._latest_challenge:
                    self.log.warning("签到失败: 算式图片下载或识别失败或超时, 正在重试.")
                    await self.retry()
                return

            if self.finished.is_set() or fingerprint != self._latest_challenge:
                return
            button = self.match_button(answer, options)
            if button is None or loop.time() >= deadline:
                self.log.warning("签到失败: 图像模型未在时限内返回候选数字的准确答案, 正在重试.")
                return await self.retry()

            _, x, y = buttons[options.index(button)]
            self.log.info(f'算式验证选择数字按钮: "{button}".')
            try:
                result = await message.click(x=x, y=y)
            except (TimeoutError, MessageIdInvalid, DataInvalid):
                self.log.warning("算式按钮点击未确认或消息已失效, 等待后续签到结果.")
                return
            if not self.finished.is_set() and fingerprint == self._latest_challenge:
                await self.on_captcha_button_answer(result)
