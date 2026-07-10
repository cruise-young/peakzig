# -*- coding: utf-8 -*-
"""
Agent API endpoints.
"""

import asyncio
import json
import logging
import threading
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from peakzig.core.config import get_config
from peakzig.core.notification_contracts import is_feishu_static_configured
from peakzig.core.services.agent_model_service import list_agent_model_deployments

# Tool name -> Chinese display name mapping
TOOL_DISPLAY_NAMES: Dict[str, str] = {
    "get_realtime_quote":         "获取实时行情",
    "get_daily_history":          "获取历史K线",
    "get_chip_distribution":      "分析筹码分布",
    "get_analysis_context":       "获取分析上下文",
    "get_stock_info":             "获取股票基本面",
    "search_stock_news":          "搜索股票新闻",
    "search_comprehensive_intel": "搜索综合情报",
    "analyze_trend":              "分析技术趋势",
    "calculate_ma":               "计算均线系统",
    "get_volume_analysis":        "分析量能变化",
    "analyze_pattern":            "识别K线形态",
    "get_market_indices":         "获取市场指数",
    "get_sector_rankings":        "分析行业板块",
    "get_skill_backtest_summary": "获取技能回测概览",
    "get_strategy_backtest_summary": "获取策略回测概览",
    "get_stock_backtest_summary": "获取个股回测数据",
}

logger = logging.getLogger(__name__)

router = APIRouter()

class ChatRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    message: str
    session_id: Optional[str] = None
    skills: Optional[List[str]] = Field(
        default=None,
        validation_alias=AliasChoices("skills", "strategies"),
    )
    context: Optional[Dict[str, Any]] = None  # Previous analysis context for data reuse
    notify_feishu: bool = Field(
        default=False,
        validation_alias=AliasChoices("notify_feishu", "notifyFeishu"),
    )

    @property
    def effective_skills(self) -> Optional[List[str]]:
        """Return skill ids from the unified request shape."""
        return self.skills

class ChatResponse(BaseModel):
    success: bool
    content: str
    session_id: str
    error: Optional[str] = None

class SkillInfo(BaseModel):
    id: str
    name: str
    description: str

class SkillsResponse(BaseModel):
    skills: List[SkillInfo]
    default_skill_id: str = ""


class StrategiesResponse(BaseModel):
    strategies: List[SkillInfo]
    default_strategy_id: str = ""


class AgentModelDeployment(BaseModel):
    deployment_id: str
    model: str
    provider: str
    source: str
    api_base: Optional[str] = None
    deployment_name: Optional[str] = None
    is_primary: bool = False
    is_fallback: bool = False


class AgentModelsResponse(BaseModel):
    models: List[AgentModelDeployment]


@router.get("/models", response_model=AgentModelsResponse)
async def get_agent_models():
    """Get configured Agent model deployments for frontend selection."""
    config = get_config()
    return AgentModelsResponse(
        models=[AgentModelDeployment(**item) for item in list_agent_model_deployments(config)]
    )


def _build_skills_response(config) -> SkillsResponse:
    from peakzig.core.agent.factory import get_skill_manager
    from peakzig.core.agent.skills.defaults import get_primary_default_skill_id

    skill_manager = get_skill_manager(config)
    available_skills = sorted(
        [
            skill
            for skill in skill_manager.list_skills()
            if getattr(skill, "user_invocable", True)
        ],
        key=lambda skill: (
            int(getattr(skill, "default_priority", 100)),
            skill.display_name,
            skill.name,
        ),
    )
    skills = [
        SkillInfo(id=skill.name, name=skill.display_name, description=skill.description)
        for skill in available_skills
    ]
    return SkillsResponse(
        skills=skills,
        default_skill_id=get_primary_default_skill_id(available_skills),
    )


@router.get("/skills", response_model=SkillsResponse)
async def get_skills():
    """
    Get available agent strategy skills.
    """
    return _build_skills_response(get_config())


