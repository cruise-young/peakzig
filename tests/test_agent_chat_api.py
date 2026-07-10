# -*- coding: utf-8 -*-
"""Agent chat history API regressions."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from peakzig.api.v1.endpoints.agent import ChatResponse
from peakzig.api.v1.endpoints import agent
from peakzig.api.app import create_app
from peakzig.core.config import Config
from peakzig.core.storage import DatabaseManager


def teardown_function() -> None:
    DatabaseManager.reset_instance()
    Config.reset_instance()


def test_chat_session_messages_api_does_not_expose_provider_trace(tmp_path: Path) -> None:
    DatabaseManager.reset_instance()
    Config.reset_instance()
    db = DatabaseManager(db_url=f"sqlite:///{tmp_path / 'trace.db'}")
    session_id = "api-trace-hidden"
    user_id = db.save_conversation_message(session_id, "user", "visible question")
    assistant_id = db.save_conversation_message(session_id, "assistant", "visible answer")
    db.save_agent_provider_turn(
        session_id=session_id,
        run_id="run-hidden",
        provider="deepseek",
        model="deepseek/deepseek-chat",
        anchor_user_message_id=user_id,
        anchor_assistant_message_id=assistant_id,
        messages=[
            {
                "role": "assistant",
                "content": "checking",
                "reasoning_content": "SECRET_REASONING",
                "tool_calls": [{"id": "call_1", "name": "echo", "arguments": {}}],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "SECRET_TOOL_RESULT"},
        ],
        contains_reasoning=True,
        contains_tool_calls=True,
        contains_thinking_blocks=False,
        must_roundtrip=True,
        estimated_tokens=10,
    )

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        client = TestClient(create_app(static_dir=tmp_path / "static"))
        response = client.get(f"/api/v1/agent/chat/sessions/{session_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["session_id"] == session_id
    assert [(msg["role"], msg["content"]) for msg in payload["messages"]] == [
        ("user", "visible question"),
        ("assistant", "visible answer"),
    ]
    assert "SECRET_REASONING" not in response.text
    assert "SECRET_TOOL_RESULT" not in response.text
    assert "tool_calls" not in response.text


def test_agent_chat_forwards_stock_context_to_executor(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="ok",
        error=None,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                client = TestClient(create_app(static_dir=tmp_path / "static"))
                response = client.post(
                    "/api/v1/agent/chat",
                    json={
                        "message": "如果不考虑 TTM 呢",
                        "session_id": "s1",
                        "context": {
                            "stock_code": "600519",
                            "stock_name": "匿名标的",
                        },
                    },
                )

    assert response.status_code == 200
    kwargs = executor.chat.call_args.kwargs
    assert kwargs["message"] == "如果不考虑 TTM 呢"
    assert kwargs["session_id"] == "s1"
    assert kwargs["context"]["stock_code"] == "600519"
    assert kwargs["context"]["stock_name"] == "匿名标的"


def test_agent_chat_does_not_push_to_feishu_without_explicit_opt_in(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="问股回答",
        error=None,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)
    start_notify = MagicMock()

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                with patch("peakzig.api.v1.endpoints.agent._start_chat_feishu_notification", start_notify):
                    client = TestClient(create_app(static_dir=tmp_path / "static"))
                    response = client.post(
                        "/api/v1/agent/chat",
                        json={
                            "message": "后台复核这只票",
                            "session_id": "s1",
                            "context": {
                                "stock_code": "600519",
                                "stock_name": "匿名标的",
                            },
                        },
                    )

    assert response.status_code == 200
    start_notify.assert_called_once()
    assert start_notify.call_args.kwargs["request"].notify_feishu is False


def test_agent_chat_pushes_successful_response_to_feishu_when_opted_in(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="问股回答",
        error=None,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)
    start_notify = MagicMock()

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                with patch("peakzig.api.v1.endpoints.agent._start_chat_feishu_notification", start_notify):
                    client = TestClient(create_app(static_dir=tmp_path / "static"))
                    response = client.post(
                        "/api/v1/agent/chat",
                        json={
                            "message": "这只票还能拿吗",
                            "session_id": "s1",
                            "context": {
                                "stock_code": "600519",
                                "stock_name": "匿名标的",
                            },
                            "notify_feishu": True,
                        },
                    )

    assert response.status_code == 200
    start_notify.assert_called_once()
    kwargs = start_notify.call_args.kwargs
    assert kwargs["config"] is config
    assert kwargs["session_id"] == "s1"
    assert kwargs["content"] == "问股回答"
    assert kwargs["success"] is True
    assert kwargs["request"].notify_feishu is True
    assert kwargs["request"].context["stock_code"] == "600519"


def test_agent_chat_stream_forwards_stock_context_to_executor(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="ok",
        error=None,
        total_steps=1,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                client = TestClient(create_app(static_dir=tmp_path / "static"))
                response = client.post(
                    "/api/v1/agent/chat/stream",
                    json={
                        "message": "如果不考虑 TTM 呢",
                        "session_id": "s1",
                        "context": {
                            "stock_code": "600519",
                            "stock_name": "匿名标的",
                        },
                    },
                )

    assert response.status_code == 200
    assert '"type": "done"' in response.text
    kwargs = executor.chat.call_args.kwargs
    assert kwargs["message"] == "如果不考虑 TTM 呢"
    assert kwargs["session_id"] == "s1"
    assert kwargs["context"]["stock_code"] == "600519"
    assert kwargs["context"]["stock_name"] == "匿名标的"


def test_agent_chat_stream_does_not_push_to_feishu_without_explicit_opt_in(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="流式问股回答",
        error=None,
        total_steps=1,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)
    start_notify = MagicMock()

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                with patch("peakzig.api.v1.endpoints.agent._start_chat_feishu_notification", start_notify):
                    client = TestClient(create_app(static_dir=tmp_path / "static"))
                    response = client.post(
                        "/api/v1/agent/chat/stream",
                        json={
                            "message": "后台复核这只票",
                            "session_id": "s1",
                            "context": {
                                "stock_code": "600519",
                                "stock_name": "匿名标的",
                            },
                        },
                    )

    assert response.status_code == 200
    assert '"type": "done"' in response.text
    start_notify.assert_called_once()
    assert start_notify.call_args.kwargs["request"].notify_feishu is False


def test_agent_chat_stream_pushes_successful_response_to_feishu_when_opted_in(tmp_path: Path) -> None:
    executor = MagicMock()
    executor.chat.return_value = SimpleNamespace(
        success=True,
        content="流式问股回答",
        error=None,
        total_steps=1,
    )
    config = SimpleNamespace(is_agent_available=lambda: True)
    start_notify = MagicMock()

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch("peakzig.api.v1.endpoints.agent._build_executor", return_value=executor):
                with patch("peakzig.api.v1.endpoints.agent._start_chat_feishu_notification", start_notify):
                    client = TestClient(create_app(static_dir=tmp_path / "static"))
                    response = client.post(
                        "/api/v1/agent/chat/stream",
                        json={
                            "message": "这只票还能拿吗",
                            "session_id": "s1",
                            "context": {
                                "stock_code": "600519",
                                "stock_name": "匿名标的",
                            },
                            "notifyFeishu": True,
                        },
                    )

    assert response.status_code == 200
    assert '"type": "done"' in response.text
    start_notify.assert_called_once()
    kwargs = start_notify.call_args.kwargs
    assert kwargs["config"] is config
    assert kwargs["session_id"] == "s1"
    assert kwargs["content"] == "流式问股回答"
    assert kwargs["success"] is True
    assert kwargs["request"].notify_feishu is True
    assert kwargs["request"].context["stock_name"] == "匿名标的"


def test_agent_chat_uses_local_generation_fallback_when_agent_unavailable(tmp_path: Path) -> None:
    config = SimpleNamespace(is_agent_available=lambda: False, generation_backend="codex_cli")

    def fake_local_generation(config_arg, request_arg, session_id_arg):
        assert config_arg is config
        assert request_arg.context["stock_code"] == "600519"
        assert session_id_arg == "s1"
        return ChatResponse(success=True, content="本地问股回答", session_id=session_id_arg)

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch(
                "peakzig.api.v1.endpoints.agent._run_local_generation_chat_sync",
                side_effect=fake_local_generation,
            ):
                client = TestClient(create_app(static_dir=tmp_path / "static"))
                response = client.post(
                    "/api/v1/agent/chat",
                    json={
                        "message": "这只票还能拿吗",
                        "session_id": "s1",
                        "context": {
                            "stock_code": "600519",
                            "stock_name": "匿名标的",
                        },
                    },
                )

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["content"] == "本地问股回答"
    assert payload["session_id"] == "s1"


def test_agent_chat_stream_uses_local_generation_fallback_when_agent_unavailable(
    tmp_path: Path,
) -> None:
    config = SimpleNamespace(is_agent_available=lambda: False, generation_backend="codex_cli")

    def fake_local_generation(config_arg, request_arg, session_id_arg):
        assert config_arg is config
        assert request_arg.context["stock_code"] == "600519"
        assert session_id_arg == "s1"
        return ChatResponse(success=True, content="本地问股回答", session_id=session_id_arg)

    with patch("peakzig.api.middlewares.auth.is_auth_enabled", return_value=False):
        with patch("peakzig.api.v1.endpoints.agent.get_config", return_value=config):
            with patch(
                "peakzig.api.v1.endpoints.agent._run_local_generation_chat_sync",
                side_effect=fake_local_generation,
            ):
                client = TestClient(create_app(static_dir=tmp_path / "static"))
                response = client.post(
                    "/api/v1/agent/chat/stream",
                    json={
                        "message": "这只票还能拿吗",
                        "session_id": "s1",
                        "context": {
                            "stock_code": "600519",
                            "stock_name": "匿名标的",
                        },
                    },
                )

    assert response.status_code == 200
    assert '"type": "thinking"' in response.text
    assert '"type": "generating"' in response.text
    assert '"type": "done"' in response.text
    assert "本地问股回答" in response.text


def test_chat_feishu_notification_formats_stock_question_and_answer() -> None:
    config = SimpleNamespace(feishu_webhook_url="https://example.invalid/hook")
    notifier = MagicMock()
    notifier.send_to_feishu.return_value = True
    request = agent.ChatRequest(
        message="这只票还能拿吗",
        session_id="s1",
        skills=["趋势质量"],
        context={
            "stock_code": "600519",
            "stock_name": "匿名标的",
        },
    )

    with patch("peakzig.core.notification.NotificationService", return_value=notifier):
        sent = agent._push_chat_result_to_feishu(
            config=config,
            request=request,
            session_id="s1",
            content="可以继续观察，止损线放在关键均线下方。",
        )

    assert sent is True
    notifier.send_to_feishu.assert_called_once()
    content = notifier.send_to_feishu.call_args.args[0]
    assert "plutus 问股结果" in content
    assert "匿名标的 / 600519" in content
    assert "这只票还能拿吗" in content
    assert "可以继续观察" in content


def test_start_chat_feishu_notification_requires_explicit_opt_in() -> None:
    config = SimpleNamespace(feishu_webhook_url="https://example.invalid/hook")
    request = agent.ChatRequest(
        message="后台复核这只票",
        session_id="s1",
        context={
            "stock_code": "600519",
            "stock_name": "匿名标的",
        },
    )

    with patch("peakzig.api.v1.endpoints.agent.threading.Thread") as thread_mock:
        agent._start_chat_feishu_notification(
            config=config,
            request=request,
            session_id="s1",
            content="后台回答",
            success=True,
        )

    thread_mock.assert_not_called()


def test_start_chat_feishu_notification_allows_user_opt_in() -> None:
    config = SimpleNamespace(feishu_webhook_url="https://example.invalid/hook")
    request = agent.ChatRequest(
        message="这只票还能拿吗",
        session_id="s1",
        notify_feishu=True,
        context={
            "stock_code": "600519",
            "stock_name": "匿名标的",
        },
    )
    thread_instance = MagicMock()

    with (
        patch("peakzig.api.v1.endpoints.agent.is_feishu_static_configured", return_value=True),
        patch("peakzig.api.v1.endpoints.agent.threading.Thread", return_value=thread_instance) as thread_mock,
    ):
        agent._start_chat_feishu_notification(
            config=config,
            request=request,
            session_id="s1",
            content="用户回答",
            success=True,
        )

    thread_mock.assert_called_once()
    thread_instance.start.assert_called_once()
