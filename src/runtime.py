"""Runtime — dumb loop that loads markdown agents and executes their decisions.

Python does NOT:
- Route messages (orchestrator.md does that)
- Parse intents (agents figure it out)
- Format results (agents format their own answers)
- Make decisions (agents decide everything)

Python ONLY:
- Loads .md files as system prompts
- Calls LLM
- Parses TOOL_CALL / DELEGATE / ANSWER from output
- Executes tool functions
- Feeds results back
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.tools import TOOLS

logger = logging.getLogger(__name__)

AGENTS_DIR = Path(__file__).parent.parent / "agents"
MAX_RETRIES = 3
RETRY_DELAY = 5


def _build_llm():
    """Pick LLM: Groq if key is set, else Ollama."""
    groq_key = os.getenv("GROQ_API_KEY", "")
    if groq_key:
        from langchain_groq import ChatGroq
        model = os.getenv("GROQ_MODEL", "llama-3.1-8b-instant")
        logger.info("LLM: Groq (%s)", model)
        return ChatGroq(api_key=groq_key, model_name=model, temperature=0.1)
    from langchain_ollama import ChatOllama
    model = os.getenv("OLLAMA_MODEL", "mistral")
    logger.info("LLM: Ollama (%s)", model)
    return ChatOllama(
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        model=model, temperature=0.1,
    )


class AgentRuntime:
    def __init__(self):
        self.llm = _build_llm()
        self._cache: Dict[str, str] = {}

    # ── core: the only thing Python does ────────────────────────────────

    async def process(self, text: str, telegram_id: int) -> str:
        """Entry point. Sends user message to orchestrator, follows the chain."""
        return await self._run("orchestrator", text, telegram_id)

    async def _run(self, agent: str, user_msg: str, tid: int, depth: int = 0) -> str:
        """Load agent .md, send message, loop on actions until ANSWER."""
        if depth > 4:
            return "Delegation limit reached. Try a simpler request."

        prompt = self._load(agent)
        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content=user_msg),
        ]

        for i in range(10):
            logger.info("[%s] step %d", agent, i + 1)
            resp = await self._call_llm(messages)
            if resp is None:
                return "AI service unavailable. Try /help for slash commands."

            text = (resp.content or "").strip()
            messages.append(resp)

            # 1. Check for ANSWER
            answer = self._find(text, "ANSWER:")
            if answer is not None:
                return answer

            # 2. Check for DELEGATE
            delegation = self._find(text, "DELEGATE:")
            if delegation is not None:
                parts = delegation.split("|", 1)
                target = parts[0].strip().lower()
                reason = parts[1].strip() if len(parts) > 1 else ""
                logger.info("[%s] -> [%s]: %s", agent, target, reason)
                # Pass the original user message + delegation context
                delegate_msg = f"{user_msg}\n\n[Delegated from {agent}: {reason}]"
                return await self._run(target, delegate_msg, tid, depth + 1)

            # 3. Check for TOOL_CALL
            tool = self._parse_tool(text)
            if tool:
                name, args = tool
                result = await self._exec(name, args, tid)
                logger.info("[%s] TOOL %s -> %s", agent, name, str(result)[:100])
                messages.append(HumanMessage(content=(
                    f"TOOL RESULT for `{name}`:\n"
                    f"```json\n{json.dumps(result, default=str, indent=2)}\n```\n\n"
                    "Now decide your next action."
                )))
                continue

            # 4. No structured action — treat raw text as answer
            if text:
                return text

        return "Ran out of steps. Try a simpler request."

    # ── LLM call with retry ─────────────────────────────────────────────

    async def _call_llm(self, messages):
        for attempt in range(MAX_RETRIES):
            try:
                return await self.llm.ainvoke(messages)
            except Exception as e:
                err = str(e).lower()
                if "429" in err or "rate" in err:
                    wait = RETRY_DELAY * (attempt + 1)
                    logger.warning("Rate limited, retry in %ds", wait)
                    await asyncio.sleep(wait)
                else:
                    logger.error("LLM error: %s", e)
                    return None
        return None

    # ── tool execution ──────────────────────────────────────────────────

    async def _exec(self, name: str, args: dict, tid: int) -> Any:
        fn = TOOLS.get(name)
        if not fn:
            return {"error": f"Unknown tool '{name}'", "available": list(TOOLS.keys())}
        try:
            return await fn(telegram_id=tid, **args)
        except Exception as e:
            return {"error": f"{name}({args}): {e}"}

    # ── markdown loader ─────────────────────────────────────────────────

    def _load(self, name: str) -> str:
        if name not in self._cache:
            path = AGENTS_DIR / f"{name}.md"
            if not path.exists():
                raise FileNotFoundError(f"Agent not found: {path}")
            md = path.read_text()
            # Strip YAML frontmatter
            if md.startswith("---"):
                parts = md.split("---", 2)
                md = parts[2].strip() if len(parts) >= 3 else md
            self._cache[name] = md
        return self._cache[name]

    # ── minimal parsers ─────────────────────────────────────────────────

    @staticmethod
    def _find(text: str, prefix: str) -> Optional[str]:
        """Find a line starting with prefix, return the rest."""
        for line in text.splitlines():
            s = line.strip()
            if s.upper().startswith(prefix.upper()):
                return s[len(prefix):].strip()
        return None

    @staticmethod
    def _parse_tool(text: str) -> Optional[Tuple[str, dict]]:
        """Parse TOOL_CALL: name | key=val, key=val"""
        for line in text.splitlines():
            s = line.strip()
            if s.upper().startswith("TOOL_CALL:"):
                rest = s[len("TOOL_CALL:"):].strip()
                parts = rest.split("|", 1)
                name = parts[0].strip()
                args = {}
                if len(parts) > 1:
                    for pair in parts[1].split(","):
                        if "=" in pair:
                            k, v = pair.split("=", 1)
                            k = k.strip()
                            v = v.strip().strip("\"'")
                            # Try numeric
                            try:
                                v = float(v)
                                if v == int(v):
                                    v = int(v)
                            except (ValueError, TypeError):
                                pass
                            args[k] = v
                return (name, args)
        return None
