"""Telegram bot + CLI — thin connector to the runtime."""

from __future__ import annotations

import asyncio
import logging
import os
import sys

logger = logging.getLogger(__name__)


def _load_env():
    """Load .env file if present (no external dependency)."""
    env = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if os.path.exists(env):
        with open(env) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


async def run_cli():
    from src.db import init_db
    from src.runtime import AgentRuntime

    await init_db()
    rt = AgentRuntime()
    tid = 12345

    print("Home Inventory Manager - CLI Mode")
    print("Type naturally or use /commands. Ctrl+C to quit.\n")

    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye!")
            break
        if not text:
            continue
        reply = await rt.process(text, tid)
        print(f"Bot: {reply}\n")


async def run_telegram():
    from telegram import Update
    from telegram.ext import Application, ContextTypes, MessageHandler, filters
    from src.db import init_db
    from src.runtime import AgentRuntime
    from src.tools import set_send_fn

    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token or token.startswith("your-"):
        logger.error("TELEGRAM_BOT_TOKEN not set")
        sys.exit(1)

    await init_db()
    rt = AgentRuntime()
    app = Application.builder().token(token).build()
    set_send_fn(lambda chat_id, text: app.bot.send_message(chat_id=chat_id, text=text))

    async def handle(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return
        text = update.message.text
        tid = update.effective_user.id
        try:
            reply = await rt.process(text, tid)
        except Exception as e:
            logger.error("Error: %s", e)
            reply = "Something went wrong. Try again."
        await update.message.reply_text(reply)

    # Single handler for everything — orchestrator agent decides what to do
    app.add_handler(MessageHandler(filters.TEXT, handle))

    async with app:
        await app.start()
        logger.info("Bot running. Ctrl+C to stop.")
        await app.updater.start_polling(drop_pending_updates=True)
        try:
            await asyncio.Event().wait()
        except (KeyboardInterrupt, SystemExit):
            pass
        finally:
            await app.updater.stop()
            await app.stop()


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    _load_env()
    if "--cli" in sys.argv:
        asyncio.run(run_cli())
    else:
        asyncio.run(run_telegram())


if __name__ == "__main__":
    main()
