import asyncio
import random
import re
import string

from thefuzz import process
from pyrogram.types import InlineKeyboardMarkup, Message
from pyrogram.errors import MessageIdInvalid

from embykeeper.utils import to_iterable

from ..link import Link
from . import BotCheckin
from ._base import default_keywords


class CCCheckin(BotCheckin):
    name = "CC公益"
    bot_username = "EmbyCc_bot"
    bot_checkin_cmd = "/start"
    bot_checked_keywords = ["已经签到过了"]
    bot_checkin_caption_pat = "请选择正确验证码"
    max_retries = 1
    additional_auth = ["ocr"]

    async def message_handler(self, client, message: Message):
        text = message.text or message.caption or ""
        result_keywords = (
            *to_iterable(self.bot_checked_keywords),
            *to_iterable(self.bot_success_keywords),
            *(to_iterable(self.bot_fail_keywords) or default_keywords["fail"]),
            *(to_iterable(self.bot_account_fail_keywords) or default_keywords["account_fail"]),
            *(to_iterable(self.bot_too_many_tries_fail_keywords) or default_keywords["too_many_tries_fail"]),
            "签到成功",
            "簽到成功",
            "签到完成",
            "簽到完成",
            "打卡成功",
            "打卡完成",
        )
        if (
            any(keyword in text for keyword in ("欢迎使用", "CC Play"))
            and not any(
                re.search(rf"{re.escape(keyword)}(?!\s*(?:后|後|之后|之後|以后|以後|时|時|可|才能))", text)
                for keyword in result_keywords
            )
            and isinstance(message.reply_markup, InlineKeyboardMarkup)
        ):
            keys = [k.text for r in message.reply_markup.inline_keyboard for k in r]
            for k in keys:
                if "签到" in k:
                    await asyncio.sleep(random.uniform(0.5, 1.5))
                    try:
                        await message.click(k)
                    except (TimeoutError, MessageIdInvalid):
                        pass
                    return
            else:
                self.log.warning(f"签到失败: 账户错误.")
                return await self.fail()
        await super().message_handler(client, message)

    async def on_text(self, message: Message, text: str):
        failed = text and (
            any(
                keyword in text for keyword in to_iterable(self.bot_fail_keywords) or default_keywords["fail"]
            )
            or re.search(
                r"(?:未|尚未|没有|沒有|还未|還未)(?:能)?(?:(?:签到|簽到)成功|成功(?:签到|簽到))", text
            )
        )
        if failed:
            priority_keywords = (
                *to_iterable(self.bot_text_ignore),
                *(to_iterable(self.bot_account_fail_keywords) or default_keywords["account_fail"]),
                *(
                    to_iterable(self.bot_too_many_tries_fail_keywords)
                    or default_keywords["too_many_tries_fail"]
                ),
            )
            if not any(keyword in text for keyword in priority_keywords):
                self.log.info("签到失败, 正在重试.")
                return await self.retry()
        return await super().on_text(message, text)

    async def on_photo(self, message: Message):
        """分析分析传入的验证码图片并返回验证码."""
        if not message.reply_markup:
            return
        for i in range(3):
            result: str = await Link(self.client).ocr(message.photo.file_id)
            if result:
                self.log.debug(f"远端已解析答案: {result}.")
                break
            else:
                self.log.warning(f"远端解析失败, 正在重试解析 ({i + 1}/3).")
        else:
            self.log.warning(f"签到失败: 验证码识别错误.")
            return await self.fail()
        options = [k.text for r in message.reply_markup.inline_keyboard for k in r]
        result = result.translate(str.maketrans("", "", string.punctuation)).replace(" ", "")
        captcha, score = process.extractOne(result, options)
        if score < 50:
            self.log.warning(f"远端答案难以与可用选项相匹配 (分数: {score}/100).")
        self.log.debug(f"[gray50]接收验证码: {captcha}.[/]")
        await asyncio.sleep(random.uniform(2, 4))
        try:
            await message.click(captcha)
        except (TimeoutError, MessageIdInvalid):
            pass
