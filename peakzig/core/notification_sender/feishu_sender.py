# -*- coding: utf-8 -*-
"""
飞书 发送提醒服务

职责：
1. 通过 webhook 发送飞书消息
2. 通过飞书应用机器人（App Bot）发送消息（lark-oapi SDK）
"""
import base64
import hashlib
import hmac
import json
import logging
import os
import threading
import time
import uuid as uuid_mod
from typing import Any, Dict, List, Optional, Tuple

import requests

from peakzig.core.config import Config
from peakzig.core.formatters import (
    MIN_MAX_BYTES,
    PAGE_MARKER_SAFE_BYTES,
    chunk_content_by_max_bytes,
    format_feishu_markdown,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# lark-oapi SDK availability
# ---------------------------------------------------------------------------

FEISHU_SDK_AVAILABLE = False
_lark: Any = None  # type: ignore[assignment]
FEISHU_DOMAIN = "feishu"
LARK_DOMAIN = "lark"
try:
    import lark_oapi as _lark
    from lark_oapi.peakzig.api.im.v1 import (
        CreateMessageRequest,
        CreateMessageRequestBody,
    )
    from lark_oapi.core.const import FEISHU_DOMAIN as _SDK_FEISHU_DOMAIN
    from lark_oapi.core.const import LARK_DOMAIN as _SDK_LARK_DOMAIN

    FEISHU_DOMAIN = _SDK_FEISHU_DOMAIN
    LARK_DOMAIN = _SDK_LARK_DOMAIN
    FEISHU_SDK_AVAILABLE = True
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_APP_SEND_RETRIES = 3
_APP_SEND_BACKOFF_SECONDS = (1.0, 2.0, 4.0)
_WEBHOOK_SEND_TIMEOUT_SECONDS = 30
_INTERACTIVE_CARD_CONTENT_PREFIX = "__DSA_FEISHU_INTERACTIVE_CARD__:"

# Sentinel for "client not yet initialised".
_NO_CLIENT = object()


def _normalise_interactive_card(card: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(card, dict):
        return None
    elements = card.get("elements")
    if not isinstance(elements, list):
        return None
    normalised = dict(card)
    if not isinstance(normalised.get("config"), dict):
        normalised["config"] = {"wide_screen_mode": True}
    if not isinstance(normalised.get("header"), dict):
        normalised["header"] = {
            "title": {"tag": "plain_text", "content": "股票智能分析报告"},
        }
    return normalised


def _collect_card_text(value: Any, output: List[str]) -> None:
    if isinstance(value, dict):
        tag = value.get("tag")
        content = value.get("content")
        if tag in {"plain_text", "lark_md"} and isinstance(content, str) and content.strip():
            output.append(content.strip())
        text = value.get("text")
        if isinstance(text, dict):
            _collect_card_text(text, output)
        for nested_key in ("title", "subtitle", "elements", "columns"):
            nested = value.get(nested_key)
            if nested is not None:
                _collect_card_text(nested, output)
    elif isinstance(value, list):
        for item in value:
            _collect_card_text(item, output)


def _fallback_text_from_card(card: Dict[str, Any]) -> str:
    chunks: List[str] = []
    _collect_card_text(card.get("header"), chunks)
    _collect_card_text(card.get("elements"), chunks)
    deduped: List[str] = []
    for chunk in chunks:
        if chunk not in deduped:
            deduped.append(chunk)
    return "\n".join(deduped) or "股票智能分析报告"


def build_feishu_interactive_card_content(
    card: Dict[str, Any],
    *,
    fallback_text: Optional[str] = None,
) -> str:
    """Pack a native Feishu card body for ``send_to_feishu``.

    Most notifications use regular Markdown content. A few flows need native
    card elements, for example a real table-like stock screening result. The
    packed string keeps the public ``send_to_feishu(content)`` API stable while
    allowing those flows to bypass the markdown formatter.
    """
    normalised = _normalise_interactive_card(card)
    if normalised is None:
        raise ValueError("Feishu interactive card must contain an elements list")
    payload: Dict[str, Any] = {"card": normalised}
    if fallback_text:
        payload["fallback_text"] = fallback_text
    return _INTERACTIVE_CARD_CONTENT_PREFIX + json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _decode_interactive_card_payload(content: str) -> Optional[Tuple[Dict[str, Any], str]]:
    if not isinstance(content, str) or not content.startswith(_INTERACTIVE_CARD_CONTENT_PREFIX):
        return None
    raw = content[len(_INTERACTIVE_CARD_CONTENT_PREFIX):]
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        logger.warning("飞书预制卡片内容解析失败，回退为普通文本发送")
        return None
    if isinstance(payload, dict) and "card" in payload:
        card = _normalise_interactive_card(payload.get("card"))
        fallback_text = payload.get("fallback_text")
    else:
        card = _normalise_interactive_card(payload)
        fallback_text = None
    if card is None:
        logger.warning("飞书预制卡片结构无效，回退为普通文本发送")
        return None
    fallback = fallback_text if isinstance(fallback_text, str) and fallback_text.strip() else _fallback_text_from_card(card)
    return card, fallback


def decode_feishu_interactive_card_content(content: str) -> Optional[Dict[str, Any]]:
    """Return the packed native Feishu card body, mainly for tests and previews."""
    decoded = _decode_interactive_card_payload(content)
    if decoded is None:
        return None
    return decoded[0]


class FeishuSender:

    def __init__(self, config: Config):
        """
        Initialise Feishu sender.

        Two mutually exclusive routing modes are supported:
          1. **Webhook** – configured via ``feishu_webhook_url`` (legacy).
          2. **App Bot** – configured via ``feishu_app_id`` + ``feishu_app_secret``
             + ``feishu_chat_id``, sends through the ``lark-oapi`` SDK.

        Webhook mode takes precedence when both are configured.
        """
        # -- Webhook mode --
        self._feishu_url = getattr(config, "feishu_webhook_url", None)
        self._feishu_secret = (getattr(config, "feishu_webhook_secret", None) or "").strip()
        self._feishu_keyword = (getattr(config, "feishu_webhook_keyword", None) or "").strip()
        self._feishu_max_bytes = getattr(config, "feishu_max_bytes", 20000)
        self._webhook_verify_ssl = getattr(config, "webhook_verify_ssl", True)

        # -- App Bot mode --
        self._feishu_app_id = (getattr(config, "feishu_app_id", None) or "").strip()
        self._feishu_app_secret = (getattr(config, "feishu_app_secret", None) or "").strip()
        self._feishu_chat_id = (getattr(config, "feishu_chat_id", None) or "").strip()
        self._feishu_receive_id_type = (
            getattr(config, "feishu_receive_id_type", None) or "chat_id"
        ).strip().lower()
        if self._feishu_receive_id_type not in ("chat_id", "open_id"):
            logger.warning(
                "无效的 FEISHU_RECEIVE_ID_TYPE=%s，回退为 chat_id",
                self._feishu_receive_id_type,
            )
            self._feishu_receive_id_type = "chat_id"
        # domain_name must be "feishu" or "lark"; anything else defaulted to feishu.
        raw_domain = (
            getattr(config, "feishu_domain", None) or os.getenv("FEISHU_DOMAIN", "feishu")
        ).strip().lower()
        if raw_domain not in ("feishu", "lark"):
            logger.warning(
                "无效的 FEISHU_DOMAIN=%s，回退为 feishu", raw_domain
            )
            raw_domain = "feishu"
        self._feishu_domain = FEISHU_DOMAIN if raw_domain == "feishu" else LARK_DOMAIN

        self._app_client: Any = _NO_CLIENT
        self._app_client_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _build_card_body(content: str) -> dict:
        """Build a Feishu interactive-card body (without the ``msg_type`` wrapper)."""
        return {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": "股票智能分析报告"},
            },
            "elements": [
                {
                    "tag": "div",
                    "text": {"tag": "lark_md", "content": content},
                }
            ],
        }

    def _apply_keyword_to_card(self, card: Dict[str, Any]) -> Dict[str, Any]:
        if not self._feishu_keyword:
            return card
        prepared = dict(card)
        elements = list(prepared.get("elements") or [])
        elements.insert(
            0,
            {
                "tag": "div",
                "text": {"tag": "lark_md", "content": self._feishu_keyword},
            },
        )
        prepared["elements"] = elements
        return prepared

    # ------------------------------------------------------------------
    # Webhook helpers (unchanged legacy path)
    # ------------------------------------------------------------------

    def _get_keyword_prefix(self) -> str:
        if not self._feishu_keyword:
            return ""
        return f"{self._feishu_keyword}\n"

    def _apply_keyword_prefix(self, content: str) -> str:
        prefix = self._get_keyword_prefix()
        if not prefix:
            return content
        return f"{prefix}{content}" if content else self._feishu_keyword

    def _build_security_fields(self) -> Dict[str, str]:
        if not self._feishu_secret:
            return {}
        timestamp = str(int(time.time()))
        string_to_sign = f"{timestamp}\n{self._feishu_secret}"
        sign = base64.b64encode(
            hmac.new(
                string_to_sign.encode("utf-8"),
                digestmod=hashlib.sha256,
            ).digest()
        ).decode("utf-8")
        return {"timestamp": timestamp, "sign": sign}

    # ------------------------------------------------------------------
    # App Bot client (lazy, thread-safe)
    # ------------------------------------------------------------------

    def _ensure_app_client(self) -> Any:
        """Lazily initialise the ``lark-oapi`` client for App Bot mode."""
        if self._app_client is not _NO_CLIENT:
            return self._app_client
        with self._app_client_lock:
            if self._app_client is not _NO_CLIENT:
                return self._app_client
            if not FEISHU_SDK_AVAILABLE:
                logger.warning(
                    "飞书 App Bot 需要 lark-oapi 库；标准安装请运行: pip install -r requirements.txt"
                )
                self._app_client = None
                return None
            if not self._feishu_app_id or not self._feishu_app_secret:
                missing = []
                if not self._feishu_app_id:
                    missing.append("FEISHU_APP_ID")
                if not self._feishu_app_secret:
                    missing.append("FEISHU_APP_SECRET")
                logger.warning("飞书 App Bot 凭据不全，缺少: %s", ", ".join(missing))
                self._app_client = None
                return None
            try:
                self._app_client = (
                    _lark.Client.builder()
                    .app_id(self._feishu_app_id)
                    .app_secret(self._feishu_app_secret)
                    .domain(self._feishu_domain)
                    .log_level(_lark.LogLevel.WARNING)
                    .build()
                )
                logger.info("飞书 App Bot 客户端初始化成功 (domain=%s)", self._feishu_domain)
            except Exception as e:
                logger.error("飞书 App Bot 客户端初始化失败: %s", e)
                self._app_client = None
            return self._app_client

    # ------------------------------------------------------------------
    # App Bot send helpers
    # ------------------------------------------------------------------

    def _send_via_app_bot(self, content: str) -> bool:
        """Send message through the Feishu App Bot, chunking if necessary."""
        if not self._feishu_chat_id:
            logger.warning("FEISHU_CHAT_ID 未配置，跳过 App Bot 推送")
            return False

        client = self._ensure_app_client()
        if client is None:
            return False

        prebuilt_card = _decode_interactive_card_payload(content)
        if prebuilt_card is not None:
            card, fallback_text = prebuilt_card
            return self._app_send_card(client, card, fallback_text)

        formatted = format_feishu_markdown(content)
        content_bytes = len(formatted.encode("utf-8"))

        if content_bytes > self._feishu_max_bytes:
            logger.info(
                "App Bot 消息超长 (%d 字节)，将分批发送", content_bytes
            )
            return self._app_send_chunked(client, formatted)

        return self._app_send_once(client, formatted)

    def _app_send_chunked(self, client: Any, content: str) -> bool:
        """Chunk and send long content through App Bot."""
        try:
            chunks = chunk_content_by_max_bytes(
                content, self._feishu_max_bytes, add_page_marker=True
            )
        except (ValueError, TypeError, Exception) as e:
            logger.error("App Bot 分片失败: %s", e)
            return False

        success = True
        for i, chunk in enumerate(chunks):
            ok = self._app_send_once(client, chunk)
            if not ok:
                logger.error("App Bot 第 %d/%d 批发送失败", i + 1, len(chunks))
                success = False
            if i < len(chunks) - 1:
                time.sleep(1)
        return success

    def _app_send_once(self, client: Any, content: str) -> bool:
        """Single-shot send via App Bot with card-first / text-fallback.

        Content received here has already been through ``format_feishu_markdown``
        which converts all Markdown constructs to ``lark_md``-compatible format.
        The interactive card uses ``tag: lark_md`` for rendering.
        """
        card_payload = json.dumps(self._build_card_body(content), ensure_ascii=False)

        if self._app_send_raw(client, "interactive", card_payload):
            return True

        # Fallback to plain text.
        text_payload = json.dumps({"text": content}, ensure_ascii=False)
        return self._app_send_raw(client, "text", text_payload)

    def _app_send_card(self, client: Any, card: Dict[str, Any], fallback_text: str) -> bool:
        """Single-shot send for a prebuilt native Feishu card."""
        card_payload = json.dumps(card, ensure_ascii=False)

        if self._app_send_raw(client, "interactive", card_payload):
            return True

        text_payload = json.dumps({"text": fallback_text}, ensure_ascii=False)
        return self._app_send_raw(client, "text", text_payload)

    def _app_send_raw(self, client: Any, msg_type: str, content_json: str) -> bool:
        """Low-level send via lark-oapi SDK with retry and idempotency UUID.

        Request construction is done once outside the retry loop; it is
        deterministic and a construction error is a programming error, not
        a transient failure.
        """
        if client is None:
            return False

        send_uuid = str(uuid_mod.uuid4())
        try:
            req = (
                CreateMessageRequest.builder()
                .receive_id_type(self._feishu_receive_id_type)
                .request_body(
                    CreateMessageRequestBody.builder()
                    .receive_id(self._feishu_chat_id)
                    .content(content_json)
                    .msg_type(msg_type)
                    .uuid(send_uuid)
                    .build()
                )
                .build()
            )
        except Exception as e:
            logger.error("App Bot 请求构建失败: %s: %s", type(e).__name__, e)
            return False

        last_status: Optional[str] = None

        for attempt in range(_APP_SEND_RETRIES):
            try:
                resp = client.im.v1.message.create(req)
            except Exception as e:
                logger.warning(
                    "App Bot 发送异常 (attempt=%d/%d): %s: %s",
                    attempt + 1, _APP_SEND_RETRIES, type(e).__name__, e,
                )
                if attempt < _APP_SEND_RETRIES - 1:
                    time.sleep(
                        _APP_SEND_BACKOFF_SECONDS[
                            min(attempt, len(_APP_SEND_BACKOFF_SECONDS) - 1)
                        ]
                    )
                continue

            if resp.success():
                logger.info("App Bot 消息发送成功 (type=%s)", msg_type)
                return True

            try:
                log_id = resp.get_log_id()
            except (AttributeError, Exception):
                log_id = "N/A"
            status = "code=%s, msg=%s, log_id=%s" % (
                resp.code, resp.msg, log_id,
            )
            last_status = status
            logger.warning(
                "App Bot 发送失败 (attempt=%d/%d): %s",
                attempt + 1, _APP_SEND_RETRIES, status,
            )

            if attempt < _APP_SEND_RETRIES - 1:
                time.sleep(
                    _APP_SEND_BACKOFF_SECONDS[
                        min(attempt, len(_APP_SEND_BACKOFF_SECONDS) - 1)
                    ]
                )

        if last_status:
            logger.error("App Bot 发送最终失败: %s", last_status)
        return False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def send_to_feishu(self, content: str, *, timeout_seconds: Optional[float] = None) -> bool:
        """
        Push a message to Feishu.

        Routing priority:
          1. **Webhook** – when ``feishu_webhook_url`` is configured.
          2. **App Bot** – when ``feishu_app_id`` + ``feishu_app_secret``
             + ``feishu_chat_id`` are all configured and webhook is absent.

        Returns:
            Whether the send succeeded.
        """
        if content is None:
            logger.error("send_to_feishu: content 不能为 None")
            return False
        if self._feishu_url:
            return self._send_via_webhook(content, timeout_seconds=timeout_seconds)
        return self._send_via_app_bot(content)

    # ------------------------------------------------------------------
    # Webhook path (legacy, unchanged)
    # ------------------------------------------------------------------

    def _send_via_webhook(self, content: str, *, timeout_seconds: Optional[float] = None) -> bool:
        """Legacy webhook send path."""
        prebuilt_card = _decode_interactive_card_payload(content)
        if prebuilt_card is not None:
            card, fallback_text = prebuilt_card
            try:
                return self._send_feishu_card(
                    card,
                    fallback_text=fallback_text,
                    timeout_seconds=timeout_seconds,
                )
            except Exception as e:
                logger.error("发送飞书卡片消息失败: %s", e)
                return False

        formatted_content = format_feishu_markdown(content)

        max_bytes = self._feishu_max_bytes
        keyword_overhead = len(self._get_keyword_prefix().encode("utf-8"))
        effective_max_bytes = max_bytes - keyword_overhead

        if effective_max_bytes <= 0:
            logger.error("飞书关键词过长，超过单条消息允许的最大字节数，无法发送")
            return False

        content_bytes = len(formatted_content.encode("utf-8")) + keyword_overhead
        if content_bytes > max_bytes:
            min_chunk_bytes = MIN_MAX_BYTES + PAGE_MARKER_SAFE_BYTES
            if effective_max_bytes < min_chunk_bytes:
                logger.error(
                    "飞书关键词过长，剩余分片预算(%s字节)不足以安全分页发送，至少需要 %s 字节",
                    effective_max_bytes,
                    min_chunk_bytes,
                )
                return False
            logger.info("飞书消息内容超长(%d字节/%d字符)，将分批发送", content_bytes, len(content))
            return self._send_feishu_chunked(formatted_content, effective_max_bytes)

        try:
            return self._send_feishu_message(formatted_content, timeout_seconds=timeout_seconds)
        except Exception as e:
            logger.error("发送飞书消息失败: %s", e)
            return False

    def _send_feishu_chunked(self, content: str, max_bytes: int) -> bool:
        try:
            chunks = chunk_content_by_max_bytes(content, max_bytes, add_page_marker=True)
        except ValueError as e:
            logger.error("飞书消息分片失败，单片预算不足以安全分页（关键词过长或 max_bytes 过小）: %s", e)
            return False

        total_chunks = len(chunks)
        success_count = 0
        logger.info("飞书分批发送：共 %d 批", total_chunks)
        for i, chunk in enumerate(chunks):
            try:
                if self._send_feishu_message(chunk):
                    success_count += 1
                    logger.info("飞书第 %d/%d 批发送成功", i + 1, total_chunks)
                else:
                    logger.error("飞书第 %d/%d 批发送失败", i + 1, total_chunks)
            except Exception as e:
                logger.error("飞书第 %d/%d 批发送异常: %s", i + 1, total_chunks, e)
            if i < total_chunks - 1:
                time.sleep(1)
        return success_count == total_chunks

    def _post_feishu_webhook_payload(
        self,
        payload: Dict[str, Any],
        *,
        timeout_seconds: Optional[float] = None,
    ) -> bool:
        security_fields = self._build_security_fields()

        request_payload = dict(payload)
        request_payload.update(security_fields)
        try:
            response = requests.post(
                self._feishu_url,
                json=request_payload,
                timeout=timeout_seconds or _WEBHOOK_SEND_TIMEOUT_SECONDS,
                verify=self._webhook_verify_ssl,
            )
        except (requests.exceptions.ConnectionError,
                 requests.exceptions.Timeout,
                 requests.exceptions.RequestException) as e:
            logger.error("飞书 Webhook 网络请求异常: %s", e)
            return False
        if response.status_code == 200:
            try:
                result = response.json()
            except (ValueError, AttributeError):
                logger.error("飞书 Webhook 返回非 JSON 响应: %s", response.text[:200])
                return False
            if not isinstance(result, dict):
                logger.error("飞书 Webhook 返回非预期格式: %s", type(result).__name__)
                return False
            code = result.get("code") if "code" in result else result.get("StatusCode")
            if code == 0:
                logger.info("飞书 Webhook 消息发送成功")
                return True
            logger.error(
                "飞书 Webhook 返回错误 [code=%s]: %s",
                code,
                result.get("msg") or result.get("StatusMessage", "未知错误"),
            )
            return False
        logger.error("飞书 Webhook 请求失败: HTTP %d", response.status_code)
        return False

    def _send_feishu_message(self, content: str, *, timeout_seconds: Optional[float] = None) -> bool:
        """Send a single Feishu webhook message (interactive card, fallback text)."""
        prepared_content = self._apply_keyword_prefix(content)

        card_payload = {"msg_type": "interactive", "card": self._build_card_body(prepared_content)}

        if self._post_feishu_webhook_payload(card_payload, timeout_seconds=timeout_seconds):
            return True

        text_payload = {
            "msg_type": "text",
            "content": {"text": prepared_content},
        }
        return self._post_feishu_webhook_payload(text_payload, timeout_seconds=timeout_seconds)

    def _send_feishu_card(
        self,
        card: Dict[str, Any],
        *,
        fallback_text: str,
        timeout_seconds: Optional[float] = None,
    ) -> bool:
        """Send a prebuilt native Feishu webhook card with text fallback."""
        prepared_card = self._apply_keyword_to_card(card)
        card_payload = {"msg_type": "interactive", "card": prepared_card}

        if self._post_feishu_webhook_payload(card_payload, timeout_seconds=timeout_seconds):
            return True

        text_payload = {
            "msg_type": "text",
            "content": {"text": self._apply_keyword_prefix(fallback_text)},
        }
        return self._post_feishu_webhook_payload(text_payload, timeout_seconds=timeout_seconds)
