import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import quote, urlsplit

from pyrogram.raw.types import InputPeerUser, InputUser, WebViewResultUrl

import pytest
from curl_cffi import CurlOpt

from embykeeper.runinfo import RunContext, RunStatus
from embykeeper.schema import Config
from embykeeper.telegram.checkin_main import CheckinerManager
from embykeeper.telegram.checkiner import plusemby


@pytest.mark.parametrize(
    "status_code,payload,expected",
    [
        pytest.param(
            200, {"success": True, "hasCheckedInToday": True}, RunStatus.NONEED, id="already-checked-in"
        ),
        pytest.param(
            200, {"success": True, "hasCheckedInToday": False}, RunStatus.RUNNING, id="not-checked-in"
        ),
        pytest.param(
            200, {"success": False, "hasCheckedInToday": True}, RunStatus.FAIL, id="explicit-failure"
        ),
        pytest.param(
            199, {"success": True, "hasCheckedInToday": True}, RunStatus.FAIL, id="informational-response"
        ),
        pytest.param(
            300, {"success": True, "hasCheckedInToday": False}, RunStatus.FAIL, id="redirect-response"
        ),
        pytest.param(401, {"success": True, "hasCheckedInToday": True}, RunStatus.FAIL, id="unauthorized"),
        pytest.param(403, {"success": True, "hasCheckedInToday": True}, RunStatus.FAIL, id="access-blocked"),
        pytest.param(500, {"success": True, "hasCheckedInToday": True}, RunStatus.FAIL, id="server-error"),
        pytest.param(
            200, {"success": True, "hasCheckedInToday": 1}, RunStatus.FAIL, id="integer-is-not-true"
        ),
        pytest.param(
            200, {"success": True, "hasCheckedInToday": 0}, RunStatus.FAIL, id="integer-is-not-false"
        ),
        pytest.param(
            200, {"success": True, "hasCheckedInToday": "true"}, RunStatus.FAIL, id="string-is-not-boolean"
        ),
        pytest.param(200, {"checkedIn": True}, RunStatus.FAIL, id="unknown-field"),
        pytest.param(200, {}, RunStatus.FAIL, id="empty-object"),
        pytest.param(200, None, RunStatus.FAIL, id="null-response"),
        pytest.param(200, [], RunStatus.FAIL, id="array-response"),
    ],
)
def test_status_response_requires_explicit_boolean_on_successful_http(status_code, payload, expected):
    status, _ = plusemby.classify_status_response(status_code, payload)

    assert status == expected


@pytest.mark.parametrize(
    "status_code,payload,expected",
    [
        pytest.param(200, {"success": True, "hasCheckedIn": True}, RunStatus.SUCCESS, id="newly-completed"),
        pytest.param(299, {"success": True}, RunStatus.SUCCESS, id="successful-http-upper-bound"),
        pytest.param(200, {"success": False, "hasCheckedIn": True}, RunStatus.NONEED, id="already-completed"),
        pytest.param(200, {"hasCheckedIn": True}, RunStatus.FAIL, id="missing-success-duplicate"),
        pytest.param(
            400, {"success": False, "hasCheckedIn": True}, RunStatus.NONEED, id="bad-request-duplicate"
        ),
        pytest.param(
            409, {"success": False, "hasCheckedIn": True}, RunStatus.NONEED, id="conflict-duplicate"
        ),
        pytest.param(
            400, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="bad-request-success-conflict"
        ),
        pytest.param(
            409, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="conflict-success-conflict"
        ),
        pytest.param(401, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="unauthorized"),
        pytest.param(403, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="access-blocked"),
        pytest.param(404, {"hasCheckedIn": True}, RunStatus.FAIL, id="missing-endpoint"),
        pytest.param(429, {"hasCheckedIn": True}, RunStatus.FAIL, id="rate-limited"),
        pytest.param(500, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="server-error"),
        pytest.param(
            199, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="informational-response"
        ),
        pytest.param(300, {"success": True, "hasCheckedIn": True}, RunStatus.FAIL, id="redirect-response"),
        pytest.param(409, {"message": "发生冲突"}, RunStatus.FAIL, id="unknown-conflict"),
        pytest.param(409, {"message": "今日已签到"}, RunStatus.FAIL, id="message-without-status-evidence"),
        pytest.param(200, {"success": 1}, RunStatus.FAIL, id="integer-is-not-success"),
        pytest.param(200, {"success": "true"}, RunStatus.FAIL, id="string-is-not-success"),
        pytest.param(200, {"hasCheckedIn": 1}, RunStatus.FAIL, id="integer-is-not-duplicate"),
        pytest.param(200, {"amount": 2, "currencyUnit": "积分"}, RunStatus.FAIL, id="reward-without-success"),
        pytest.param(200, {"checkedIn": True}, RunStatus.FAIL, id="unknown-field"),
        pytest.param(200, {}, RunStatus.FAIL, id="empty-object"),
        pytest.param(200, None, RunStatus.FAIL, id="null-response"),
        pytest.param(200, [], RunStatus.FAIL, id="array-response"),
    ],
)
def test_checkin_response_distinguishes_success_duplicate_and_failure(status_code, payload, expected):
    status, _ = plusemby.classify_checkin_response(status_code, payload)

    assert status == expected


