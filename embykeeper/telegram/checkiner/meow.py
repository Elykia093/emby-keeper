import asyncio
import random
import re
from pyrogram.types import Message
from pyrogram.errors import MessageIdInvalid

from embykeeper.utils import to_iterable

from ._base import BotCheckin, MessageType, default_keywords
from ._templ_a import TemplateACheckin


class MeowCheckin(TemplateACheckin):
    name = "飞了个喵"
    bot_username = "gymeowfly_bot"

    def is_checkin_result(self, text: str):
        if "请先验证你不是机器人" in text:
            return False
        if "验证码" in text and any(word in text for word in ("请输入", "请选择", "输入验证码", "填写")):
            return False
        return any(
            re.search(rf"{re.escape(keyword)}(?!\s*(?:后|後|之后|之後|以后|以後|时|時|可|才能))", text)
            for keyword in ("签到成功", "簽到成功", "已经签到", "今日已签到")
        )

    def message_type(self, message: Message):
        caption = message.caption or ""
        if message.photo and self.is_checkin_result(caption):
            return MessageType.CAPTION
        return super().message_type(message)

    async def message_handler(self, client, message: Message):
        if self.is_checkin_result(message.text or message.caption or ""):
            return await BotCheckin.message_handler(self, client, message)
        if message.caption and "请先验证你不是机器人" in message.caption and message.reply_markup:
            keys = [k.text for r in message.reply_markup.inline_keyboard for k in r]
            for k in keys:
                if "我不是机器人" in k:
                    await asyncio.sleep(random.uniform(0.5, 1.5))
                    try:
                        await message.click(k)
                    except TimeoutError:
                        self.log.debug(f"点击签到按钮无响应, 可能按钮未正确处理点击回复. 一般来说不影响签到.")
                    except MessageIdInvalid:
                        pass
                    return
            else:
                self.log.warning(f"签到失败: 账户错误.")
                return await self.fail()
        else:
            return await super().message_handler(client, message)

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