@router.get("/strategies", response_model=StrategiesResponse, include_in_schema=False)
async def get_strategies():
    """Compatibility alias for legacy clients."""
    payload = _build_skills_response(get_config())
    return StrategiesResponse(
        strategies=payload.skills,
        default_strategy_id=payload.default_skill_id,
    )

@router.post("/chat", response_model=ChatResponse)
async def agent_chat(request: ChatRequest):
    """
    Chat with the AI Agent.
    """
    config = get_config()
    session_id = request.session_id or str(uuid.uuid4())

    if not config.is_agent_available():
        try:
            response = await asyncio.to_thread(
                _run_local_generation_chat_sync,
                config,
                request,
                session_id,
            )
            _start_chat_feishu_notification(
                config=config,
                request=request,
                session_id=session_id,
                content=response.content,
                success=response.success,
            )
            return response
        except Exception as e:
            logger.error("Local generation chat API failed: %s", e)
            raise HTTPException(status_code=500, detail=str(e))
    
    try:
        skills = request.effective_skills
        executor = _build_executor(config, skills or None)

        # Pass explicit skills into context for the orchestrator.
        # Direct assignment so caller-provided skills always take precedence
        # over any stale value carried in the context dict.
        ctx = dict(request.context or {})
        if skills is not None:
            ctx["skills"] = skills

        # Offload the blocking call to a thread to avoid blocking the event loop.
        loop = asyncio.get_running_loop()
        result = await loop.run_in_executor(
            None,
            lambda: executor.chat(message=request.message, session_id=session_id,
                                  context=ctx),
        )

        response = ChatResponse(
            success=result.success,
            content=result.content,
            session_id=session_id,
            error=result.error
        )
        _start_chat_feishu_notification(
            config=config,
            request=request,
            session_id=session_id,
            content=response.content,
            success=response.success,
        )
        return response
            
    except Exception as e:
        logger.error(f"Agent chat API failed: {e}")
        logger.exception("Agent chat error details:")
        raise HTTPException(status_code=500, detail=str(e))


class SessionItem(BaseModel):
    session_id: str
    title: str
    message_count: int
    created_at: Optional[str] = None
    last_active: Optional[str] = None

class SessionsResponse(BaseModel):
    sessions: List[SessionItem]

class SessionMessagesResponse(BaseModel):
    session_id: str
    messages: List[Dict[str, Any]]


@router.get("/chat/sessions", response_model=SessionsResponse)
async def list_chat_sessions(limit: int = 50, user_id: Optional[str] = None):
    """获取聊天会话列表

    Args:
        limit: Maximum number of sessions to return.
        user_id: Optional platform-prefixed user identifier for session
            isolation.  When provided, only sessions whose session_id
            starts with this prefix are returned.  The value must
            include the platform prefix, e.g. ``telegram_12345``,
            ``feishu_ou_abc``.
    """
    from peakzig.core.storage import get_db
    sessions = get_db().get_chat_sessions(
        limit=limit,
        session_prefix=user_id,
        extra_session_ids=[user_id] if user_id else None,
    )
    return SessionsResponse(sessions=sessions)


@router.get("/chat/sessions/{session_id}", response_model=SessionMessagesResponse)
async def get_chat_session_messages(session_id: str, limit: int = 100):
    """获取单个会话的完整消息"""
    from peakzig.core.storage import get_db
    messages = get_db().get_conversation_messages(session_id, limit=limit)
    return SessionMessagesResponse(session_id=session_id, messages=messages)


@router.delete("/chat/sessions/{session_id}")
async def delete_chat_session(session_id: str):
    """删除指定会话"""
    from peakzig.core.storage import get_db
    count = get_db().delete_conversation_session(session_id)
    return {"deleted": count}


class SendChatRequest(BaseModel):
    """Request body for sending chat content to notification channels."""

    content: str = Field(..., min_length=1, max_length=50000)
    title: Optional[str] = None


