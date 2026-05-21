"""Test full agentic flow — orchestrator decides everything."""
import asyncio
import os
import sys

os.environ["DATABASE_PATH"] = "/tmp/him_agentic_test.db"

from src.db import init_db
from src.runtime import AgentRuntime


async def run():
    if os.path.exists("/tmp/him_agentic_test.db"):
        os.remove("/tmp/him_agentic_test.db")

    await init_db()
    rt = AgentRuntime()
    tid = 11111

    tests = [
        # Simple - orchestrator handles directly
        "Hello",
        "Add 5 eggs to the fridge",
        "Add 2 bottles of milk to fridge",
        "Add rice to the pantry",
        "Show me my inventory",
        "Update eggs to 3",
        "What's my budget?",
        "Set budget to 300",
        # Complex - should delegate
        "What should I buy this week?",
        "Delete milk",
        "Do I have eggs?",
        "Is anything expiring soon?",
    ]

    passed = 0
    for t in tests:
        await asyncio.sleep(3)  # rate limit buffer
        print(f"\n>>> {t}")
        try:
            reply = await rt.process(t, tid)
            print(f"Bot: {reply}")
            if reply and "unavailable" not in reply.lower():
                passed += 1
                print("  OK")
            else:
                print("  WEAK (empty or unavailable)")
        except Exception as e:
            print(f"  ERROR: {e}")

    print(f"\n{'='*40}")
    print(f"Results: {passed}/{len(tests)} OK")
    print(f"{'='*40}")

    os.remove("/tmp/him_agentic_test.db")
    return passed >= len(tests) - 2  # allow 2 rate limit failures


if __name__ == "__main__":
    ok = asyncio.run(run())
    sys.exit(0 if ok else 1)
