"""Test suite for Home Inventory Manager — no Ollama needed."""
import asyncio
import os
import sys

# Use a temp DB so tests are isolated
os.environ["DATABASE_PATH"] = "/tmp/him_test.db"

from src.db import init_db
from src.runtime import AgentRuntime


class TestFailure(Exception):
    pass


def assert_contains(reply: str, *substrings: str):
    for s in substrings:
        if s.lower() not in reply.lower():
            raise TestFailure(f"Expected '{s}' in reply:\n{reply}")


def assert_not_contains(reply: str, *substrings: str):
    for s in substrings:
        if s.lower() in reply.lower():
            raise TestFailure(f"Did NOT expect '{s}' in reply:\n{reply}")


async def run_tests():
    # Clean slate
    if os.path.exists("/tmp/him_test.db"):
        os.remove("/tmp/him_test.db")

    await init_db()
    rt = AgentRuntime()
    tid = 99999
    passed = 0
    failed = 0

    async def check(name: str, cmd: str, *expected: str, not_expected: tuple = ()):
        nonlocal passed, failed
        try:
            reply = await rt.process(cmd, tid)
            assert_contains(reply, *expected)
            if not_expected:
                assert_not_contains(reply, *not_expected)
            print(f"  PASS  {name}")
            passed += 1
        except TestFailure as e:
            print(f"  FAIL  {name}: {e}")
            failed += 1
        except Exception as e:
            print(f"  ERROR {name}: {type(e).__name__}: {e}")
            failed += 1

    print("=== Slash Command Tests ===\n")

    # Help
    await check("help", "/help", "commands", "/add", "/inventory")
    await check("start", "/start", "commands")

    # Add items
    await check("add eggs", "/add eggs 5 fridge", "eggs", "5")
    await check("add milk", "/add milk 2 fridge", "milk", "2")
    await check("add butter", "/add butter 1 pantry", "butter", "1")
    await check("add rice", "/add rice 3 pantry", "rice", "3")

    # Inventory
    await check("full inventory", "/inventory", "eggs", "milk", "butter", "rice", "fridge", "pantry")

    # Search
    await check("search eggs", "/search eggs", "eggs", not_expected=("milk", "butter"))
    await check("search miss", "/search xyz", "no items")

    # Update
    await check("update eggs", "/update eggs 10", "updated", "eggs", "10")
    await check("update missing", "/update nonexistent 5", "error", "not found")

    # Duplicate add (should merge)
    await check("add more eggs", "/add eggs 2 fridge", "updated", "12")

    # Delete
    await check("delete butter", "/delete butter", "deleted", "butter")
    await check("delete missing", "/delete nonexistent", "error", "not found")

    # Inventory after changes
    await check("inventory post-delete", "/inventory", "eggs", "milk", "rice",
                not_expected=("butter",))

    # Status
    await check("status", "/status", "low stock", "budget")

    # Budget
    await check("get budget", "/budget", "350", "eur")
    await check("set budget", "/budget 500", "500")
    await check("verify budget", "/budget", "500")

    # Spending
    await check("spending", "/spending", "spending")

    # Shopping list
    await check("shopping list", "/shopping_list", "low stock")

    # Add with expiry-relevant item
    await check("add perishable", "/add yogurt 1 fridge", "yogurt")

    print("\n=== Slash Parse Edge Cases ===\n")

    # Edge: no quantity
    await check("add no qty", "/add bread", "bread")

    # Edge: unknown command falls through
    reply = await rt.process("/unknown_cmd", tid)
    if reply is not None:
        # Should either be handled gracefully or fall through to NL
        print(f"  INFO  /unknown_cmd -> {reply[:60]}...")

    # Edge: empty after slash
    reply = await rt.process("/", tid)
    print(f"  INFO  / alone -> {reply[:60] if reply else 'None'}...")

    print(f"\n{'='*40}")
    print(f"Results: {passed} passed, {failed} failed")
    print(f"{'='*40}")

    # Cleanup
    os.remove("/tmp/him_test.db")

    return failed == 0


if __name__ == "__main__":
    ok = asyncio.run(run_tests())
    sys.exit(0 if ok else 1)