@pytest.mark.parametrize(
    "payload,expected_message",
    [
        ({"success": True, "hasCheckedIn": True, "amount": 0, "currencyUnit": "积分"}, "+0 积分"),
        ({"success": True, "message": "签到完成"}, "签到完成"),
        ({"success": True}, "签到成功"),
    ],
)
def test_success_keeps_reward_and_message_details(payload, expected_message):
    assert plusemby.classify_checkin_response(200, payload) == (RunStatus.SUCCESS, expected_message)


@pytest.mark.parametrize("classify", [plusemby.classify_status_response, plusemby.classify_checkin_response])
@pytest.mark.parametrize(
    "status_code,expected_message",
    [(401, "登录已失效"), (403, plusemby.ACCESS_BLOCKED_MESSAGE), (500, "接口暂时不可用")],
)
def test_failures_keep_authentication_and_server_messages(classify, status_code, expected_message):
    assert classify(status_code, {"message": "接口暂时不可用"}) == (RunStatus.FAIL, expected_message)


class FakeResponse:
    def __init__(self, status_code, payload=None, *, text=None):
        self.status_code = status_code
        self.payload = payload
        self.text = text if text is not None else str(payload)

    def json(self):
        if self.payload is None and self.text is not None:
            raise ValueError("invalid JSON")
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.entered = False
        self.exited = False
        self.options = None

    async def __aenter__(self):
        self.entered = True
        return self

    async def __aexit__(self, exc_type, exc, traceback):
        self.exited = True
        return False

    async def request(self, method, url, **kwargs):
        self.requests.append((method, url, kwargs))
        assert self.responses, "签到流程发出了多余请求"
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        if callable(response):
            return await response()
        return response


INIT_DATA = "fake-signed-webapp-data"
APP_URL = "https://miniapp.example/telegram-miniapp"
WEBVIEW_URL = f"{APP_URL}#tgWebAppData={quote(INIT_DATA, safe='')}&tgWebAppVersion=8.0"
NO_VERIFICATION = {"checkin": {"type": "none", "enabled": False}}


def page():
    return FakeResponse(200, text="<html>MINIAPP</html>")


def auth(**kwargs):
    return FakeResponse(200, {"success": True, "user": {"telegramId": 42}, **kwargs})


def state(checked):
    return FakeResponse(200, {"success": True, "hasCheckedInToday": checked})


def settings(value=None):
    return FakeResponse(200, NO_VERIFICATION if value is None else value)


def submitted(**kwargs):
    return FakeResponse(200, {"success": True, "amount": 1.37, "currencyUnit": "STARRY", **kwargs})