@router.post("/chat/send")
async def send_chat_to_notification(request: SendChatRequest):
    """
    Send chat session content to configured notification channels.
    Uses run_in_executor to avoid blocking the event loop.
    """
    from peakzig.core.notification import NotificationService

    loop = asyncio.get_running_loop()
    success = await loop.run_in_executor(
        None,
        lambda: NotificationService().send(request.content),
    )
    if not success:
        return {
            "success": False,
            "error": "no_channels",
            "message": "未配置通知渠道，请先在设置中配置",
        }
    return {"success": True}


def _build_executor(config, skills: Optional[List[str]] = None):
    """Build and return a configured AgentExecutor (sync helper)."""
    from peakzig.core.agent.factory import build_agent_executor
    return build_agent_executor(config, skills=skills)


def _truncate_text(value: Any, max_chars: int) -> str:
    text = "" if value is None else str(value)
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n...（已截断）"


def _json_preview(value: Any, *, max_chars: int = 8000) -> str:
    if value is None:
        return ""
    try:
        text = json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except TypeError:
        text = str(value)
    return _truncate_text(text, max_chars)


def _agent_unavailable_reason(config) -> str:
    if getattr(config, "_agent_mode_explicit", False) and not getattr(config, "agent_mode", False):
        return "AGENT_MODE=false，Agent 工具调用模式未开启"

    resolver = getattr(config, "resolve_agent_litellm_route", None)
    if callable(resolver):
        try:
            resolution = resolver()
            reason = getattr(resolution, "reason", "")
            if reason == "no_agent_primary":
                return "未配置 Agent LiteLLM 工具调用模型"
            if reason:
                return f"Agent 工具调用模型不可用：{reason}"
        except Exception as exc:
            logger.debug("Failed to resolve Agent route for local fallback: %s", exc)

    generation_backend = (
        getattr(config, "generation_backend", "")
        or getattr(config, "generation_fallback_backend", "")
        or getattr(config, "agent_generation_backend", "")
    )
    if generation_backend:
        return f"Agent 工具调用模式不可用，当前可使用本地生成后端 {generation_backend}"
    return "Agent 工具调用模式不可用"


def _get_recent_history_preview(session_id: str, *, limit: int = 8) -> List[Dict[str, str]]:
    try:
        from peakzig.core.agent.conversation import conversation_manager

        history = conversation_manager.get_history(session_id)
    except Exception as exc:
        logger.debug("Failed to load local fallback chat history: %s", exc)
        return []

    preview: List[Dict[str, str]] = []
    for message in history[-limit:]:
        role = str(message.get("role") or "")
        content = _truncate_text(message.get("content", ""), 1200)
        if role and content:
            preview.append({"role": role, "content": content})
    return preview


def _build_local_generation_prompt(
    *,
    config,
    request: ChatRequest,
    session_id: str,
    context: Dict[str, Any],
    skills: Optional[List[str]],
) -> str:
    reason = _agent_unavailable_reason(config)
    history_preview = _get_recent_history_preview(session_id)
    stock_code = context.get("stock_code") or context.get("code") or ""
    stock_name = context.get("stock_name") or context.get("name") or ""
    stock_label = " / ".join([item for item in [str(stock_name), str(stock_code)] if item])
    if not stock_label:
        stock_label = "未指定"

    return f"""你是 plutus 的本地投研助手，面向 A 股选股、问股和交易计划复盘。

当前完整 Agent 工具调用链路不可用，原因：{reason}。
请改用已提供的上下文和历史对话进行回答；不要声称已经调用实时行情、新闻搜索或其他工具。
如果缺少实时价格、成交量、资金流或最新公告，请明确标注“需要刷新数据确认”，并给出下一步检查清单。

回答要求：
1. 优先直接回答用户问题，不输出系统实现细节。
2. 如果是个股问题，围绕趋势、资金、催化、买点、止损、目标区间、仓位和风险给出结构化判断。
3. 仓位建议保持审慎，不要求打满；不确定时给观察条件而不是强行推荐。
4. 结论要区分“可行动建议”和“需要补充数据后确认”的部分。

当前会话 ID：{session_id}
当前标的：{stock_label}
当前策略技能：{", ".join(skills) if skills else "未指定"}

历史对话摘要：
{_json_preview(history_preview, max_chars=5000) or "暂无"}

系统提供的上下文：
{_json_preview(context, max_chars=10000) or "暂无"}

用户问题：
{request.message}
"""


