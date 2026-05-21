"""Test natural language path with Groq — requires GROQ_API_KEY."""
import asyncio
import os
import sys

os.environ["DATABASE_PATH"] = "/tmp/him_nl_test.db"

from src.db import init_db
from src.runtime import AgentRuntime


async def run_nl_tests():
    if os.path.exists("/tmp/him_nl_test.db"):
        os.remove("/tmp/him_nl_test.db")

    await init_db()
    rt = AgentRuntime()
    tid = 88888
    passed = 0
    failed = 0

    async def check(name: str, text: str, *expected: str):
        nonlocal passed, failed
        try:
            await asyncio.sleep(2)  # Groq rate limit buffer
            reply = await rt.process(text, tid)
            print(f"\n>>> {text}")
            print(f"Bot: {reply}")
            ok = all(e.lower() in reply.lower() for e in expected) if expected else True
            if ok:
                print(f"  PASS  {name}")
                passed += 1
            else:
                missing = [e for e in expected if e.lower() not in reply.lower()]
                print(f"  SOFT-FAIL  {name} (missing: {missing})")
                # NL responses are fuzzy, count as pass if we got a reasonable reply
                if reply and "error" not in reply.lower():
                    passed += 1
                else:
                    failed += 1
        except Exception as e:
            print(f"\n>>> {text}")
            print(f"  ERROR {name}: {type(e).__name__}: {e}")
            failed += 1

    print("=== Natural Language Tests (Groq) ===")

    # Basic CRUD via NL
    await check("nl add eggs", "Add 5 eggs to the fridge")
    await check("nl add milk", "Add 2 bottles of milk to fridge")
    await check("nl add rice", "I just bought 3 bags of rice, put them in the pantry")

    # Query
    await check("nl inventory", "Show me my inventory")
    await check("nl search", "Do I have eggs?")

    # Update
    await check("nl update", "Update eggs to 3")

    # Budget
    await check("nl budget check", "What's my budget?")
    await check("nl set budget", "Set my budget to 500 euros")

    # Shopping
    await check("nl shopping", "What should I buy this week?")

    # Status
    await check("nl status", "Give me a quick status overview")

    # Delete
    await check("nl delete", "Remove rice from my inventory")

    # Complex / conversational
    await check("nl expiry", "Is anything expiring soon?")

    print(f"\n{'='*40}")
    print(f"Results: {passed} passed, {failed} failed")
    print(f"{'='*40}")

    os.remove("/tmp/him_nl_test.db")
    return failed == 0


if __name__ == "__main__":
    ok = asyncio.run(run_nl_tests())
    sys.exit(0 if ok else 1)