@pytest.fixture
def build_checkin(monkeypatch):
    contexts = []
    monkeypatch.setattr(RunContext, "save", lambda self: None)
    monkeypatch.setattr(plusemby, "get_telegram_proxy_str", lambda curl=False: "socks5://proxy.example:7890")

    def build(responses, *, config=None, url=WEBVIEW_URL, timeout=5, solver=None):
        session = FakeSession(responses)

        def factory(**options):
            session.options = options
            return session

        monkeypatch.setattr(plusemby, "AsyncSession", factory)
        ctx = RunContext.prepare(description="Plusemby MINIAPP 测试")
        contexts.append(ctx)
        client = SimpleNamespace(
            me=SimpleNamespace(id=42, full_name="Test User"),
            resolve_peer=AsyncMock(return_value=InputPeerUser(user_id=99, access_hash=123)),
            invoke=AsyncMock(return_value=WebViewResultUrl(url=url)),
            send_message=AsyncMock(),
            stop_handlers=[],
        )
        legacy = {
            "url": "https://old-website.example",
            "username": "legacy-user",
            "password": "legacy-private-password",
            "access_token": "legacy-private-token",
            "checkin_verification_token": "legacy-captcha-token",
        }
        checkin = plusemby.PlusembyCheckin(
            client, context=ctx, timeout=timeout, config={**legacy, **(config or {})}
        )
        if solver is not None:
            checkin._turnstile_service = lambda: solver
        return checkin, session

    yield build
    for ctx in contexts:
        if not ctx._finished.is_set():
            ctx.finish(RunStatus.CANCELLED)


@pytest.fixture
def run_checkin(build_checkin):
    def run(responses, **kwargs):
        checkin, session = build_checkin(responses, **kwargs)
        assert asyncio.run(checkin.start()) is checkin.ctx
        assert checkin.ctx._finished.is_set()
        assert checkin.ctx.start_time is not None
        assert checkin.ctx.end_time is not None
        assert not session.responses
        if session.entered:
            assert session.exited
        assert not checkin._secrets
        return checkin, session

    return run


def paths(session):
    return [(method, urlsplit(url).path) for method, url, _ in session.requests]


def test_miniapp_checkin_success_is_verified_and_counted(run_checkin):
    checkin, session = run_checkin([page(), auth(), state(False), settings(), submitted(), state(True)])
    assert checkin.ctx.status == RunStatus.SUCCESS
    assert checkin.ctx.status_info == "+1.37 STARRY"
    assert paths(session) == [
        ("GET", "/telegram-miniapp"),
        ("POST", "/api/telegram-miniapp/auth"),
        ("GET", "/api/telegram-miniapp/checkin/status"),
        ("GET", "/api/settings/verification/public"),
        ("POST", "/api/telegram-miniapp/checkin"),
        ("GET", "/api/telegram-miniapp/checkin/status"),
    ]
    assert session.requests[4][2]["json"] == {}
    progress = [entry.message for entry in checkin.ctx.log]
    assert any("正在打开 Telegram MINIAPP" in message for message in progress)
    assert any("正在查询今日签到状态" in message for message in progress)
    assert any("正在复核签到结果" in message for message in progress)
    messages = []
    log = SimpleNamespace(info=messages.append, error=messages.append)
    log.bind = lambda **kwargs: log
    CheckinerManager._log_batch_summary({"plusemby": (checkin, checkin.ctx)}, log)
    assert messages == ["签到成功 (共1个, 1成功)."]


def test_main_app_uses_current_account_and_ignores_website_credentials(run_checkin):
    checkin, session = run_checkin([page(), auth(token="fake-miniapp-jwt"), state(True)])
    assert checkin.ctx.status == RunStatus.NONEED
    checkin.client.resolve_peer.assert_awaited_once_with("Bocchi_the_Roc_bot")
    request = checkin.client.invoke.await_args.args[0]
    assert request.platform == "web"
    assert isinstance(request.peer, InputPeerUser)
    assert isinstance(request.bot, InputUser)
    assert request.peer.user_id == request.bot.user_id == 99
    assert session.requests[1][2]["json"] == {"telegramId": 42, "initData": INIT_DATA}
    assert session.options["allow_redirects"] is False
    assert session.options["proxy"] == "socks5://proxy.example:7890"
    assert session.options["headers"]["Origin"] == "https://miniapp.example"
    assert session.options["headers"]["Referer"] == APP_URL
    assert "Authorization" not in session.options["headers"]
    assert session.requests[2][2]["headers"] == {"X-Telegram-Init-Data": INIT_DATA}
    checkin.client.send_message.assert_not_awaited()
    text = "\n".join(entry.message for entry in checkin.ctx.log)
    assert "legacy-private-password" not in text
    assert "legacy-private-token" not in text
    assert INIT_DATA not in text
    assert "fake-miniapp-jwt" not in text