def _get_chat_stock_label(request: ChatRequest) -> str:
    context = dict(request.context or {})
    stock_code = str(context.get("stock_code") or context.get("code") or "").strip()
    stock_name = str(context.get("stock_name") or context.get("name") or "").strip()
    label = " / ".join(item for item in (stock_name, stock_code) if item)
    return label or "未指定"


def _build_chat_feishu_notification(
    *,
    request: ChatRequest,
    session_id: str,
    content: str,
) -> str:
    skills = request.effective_skills or []
    skill_text = "、".join(skills) if skills else "通用问股"
    stock_label = _get_chat_stock_label(request)
    question = _truncate_text(request.message, 2000)
    answer = _truncate_text(content, 16000)

    return "\n".join(
        [
            "# plutus 问股结果",
            "",
            f"- 标的：{stock_label}",
            f"- 技能：{skill_text}",
            f"- 会话：{session_id}",
            "",
            "## 用户问题",
            question,
            "",
            "## 回答结果",
            answer,
        ]
    )


def _push_chat_result_to_feishu(
    *,
    config,
    request: ChatRequest,
    session_id: str,
    content: str,
) -> bool:
    if not content or not content.strip():
        logger.info("Agent chat Feishu push skipped: empty content")
        return False
    if not is_feishu_static_configured(config):
        logger.info("Agent chat Feishu push skipped: Feishu is not configured")
        return False

    try:
        from peakzig.core.notification import NotificationService

        message = _build_chat_feishu_notification(
            request=request,
            session_id=session_id,
            content=content,
        )
        sent = NotificationService().send_to_feishu(message)
        if sent:
            logger.info("Agent chat result pushed to Feishu: session=%s", session_id)
            return True
        logger.warning("Agent chat Feishu push failed: session=%s", session_id)
        return False
    except Exception as exc:
        logger.warning("Agent chat Feishu push failed: session=%s err=%s", session_id, exc)
        return False


def _start_chat_feishu_notification(
    *,
    config,
    request: ChatRequest,
    session_id: str,
    content: str,
    success: bool,
) -> None:
    if not success:
        return
    if not request.notify_feishu:
        logger.info("Agent chat Feishu push skipped: request did not opt in")
        return
    if not is_feishu_static_configured(config):
        logger.info("Agent chat Feishu push skipped: Feishu is not configured")
        return

    thread = threading.Thread(
        target=_push_chat_result_to_feishu,
        kwargs={
            "config": config,
            "request": request,
            "session_id": session_id,
            "content": content,
        },
        name=f"agent-chat-feishu-{session_id[:8]}",
        daemon=True,
    )
    thread.start()


def _local_generation_error_message(exc: Exception) -> str:
    details = getattr(exc, "details", None)
    if isinstance(details, dict):
        detail_message = details.get("message") or details.get("stderr") or details.get("error")
        if detail_message:
            return _truncate_text(detail_message, 500)
    message = str(exc).strip()
    if message:
        return _truncate_text(message, 500)
    return "本地问股生成失败，请检查 GENERATION_BACKEND 配置。"


