from __future__ import annotations

import asyncio
from typing import Any
from urllib.parse import parse_qs, quote, urljoin, urlsplit, urlunsplit

from curl_cffi import CurlOpt
from curl_cffi.requests import AsyncSession, RequestsError
from pyrogram.errors import RPCError
from pyrogram.raw.functions.messages import RequestMainWebView
from pyrogram.raw.types import InputPeerUser, InputUser

from embykeeper.runinfo import RunStatus
from embykeeper.utils import get_proxy_str, truncate_str

from .. import get_telegram_proxy_str
from ._base import BaseBotCheckin

__ignore__ = True


class ZzmCheckin(BaseBotCheckin):
    name = "这只猫"
    bot_username = "zzmeb_bot"

    async def open_mini_app(self) -> str:
        peer = await self.client.resolve_peer(self.bot_username)
        if not isinstance(peer, InputPeerUser):
            raise RuntimeError("无法解析 MINIAPP 机器人")
        result = await self.client.invoke(
            RequestMainWebView(
                peer=peer,
                bot=InputUser(user_id=peer.user_id, access_hash=peer.access_hash),
                platform="web",
            )
        )
        url = getattr(result, "url", None)
        if not isinstance(url, str):
            raise RuntimeError("无法取得 MINIAPP 登录地址")
        try:
            parsed = urlsplit(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError
            parsed.port
        except ValueError:
            raise RuntimeError("MINIAPP 登录地址无效") from None
        query, fragment = parse_qs(parsed.query, keep_blank_values=True), parse_qs(
            parsed.fragment, keep_blank_values=True
        )
        init_data = query.get("tgWebAppData", []) + fragment.get("tgWebAppData", [])
        if len(init_data) != 1 or not init_data[0].strip():
            raise RuntimeError("无法取得有效的 Telegram MINIAPP 授权数据")
        self._origin = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
        self._miniapp_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))
        return init_data[0]

    def request_proxy(self) -> str | None:
        if "use_proxy" not in self.config:
            return get_telegram_proxy_str(curl=True)
        if self.config["use_proxy"] is not True:
            return None
        from embykeeper.config import config as global_config

        return get_proxy_str(global_config.proxy, curl=True)

    def redact_message(self, message: str) -> str:
        for secret in self._secrets:
            message = message.replace(secret, "[REDACTED]").replace(quote(secret, safe=""), "[REDACTED]")
        return truncate_str(message, 200)

    def response_message(self, payload: Any, fallback: str) -> str:
        if isinstance(payload, dict):
            for key in ("message", "error", "detail"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return self.redact_message(value.strip())
        return fallback

    async def request_json(self, session: AsyncSession, method: str, path: str, **kwargs) -> tuple[int, Any]:
        response = await session.request(method, urljoin(f"{self._origin}/", path.lstrip("/")), **kwargs)
        try:
            return response.status_code, response.json()
        except ValueError:
            return response.status_code, {"message": "MINIAPP 返回非 JSON 响应"}

    def checked_response(self, status: int, payload: Any, fallback: str) -> dict:
        if status == 401:
            raise RuntimeError("MINIAPP 登录已失效")
        if status == 403:
            raise RuntimeError("站点安全验证拦截")
        if not 200 <= status < 300 or not isinstance(payload, dict) or payload.get("ok") is not True:
            raise RuntimeError(self.response_message(payload, fallback))
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RuntimeError(fallback)
        return data

    def check_identity(self, data: dict):
        user = data.get("user")
        if not isinstance(user, dict) or str(user.get("tg")) != str(self.client.me.id):
            raise RuntimeError("MINIAPP 账号与当前 Telegram 用户不一致")
        if user.get("registrationOnly") is True:
            raise RuntimeError("请先在机器人中绑定并开通站点账号")

    async def get_profile(self, session: AsyncSession) -> dict:
        status, payload = await self.request_json(session, "GET", "/api/miniapp/bootstrap/core")
        data = self.checked_response(status, payload, "无法读取 MINIAPP 签到状态")
        profile = data.get("profile")
        if not isinstance(profile, dict) or type(profile.get("checkedInToday")) is not bool:
            raise RuntimeError("MINIAPP 签到状态响应异常")
        return profile

    async def run_api_flow(
        self, session: AsyncSession, init_data: str, app_url: str
    ) -> tuple[RunStatus, str]:
        page = await session.request("GET", app_url, headers={"Accept": "text/html"})
        if page.status_code == 403 or "cf-chl-" in page.text.lower() or "just a moment" in page.text.lower():
            return RunStatus.FAIL, "站点安全验证拦截"
        if not 200 <= page.status_code < 300:
            return RunStatus.FAIL, "无法打开 MINIAPP 页面"
        self.log.info("正在使用 Telegram MINIAPP 授权登录.")
        status, payload = await self.request_json(
            session, "POST", "/api/auth/telegram", json={"initData": init_data}
        )
        self.check_identity(self.checked_response(status, payload, "MINIAPP 登录失败"))
        status, payload = await self.request_json(session, "GET", "/api/auth/me")
        self.check_identity(self.checked_response(status, payload, "无法确认 MINIAPP 登录账号"))
        self.log.info("正在查询今日签到状态.")
        profile = await self.get_profile(session)
        if profile["checkedInToday"]:
            return RunStatus.NONEED, "今日已签到, 跳过提交"
        self.log.info("今日尚未签到, 正在提交签到.")
        status, payload = await self.request_json(session, "POST", "/api/user/checkin", json={})
        data = self.checked_response(status, payload, "MINIAPP 签到失败")
        new_score = data.get("newScore")
        if type(new_score) not in (int, float):
            return RunStatus.FAIL, "MINIAPP 签到响应缺少有效积分结果"
        self.log.info("正在复核签到结果.")
        profile = await self.get_profile(session)
        if not profile["checkedInToday"]:
            return RunStatus.FAIL, "签到提交后未能确认今日已签到"
        return RunStatus.SUCCESS, self.response_message(payload, "签到成功")

    async def start(self):
        self.ctx.start(RunStatus.INITIALIZING)
        self.ctx.status = RunStatus.RUNNING
        self._secrets = []
        self.log.info("开始这只猫签到, 正在打开 Telegram MINIAPP.")
        try:
            async with asyncio.timeout(float(self.timeout)):
                if type(getattr(self.client.me, "id", None)) is not int or self.client.me.id <= 0:
                    raise RuntimeError("无法取得当前 Telegram 用户身份")
                init_data = await self.open_mini_app()
                self._secrets.append(init_data)
                headers = {"Accept": "application/json", "Origin": self._origin, "Referer": self._miniapp_url}
                if self.config.get("useragent"):
                    headers["User-Agent"] = str(self.config["useragent"])
                proxy = self.request_proxy()
                async with AsyncSession(
                    proxy=proxy,
                    curl_options={CurlOpt.PROXY: ""} if proxy is None else {},
                    impersonate="edge",
                    allow_redirects=False,
                    timeout=float(self.timeout),
                    headers=headers,
                ) as session:
                    status, message = await self.run_api_flow(session, init_data, self._miniapp_url)
                    message = self.redact_message(message)
        except asyncio.CancelledError:
            self.ctx.finish(RunStatus.CANCELLED, "签到已取消")
            raise
        except TimeoutError:
            self.log.warning("签到超过总超时时间, 已停止当前请求.")
            return self.ctx.finish(RunStatus.FAIL, "签到超时")
        except RPCError as error:
            self.log.warning(f"无法打开 Telegram MINIAPP: {error.__class__.__name__}.")
            return self.ctx.finish(RunStatus.FAIL, "Telegram MINIAPP 授权失败")
        except (RequestsError, OSError) as error:
            self.log.warning(f"无法连接 MINIAPP 接口: {error.__class__.__name__}.")
            return self.ctx.finish(RunStatus.FAIL, "网络错误")
        except RuntimeError as error:
            message = self.redact_message(str(error))
            self.log.warning(f"签到失败: {message}")
            return self.ctx.finish(RunStatus.FAIL, message)
        finally:
            self._secrets.clear()
        if status == RunStatus.SUCCESS:
            self.log.info(f"[yellow]签到成功[/]: {truncate_str(message, 80)}")
        elif status == RunStatus.NONEED:
            self.log.info(f"{message}.")
        else:
            self.log.warning(f"签到失败: {truncate_str(message, 80)}")
        return self.ctx.finish(status, message)