def test_already_complete_skips_solver_and_submission(run_checkin):
    checkin, session = run_checkin([page(), auth(), state(True)])
    assert checkin.ctx.status == RunStatus.NONEED
    assert "签到前查询确认" in checkin.ctx.status_info
    assert len(session.requests) == 3


def test_miniapp_runs_without_any_site_login_configuration(build_checkin):
    checkin, session = build_checkin([page(), auth(), state(True)])
    checkin.config = {}
    assert asyncio.run(checkin.start()) is checkin.ctx
    assert checkin.ctx.status == RunStatus.NONEED
    assert session.exited
    assert session.requests[1][2]["json"] == {"telegramId": 42, "initData": INIT_DATA}
    assert checkin.config == {}


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(409, {"success": False, "hasCheckedIn": True}),
        FakeResponse(200, {"success": False, "hasCheckedInToday": True}),
    ],
)
def test_explicit_duplicate_requires_rechecking_without_another_post(run_checkin, response):
    checkin, session = run_checkin([page(), auth(), state(False), settings(), response, state(True)])
    assert checkin.ctx.status == RunStatus.NONEED
    assert "提交时" in checkin.ctx.status_info
    assert paths(session).count(("POST", "/api/telegram-miniapp/checkin")) == 1


@pytest.mark.parametrize(
    "response",
    [
        state(False),
        FakeResponse(200, {"hasCheckedInToday": True}),
        FakeResponse(401, {"message": "授权已失效"}),
    ],
)
def test_submission_success_without_confirmed_status_fails(run_checkin, response):
    checkin, session = run_checkin([page(), auth(), state(False), settings(), submitted(), response])
    assert checkin.ctx.status == RunStatus.FAIL
    assert "未能确认" in checkin.ctx.status_info
    assert paths(session).count(("POST", "/api/telegram-miniapp/checkin")) == 1


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(200, {"success": False, "message": "账号未绑定"}),
        FakeResponse(200, {"success": True, "user": {"telegramId": 43}}),
        FakeResponse(200, {"success": 1, "user": {"telegramId": 42}}),
        FakeResponse(200, {"success": True, "user": None}),
        FakeResponse(401, {"message": "授权已失效"}),
        FakeResponse(403, {"message": "访问已被拦截"}),
        FakeResponse(200, text="<html>private-token</html>"),
    ],
)
def test_invalid_authentication_stops_without_checkin(run_checkin, response):
    checkin, session = run_checkin([page(), response])
    assert checkin.ctx.status == RunStatus.FAIL
    assert len(session.requests) == 2


@pytest.mark.parametrize(
    "url",
    [
        APP_URL,
        f"{APP_URL}#tgWebAppData=",
        f"{APP_URL}?tgWebAppData=one#tgWebAppData=two",
        f"{APP_URL}#tgWebAppData=one&tgWebAppData=two",
        "http://miniapp.example/#tgWebAppData=fake",
        "https://user:private@miniapp.example/#tgWebAppData=fake",
        "https://miniapp.example:bad/#tgWebAppData=fake",
        "file:///tmp/app#tgWebAppData=fake",
    ],
)
def test_invalid_application_data_never_reaches_http(run_checkin, url):
    checkin, session = run_checkin([], url=url)
    assert checkin.ctx.status == RunStatus.FAIL
    assert not session.entered
    assert not session.requests


def test_webapp_data_can_be_in_query_without_leaking_into_referer(run_checkin):
    url = f"{APP_URL}?tgWebAppData={quote(INIT_DATA, safe='')}&tgWebAppPlatform=web"
    checkin, session = run_checkin([page(), auth(), state(True)], url=url)
    assert checkin.ctx.status == RunStatus.NONEED
    assert session.requests[0][1] == APP_URL
    assert session.options["headers"]["Referer"] == APP_URL


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(403, text="访问已被拦截"),
        FakeResponse(200, text="<title>Just a moment...</title>"),
        FakeResponse(200, text="<script>cf-chl-test</script>"),
        FakeResponse(302, text="redirect"),
    ],
)
def test_application_security_barrier_stops_before_sending_auth(run_checkin, response):
    checkin, session = run_checkin([response])
    assert checkin.ctx.status == RunStatus.FAIL
    assert paths(session) == [("GET", "/telegram-miniapp")]