def _run_local_generation_chat_sync(
    config,
    request: ChatRequest,
    session_id: str,
) -> ChatResponse:
    """Fallback chat path for generation-only local backends."""
    from peakzig.core.agent.conversation import conversation_manager
    from peakzig.core.analyzer import GeminiAnalyzer

    skills = request.effective_skills
    context = dict(request.context or {})
    if skills is not None:
        context["skills"] = skills

    prompt = _build_local_generation_prompt(
        config=config,
        request=request,
        session_id=session_id,
        context=context,
        skills=skills,
    )

    user_message_saved = False
    try:
        conversation_manager.add_message(session_id, "user", request.message)
        user_message_saved = True

        analyzer = GeminiAnalyzer(config=config, skills=skills)
        content = analyzer.generate_text(prompt, max_tokens=2048, temperature=0.2)
        if not content or not content.strip():
            raise RuntimeError("本地生成后端没有返回内容，请检查 GENERATION_BACKEND 配置。")

        content = content.strip()
        conversation_manager.add_message(session_id, "assistant", content)
        return ChatResponse(success=True, content=content, session_id=session_id)
    except Exception as exc:
        message = _local_generation_error_message(exc)
        if user_message_saved:
            try:
                conversation_manager.add_message(session_id, "assistant", f"[分析失败] {message}")
            except Exception as save_exc:
                logger.debug("Failed to persist local fallback error message: %s", save_exc)
        logger.error("Local generation chat fallback failed: %s", message)
        raise RuntimeError(message) from exc


def _sse_event(event: Dict[str, Any]) -> str:
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


async def _local_generation_event_generator(config, request: ChatRequest, session_id: str):
    reason = _agent_unavailable_reason(config)
    yield _sse_event(
        {
            "type": "thinking",
            "message": "Agent 工具调用未启用，已切换为本地问股生成。",
            "mode": "local_generation",
            "reason": reason,
        }
    )
    yield _sse_event({"type": "generating", "message": "正在生成本地问股回答..."})

    try:
        result = await asyncio.to_thread(
            _run_local_generation_chat_sync,
            config,
            request,
            session_id,
        )
        _start_chat_feishu_notification(
            config=config,
            request=request,
            session_id=session_id,
            content=result.content,
            success=result.success,
        )
        yield _sse_event(
            {
                "type": "done",
                "success": result.success,
                "content": result.content,
                "error": result.error,
                "total_steps": 0,
                "session_id": session_id,
                "mode": "local_generation",
            }
        )
    except Exception as exc:
        yield _sse_event({"type": "error", "message": _local_generation_error_message(exc)})


async def _run_research_in_background(
    agent,
    question: str,
    context: Optional[Dict[str, Any]],
    *,
    timeout: int,
):
    """Run deep research off the event loop with an internal overall timeout."""
    return await asyncio.to_thread(
        agent.research,
        question,
        context,
        timeout_seconds=timeout,
    )


# ============================================================
# Deep research endpoint
# ============================================================

class ResearchRequest(BaseModel):
    question: str
    stock_code: Optional[str] = None

class ResearchResponse(BaseModel):
    success: bool
    content: str
    sources: List[str] = Field(default_factory=list)
    token_usage: int = 0
    error: Optional[str] = None


@router.post("/research", response_model=ResearchResponse)
async def agent_research(request: ResearchRequest):
    """Run a deep-research query via the ResearchAgent.

    Similar to the ``/research`` bot command but exposed as a REST endpoint.
    """
    config = get_config()
    if not config.is_agent_available():
        raise HTTPException(status_code=400, detail="Agent mode is not enabled")

    question = request.question
    context: Optional[Dict[str, Any]] = None
    if request.stock_code:
        question = f"[Stock: {request.stock_code}] {question}"
        context = {"stock_code": request.stock_code}

    try:
        from peakzig.core.agent.research import ResearchAgent
        from peakzig.core.agent.factory import get_tool_registry
        from peakzig.core.agent.llm_adapter import LLMToolAdapter

        registry = get_tool_registry()
        llm_adapter = LLMToolAdapter(config)
        budget = getattr(config, "agent_deep_research_budget", 30000)

        agent = ResearchAgent(
            tool_registry=registry,
            llm_adapter=llm_adapter,
            token_budget=budget,
        )

        research_timeout = getattr(config, "agent_deep_research_timeout", 180)

        result = await _run_research_in_background(
            agent,
            question,
            context,
            timeout=research_timeout,
        )
        if getattr(result, "timed_out", False):
            logger.warning("Agent research API timed out after %ss", research_timeout)
            return ResearchResponse(
                success=False,
                content="",
                sources=[],
                token_usage=0,
                error=f"Deep research timed out after {research_timeout}s",
            )

        return ResearchResponse(
            success=result.success,
            content=result.report,
            sources=[f"Sub-question {i+1}: {q}" for i, q in enumerate(result.sub_questions)],
            token_usage=result.total_tokens,
            error=result.error if not result.success else None,
        )
    except Exception as e:
        logger.error("Agent research API failed: %s", e)
        logger.exception("Agent research error details:")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/chat/stream")
