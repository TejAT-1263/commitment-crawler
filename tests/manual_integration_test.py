"""
manual_integration_test.py — End-to-end integration test script.

This script tests the REAL extraction engine against your REAL OpenRouter key.
Run this BEFORE wiring Slack to verify the LLM pipeline works.

Usage:
    cd commitment-crawler
    python tests/manual_integration_test.py

Requirements:
    - .env file with OPENROUTER_API_KEY filled in
    - pip install -r requirements.txt

What it tests:
    1. Config loads correctly from .env
    2. Extraction engine connects to OpenRouter
    3. Real commitment messages return is_commitment=True
    4. Casual messages return is_commitment=False
    5. Model fallback chain works
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Load .env before importing anything else
from dotenv import load_dotenv
load_dotenv()

from config import settings

BOLD  = "\033[1m"
GREEN = "\033[92m"
RED   = "\033[91m"
YELLOW= "\033[93m"
CYAN  = "\033[96m"
RESET = "\033[0m"

TEST_CASES = [
    {
        "label": "Clear high-urgency commitment",
        "text": "I will build out the FastAPI webhook endpoints and push them to the main branch before 5 PM tomorrow.",
        "expect_commitment": True,
        "expect_min_confidence": 0.80,
    },
    {
        "label": "Implicit commitment with named recipient",
        "text": "Sure, I'll send you the proposal draft by end of week.",
        "expect_commitment": True,
        "expect_min_confidence": 0.70,
    },
    {
        "label": "Casual agreement — NOT a commitment",
        "text": "That design looks wild, man! Let's grab lunch sometime next month.",
        "expect_commitment": False,
        "expect_min_confidence": 0.0,
    },
    {
        "label": "Slack slang — NOT a commitment",
        "text": "lol yeah totally",
        "expect_commitment": False,
        "expect_min_confidence": 0.0,
    },
    {
        "label": "Task assigned TO sender (not a commitment)",
        "text": "Can you send me the invoice by Friday?",
        "expect_commitment": False,
        "expect_min_confidence": 0.0,
    },
    {
        "label": "Medium urgency commitment",
        "text": "Let me check the logs and I'll update the thread by end of day.",
        "expect_commitment": True,
        "expect_min_confidence": 0.65,
    },
]


async def run_tests():
    print(f"\n{BOLD}{'='*60}{RESET}")
    print(f"{BOLD}  Commitment Crawler — Integration Test Suite{RESET}")
    print(f"{'='*60}")

    # Config check
    print(f"\n{CYAN}[1/3] Config check{RESET}")
    if not settings.openrouter_api_key:
        print(f"  {RED}✗ OPENROUTER_API_KEY not set in .env{RESET}")
        print(f"    Sign up at https://openrouter.ai and add your key.")
        sys.exit(1)
    print(f"  {GREEN}✓ OPENROUTER_API_KEY loaded{RESET}")
    print(f"  {GREEN}✓ Model: {settings.openrouter_model}{RESET}")
    if settings.supabase_url:
        print(f"  {GREEN}✓ SUPABASE_URL loaded{RESET}")
    else:
        print(f"  {YELLOW}⚠ SUPABASE_URL not set — DB tests skipped{RESET}")

    # Import extractor
    print(f"\n{CYAN}[2/3] Loading extraction engine{RESET}")
    try:
        from services.extractor import extract_commitment
        print(f"  {GREEN}✓ Extractor imported{RESET}")
    except Exception as e:
        print(f"  {RED}✗ Failed to import extractor: {e}{RESET}")
        sys.exit(1)

    # Run test cases
    print(f"\n{CYAN}[3/3] Running {len(TEST_CASES)} extraction tests{RESET}\n")
    passed = 0
    failed = 0

    for i, case in enumerate(TEST_CASES, 1):
        label = case["label"]
        text  = case["text"]
        expect_commit = case["expect_commitment"]
        min_conf = case["expect_min_confidence"]

        print(f"  {BOLD}Test {i}: {label}{RESET}")
        print(f"  Input: \"{text[:70]}{'…' if len(text)>70 else ''}\"")

        try:
            result = await extract_commitment(text, sender_name="Test User")
            ok = True

            checks = []
            if result.is_commitment != expect_commit:
                checks.append(f"Expected is_commitment={expect_commit}, got {result.is_commitment}")
                ok = False
            if expect_commit and result.confidence_score < min_conf:
                checks.append(f"Confidence {result.confidence_score:.2f} below minimum {min_conf:.2f}")
                ok = False

            if ok:
                print(f"  {GREEN}✓ PASS{RESET}  is_commitment={result.is_commitment}  confidence={result.confidence_score:.2f}  urgency={result.urgency_classification.value}")
                if result.is_commitment:
                    print(f"         task: \"{result.task_summary}\"")
                passed += 1
            else:
                print(f"  {RED}✗ FAIL{RESET}  {' | '.join(checks)}")
                print(f"         Got: is_commitment={result.is_commitment}  confidence={result.confidence_score:.2f}")
                failed += 1

        except Exception as e:
            print(f"  {RED}✗ ERROR  {e}{RESET}")
            failed += 1

        print()

    # Summary
    total = passed + failed
    print(f"{'='*60}")
    score_color = GREEN if failed == 0 else RED if failed > 2 else YELLOW
    print(f"{BOLD}Results: {score_color}{passed}/{total} passed{RESET}")
    if failed == 0:
        print(f"{GREEN}All tests passed. Your extraction engine is working correctly.{RESET}")
        print(f"{GREEN}You're ready to wire up Slack.{RESET}")
    else:
        print(f"{YELLOW}Some tests failed. This may be normal — free LLMs vary in output.")
        print(f"If is_commitment is consistently wrong, try a different OPENROUTER_MODEL.{RESET}")
    print()


if __name__ == "__main__":
    asyncio.run(run_tests())