def test_turnstile_uses_app_url_and_token_even_when_enabled_is_false(run_checkin):
    solver = Mock(solve_turnstile_async=AsyncMock(return_value="fake-turnstile-token"))
    config = {"checkin": {"type": "cloudflare_turnstile_v2", "enabled": False, "siteKey": "fake-site-key"}}
    checkin, session = run_checkin(
        [page(), auth(), state(False), settings(config), submitted(), state(True)], solver=solver
    )
    assert checkin.ctx.status == RunStatus.SUCCESS
    solver.solve_turnstile_async.assert_awaited_once_with(APP_URL, "fake-site-key", timeout=5.0)
    assert session.requests[4][2]["json"] == {"verificationToken": "fake-turnstile-token"}
    assert "fake-turnstile-token" not in "\n".join(entry.message for entry in checkin.ctx.log)


@pytest.mark.parametrize(
    "value",
    [
        {},
        {"success": False, "message": "配置读取失败"},
        {"success": False, "checkin": {"type": "none", "enabled": False}},
        {"checkin": None},
        {"checkin": {}},
        {"checkin": {"type": ""}},
        {"checkin": {"type": 1}},
    ],
)
def test_invalid_verification_configuration_does_not_submit(run_checkin, value):
    checkin, session = run_checkin([page(), auth(), state(False), settings(value)])
    assert checkin.ctx.status == RunStatus.FAIL
    assert paths(session)[-1] == ("GET", "/api/settings/verification/public")


@pytest.mark.parametrize(
    "value",
    [
        {"checkin": {"type": "cloudflare_turnstile_v2", "enabled": True}},
        {"checkin": {"type": "google_recaptcha_v3", "enabled": True, "siteKey": "fake-site-key"}},
    ],
)
def test_unsupported_or_missing_site_key_does_not_submit(run_checkin, value):
    solver = Mock(solve_turnstile_async=AsyncMock(return_value="fake-token"))
    checkin, session = run_checkin([page(), auth(), state(False), settings(value)], solver=solver)
    assert checkin.ctx.status == RunStatus.FAIL
    solver.solve_turnstile_async.assert_not_awaited()
    assert len(session.requests) == 4


@pytest.mark.parametrize("result", ["", None, RuntimeError("fake-private-yescaptcha-key")])
def test_turnstile_failure_never_submits_or_leaks_key(run_checkin, result):
    solve = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
    solver = Mock(solve_turnstile_async=solve)
    config = {"checkin": {"type": "cloudflare_turnstile_v2", "siteKey": "fake-site-key"}}
    checkin, session = run_checkin([page(), auth(), state(False), settings(config)], solver=solver)
    assert checkin.ctx.status == RunStatus.FAIL
    assert len(session.requests) == 4
    assert "fake-private-yescaptcha-key" not in "\n".join(entry.message for entry in checkin.ctx.log)


@pytest.mark.parametrize("stage", ["status", "settings", "submit"])
@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(403, {"message": "访问已被拦截"}),
        FakeResponse(500, {"success": True, "message": "服务错误"}),
        FakeResponse(200, text="<html>private-server-body</html>"),
    ],
)
def test_http_failures_do_not_retry_or_continue(run_checkin, stage, response):
    responses = [page(), auth()]
    if stage != "status":
        responses.append(state(False))
    if stage == "submit":
        responses.append(settings())
    responses.append(response)
    checkin, session = run_checkin(responses)
    assert checkin.ctx.status == RunStatus.FAIL
    assert len(session.requests) == len(responses)
    assert paths(session).count(("POST", "/api/telegram-miniapp/checkin")) <= 1
    assert "private-server-body" not in "\n".join(entry.message for entry in checkin.ctx.log)


def test_unknown_conflict_is_not_classified_as_success(run_checkin):
    checkin, session = run_checkin(
        [page(), auth(), state(False), settings(), FakeResponse(409, {"message": "今日已签到"})]
    )
    assert checkin.ctx.status == RunStatus.FAIL
    assert len(session.requests) == 5