async def agent_chat_stream(request: ChatRequest):
    """
    Chat with the AI Agent, streaming progress via SSE.
    Each SSE event is a JSON object with a 'type' field:
      - thinking: AI is deciding next action
      - stage_start: an agent or orchestrator stage has begun
      - stage_done: an agent or orchestrator stage finished
      - tool_start: a tool call has begun
      - tool_done: a tool call finished
      - generating: final answer being generated
      - pipeline_timeout: analysis stopped because the stage/pipeline budget expired
      - pipeline_budget_skipped: analysis stopped before an unstarted stage
        because the remaining budget was too low for useful work
      - done: analysis complete, contains 'content' and 'success'
      - error: error occurred, contains 'message'
    """
    config = get_config()
    session_id = request.session_id or str(uuid.uuid4())

    if not config.is_agent_available():
        return StreamingResponse(
            _local_generation_event_generator(config, request, session_id),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()

    # Pass explicit skills into context for the orchestrator.
    # Direct assignment so caller-provided skills always take precedence.
    skills = request.effective_skills
    stream_ctx = dict(request.context or {})
    if skills is not None:
        stream_ctx["skills"] = skills

    def progress_callback(event: dict):
        # Enrich tool events with display names
        if event.get("type") in ("tool_start", "tool_done"):
            tool = event.get("tool", "")
            event["display_name"] = TOOL_DISPLAY_NAMES.get(tool, tool)
        asyncio.run_coroutine_threadsafe(queue.put(event), loop)

    def run_sync():
        try:
            executor = _build_executor(config, skills or None)
            result = executor.chat(
                message=request.message,
                session_id=session_id,
                progress_callback=progress_callback,
                context=stream_ctx,
            )
            _start_chat_feishu_notification(
                config=config,
                request=request,
                session_id=session_id,
                content=result.content,
                success=result.success,
            )
            asyncio.run_coroutine_threadsafe(
                queue.put({
                    "type": "done",
                    "success": result.success,
                    "content": result.content,
                    "error": result.error,
                    "total_steps": result.total_steps,
                    "session_id": session_id,
                }),
                loop,
            )
        except Exception as exc:
            logger.error(f"Agent stream error: {exc}")
            asyncio.run_coroutine_threadsafe(
                queue.put({"type": "error", "message": str(exc)}),
                loop,
            )

    async def event_generator():
        # Start executor in a thread so we don't block the event loop
        fut = loop.run_in_executor(None, run_sync)
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=300.0)
                except asyncio.TimeoutError:
                    yield _sse_event({"type": "error", "message": "分析超时"})
                    break
                yield _sse_event(event)
                if event.get("type") in ("done", "error"):
                    break
        finally:
            try:
                await asyncio.wait_for(fut, timeout=5.0)
            except asyncio.CancelledError:
                pass
            except asyncio.TimeoutError:
                # Cleanup taking longer than 5s is treated as an expected timeout; no warning.
                logger.debug("agent executor cleanup timed out after 5s for session %s", session_id)
            except Exception as exc:
                logger.warning("agent executor cleanup error (ignored): %s", exc, exc_info=True)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )
