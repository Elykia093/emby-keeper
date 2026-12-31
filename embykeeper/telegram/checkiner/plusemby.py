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
from embykeeper.turnstile import TurnstileService
from embykeeper.utils import get_proxy_str, truncate_str

from .. import get_telegram_proxy_str
from ._base import BaseBotCheckin

__ignore__ = True

ACCESS_BLOCKED_MESSAGE = "站点安全验证拦截"


def extract_message(payload: Any, fallback: str = "") -> str:
    if not isinstance(payload, dict):
        return fallback
    for key in ("message", "msg", "detail", "error"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return fallback


def verification_required(settings: Any, action: str) -> bool:
    if not isinstance(settings, dict):
        return False
    action_settings = settings.get(action)
    if not isinstance(action_settings, dict):
        return False
    return bool(action_settings.get("type") and action_settings["type"] != "none")


def verification_site_key(settings: Any, action: str) -> str:
    if not isinstance(settings, dict) or not isinstance(settings.get(action), dict):
        return ""
    key = settings[action].get("siteKey")
    return key.strip() if isinstance(key, str) else ""


def classify_status_response(status_code: int, payload: Any) -> tuple[RunStatus, str]:
    if status_code == 401:
        return RunStatus.FAIL, "登录已失效"
    if status_code == 403:
        return RunStatus.FAIL, ACCESS_BLOCKED_MESSAGE
    if not 200 <= status_code < 300 or not isinstance(payload, dict) or payload.get("success") is not True:
        return RunStatus.FAIL, extract_message(payload, "获取签到状态失败")
    if payload.get("hasCheckedInToday") is True:
        return RunStatus.NONEED, "签到前查询确认今日已签到, 跳过提交"
    if payload.get("hasCheckedInToday") is False:
        return RunStatus.RUNNING, "尚未签到"
    return RunStatus.FAIL, extract_message(payload, "签到状态响应异常")


def classify_checkin_response(status_code: int, payload: Any) -> tuple[RunStatus, str]:
    if status_code == 401:
        return RunStatus.FAIL, "登录已失效"
    if status_code == 403:
        return RunStatus.FAIL, ACCESS_BLOCKED_MESSAGE
    if not isinstance(payload, dict):
        return RunStatus.FAIL, "签到失败"
    if 200 <= status_code < 300 and payload.get("success") is True:
        amount, currency = payload.get("amount"), payload.get("currencyUnit")
        if type(amount) in (int, float) and isinstance(currency, str) and currency:
            return RunStatus.SUCCESS, f"+{amount} {currency}"
        return RunStatus.SUCCESS, extract_message(payload, "签到成功")
    if (
        (200 <= status_code < 300 or status_code in {400, 409})
        and payload.get("success") is False
        and (payload.get("hasCheckedIn") is True or payload.get("hasCheckedInToday") is True)
    ):
        return RunStatus.NONEED, "提交时站点确认今日已签到"
    return RunStatus.FAIL, extract_message(payload, "签到失败")


class PlusembyCheckin(BaseBotCheckin):
    name = "結束バンド"
    bot_username = "Bocchi_the_Roc_bot"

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
        self._base_url = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
        self._miniapp_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))
        return init_data[0]

    def api_url(self, path: str) -> str:
        return urljoin(f"{self._base_url}/", path.lstrip("/"))

    def client_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Origin": self._base_url,
            "Referer": self._miniapp_url,
        }
        if self.config.get("useragent"):
            headers["User-Agent"] = str(self.config["useragent"])
        return headers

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

    async def request_json(self, session: AsyncSession, method: str, path: str, **kwargs) -> tuple[int, Any]:
        response = await session.request(method, self.api_url(path), **kwargs)
        try:
            payload = response.json()
        except ValueError:
            payload = {"message": "MINIAPP 返回非 JSON 响应"}
        if isinstance(payload, dict):
            for key in ("token", "access_token"):
                if isinstance(payload.get(key), str) and payload[key]:
                    self._secrets.append(payload[key])
            for key in ("message", "msg", "detail", "error"):
                if isinstance(payload.get(key), str):
                    payload[key] = self.redact_message(payload[key])
        return response.status_code, payload

    async def get_verification_settings(self, session: AsyncSession) -> dict:
        status, payload = await self.request_json(session, "GET", "/api/settings/verification/public")
        if status == 403:
            raise RuntimeError(ACCESS_BLOCKED_MESSAGE)
        if not 200 <= status < 300 or not isinstance(payload, dict):
            raise RuntimeError("无法读取签到验证配置")
        if payload.get("success") is False:
            raise RuntimeError("无法读取签到验证配置")
        action = payload.get("checkin")
        if (
            not isinstance(action, dict)
            or not isinstance(action.get("type"), str)
            or not action["type"].strip()
        ):
            raise RuntimeError("签到验证配置响应异常")
        return payload

    def _turnstile_service(self) -> TurnstileService:
        from embykeeper.config import config as global_config

        settings = getattr(global_config, "turnstile", None)
        return TurnstileService(
            yescaptcha_key=(getattr(settings, "yescaptcha_key", None) or "") if settings else ""
        )

    async def resolve_verification_token(self, settings: dict, action: str) -> str:
        if not verification_required(settings, action):
            return ""
        if settings[action]["type"] != "cloudflare_turnstile_v2":
            self.log.warning("该站点的签到验证类型暂不支持.")
            return ""
        site_key = verification_site_key(settings, action)
        if not site_key:
            self.log.warning("站点要求 Turnstile 验证但未提供 siteKey.")
            return ""
        self.log.info("正在完成签到所需的 Turnstile 验证.")
        try:
            service = self._turnstile_service()
        except RuntimeError:
            self.log.warning("无法初始化 YesCaptcha, 请检查 [turnstile].yescaptcha_key 或 YESCAPTCHA_KEY.")
            return ""
        try:
            token = await service.solve_turnstile_async(
                self._miniapp_url, site_key, timeout=min(float(self.timeout), 120.0)
            )
        except Exception as error:
            self.log.warning(f"Turnstile 求解失败: {error.__class__.__name__}.")
            return ""
        if not isinstance(token, str) or not token.strip():
            return ""
        self._secrets.append(token.strip())
        return token.strip()

    async def run_api_flow(self, session: AsyncSession, init_data: str) -> tuple[RunStatus, str]:
        page = await session.request("GET", self._miniapp_url, headers={"Accept": "text/html"})
        if page.status_code == 403 or "cf-chl-" in page.text.lower() or "just a moment" in page.text.lower():
            return RunStatus.FAIL, ACCESS_BLOCKED_MESSAGE
        if not 200 <= page.status_code < 300:
            return RunStatus.FAIL, "无法打开 MINIAPP 页面"
        self.log.info("正在使用 Telegram MINIAPP 授权登录.")
        status_code, payload = await self.request_json(
            session,
            "POST",
            "/api/telegram-miniapp/auth",
            json={"telegramId": self.client.me.id, "initData": init_data},
        )
        if status_code == 403:
            return RunStatus.FAIL, ACCESS_BLOCKED_MESSAGE
        user = payload.get("user") if isinstance(payload, dict) else None
        if (
            not 200 <= status_code < 300
            or not isinstance(payload, dict)
            or payload.get("success") is not True
            or not isinstance(user, dict)
        ):
            return RunStatus.FAIL, extract_message(payload, "MINIAPP 登录失败, 请先在机器人中绑定账号")
        if str(user.get("telegramId")) != str(self.client.me.id):
            return RunStatus.FAIL, "MINIAPP 绑定账号与当前 Telegram 用户不一致"
        headers = {"X-Telegram-Init-Data": init_data}
        self.log.info("正在查询今日签到状态.")
        status_code, payload = await self.request_json(
            session, "GET", "/api/telegram-miniapp/checkin/status", headers=headers
        )
        status, message = classify_status_response(status_code, payload)
        if status != RunStatus.RUNNING:
            return status, message
        settings = await self.get_verification_settings(session)
        token = await self.resolve_verification_token(settings, "checkin")
        if verification_required(settings, "checkin") and not token:
            return RunStatus.FAIL, "无法完成签到所需的验证"
        self.log.info("今日尚未签到, 正在提交签到.")
        status_code, payload = await self.request_json(
            session,
            "POST",
            "/api/telegram-miniapp/checkin",
            headers=headers,
            json={"verificationToken": token} if token else {},
        )
        status, message = classify_checkin_response(status_code, payload)
        if status not in (RunStatus.SUCCESS, RunStatus.NONEED):
            return status, message
        self.log.info("正在复核签到结果.")
        status_code, payload = await self.request_json(
            session, "GET", "/api/telegram-miniapp/checkin/status", headers=headers
        )
        verified, detail = classify_status_response(status_code, payload)
        if verified != RunStatus.NONEED:
            return RunStatus.FAIL, f"签到提交后未能确认今日已签到: {detail}"
        return status, message

    async def start(self):
        self.ctx.start(RunStatus.INITIALIZING)
        self.ctx.status = RunStatus.RUNNING
        self._secrets = []
        self.log.info("开始結束バンド签到, 正在打开 Telegram MINIAPP.")
        try:
            async with asyncio.timeout(float(self.timeout)):
                if type(getattr(self.client.me, "id", None)) is not int or self.client.me.id <= 0:
                    raise RuntimeError("无法取得当前 Telegram 用户身份")
                init_data = await self.open_mini_app()
                self._secrets.append(init_data)
                proxy = self.request_proxy()
                async with AsyncSession(
                    proxy=proxy,
                    curl_options={CurlOpt.PROXY: ""} if proxy is None else {},
                    impersonate="edge",
                    allow_redirects=False,
                    timeout=float(self.timeout),
                    headers=self.client_headers(),
                ) as session:
                    status, message = await self.run_api_flow(session, init_data)
                    message = self.redact_message(message)
        except asyncio.CancelledError:
            self.ctx.finish(RunStatus.CANCELLED, "签到已取消")
            raise
        except TimeoutError:
            self.log.warning("签到超过总超时时间, 已停止当前请求和验证码求解.")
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