def test_backend_echoed_credentials_are_redacted(run_checkin):
    jwt = "fake-private-miniapp-jwt"
    echoed = f"{INIT_DATA} {quote(INIT_DATA, safe='')} {jwt}"
    checkin, _ = run_checkin([page(), FakeResponse(200, {"success": False, "message": echoed, "token": jwt})])
    assert checkin.ctx.status == RunStatus.FAIL
    text = checkin.ctx.status_info + "\n".join(entry.message for entry in checkin.ctx.log)
    assert INIT_DATA not in text
    assert jwt not in text
    assert "[REDACTED]" in text


def test_network_failure_closes_session_without_retry(run_checkin):
    checkin, session = run_checkin([page(), auth(), OSError("private-network-detail")])
    assert checkin.ctx.status == RunStatus.FAIL
    assert checkin.ctx.status_info == "网络错误"
    assert session.exited
    assert len(session.requests) == 3


def test_missing_yescaptcha_configuration_is_actionable_without_submission(build_checkin):
    config = {"checkin": {"type": "cloudflare_turnstile_v2", "siteKey": "fake-site-key"}}
    checkin, session = build_checkin([page(), auth(), state(False), settings(config)])
    checkin._turnstile_service = Mock(side_effect=RuntimeError("fake-private-yescaptcha-key"))
    assert asyncio.run(checkin.start()) is checkin.ctx
    assert checkin.ctx.status == RunStatus.FAIL
    assert session.exited
    assert len(session.requests) == 4
    text = "\n".join(entry.message for entry in checkin.ctx.log)
    assert "[turnstile].yescaptcha_key" in text
    assert "fake-private-yescaptcha-key" not in text


def test_cancelled_post_propagates_and_finishes_context(build_checkin):
    checkin, session = build_checkin([page(), auth(), state(False), settings(), asyncio.CancelledError()])
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(checkin.start())
    assert checkin.ctx.status == RunStatus.CANCELLED
    assert checkin.ctx._finished.is_set()
    assert session.exited
    assert paths(session).count(("POST", "/api/telegram-miniapp/checkin")) == 1
    assert not checkin._secrets


def test_total_timeout_includes_telegram_app_request(build_checkin):
    checkin, session = build_checkin([], timeout=0.01)

    async def delayed_app(request):
        await asyncio.sleep(1)

    checkin.client.invoke.side_effect = delayed_app
    assert asyncio.run(checkin.start()) is checkin.ctx
    assert checkin.ctx.status == RunStatus.FAIL
    assert checkin.ctx.status_info == "签到超时"
    assert not session.entered


def test_manager_stop_cancels_owned_task_and_closes_session(build_checkin):
    async def run():
        entered = asyncio.Event()

        async def blocked_status():
            entered.set()
            await asyncio.Event().wait()

        checkin, session = build_checkin([page(), auth(), blocked_status])
        task = asyncio.create_task(checkin._start())
        await entered.wait()
        await checkin.stop()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert checkin.ctx.status == RunStatus.CANCELLED
        assert session.exited
        assert checkin._task is None
        assert not checkin.client.stop_handlers
        assert not checkin._secrets

    asyncio.run(run())


def test_site_can_disable_inherited_proxy(run_checkin):
    _, session = run_checkin([page(), auth(), state(True)], config={"use_proxy": False})
    assert session.options["proxy"] is None
    assert session.options["curl_options"][CurlOpt.PROXY] == ""


def test_status_without_success_flag_cannot_complete():
    assert plusemby.classify_status_response(200, {"hasCheckedInToday": True})[0] == RunStatus.FAIL


def test_legacy_site_settings_remain_loadable_for_global_and_account_configs():
    legacy = {
        "url": "https://old.example",
        "username": "old-user",
        "password": "fake-password",
        "access_token": "fake-old-token",
    }
    cfg = Config.model_validate(
        {
            "checkiner": {"plusemby": legacy},
            "telegram": {"account": [{"phone": "+10000000000", "checkiner_config": {"plusemby": legacy}}]},
            "site": {"checkiner": ["+plusemby"]},
        }
    )
    assert cfg.checkiner.get_site_config("plusemby") == legacy
    assert cfg.telegram.account[0].checkiner_config.get_site_config("plusemby") == legacy
    assert cfg.site.checkiner == ["+plusemby"]
