"""
debug_llm.py — Finds working free models on OpenRouter, then tests extraction.
Run: python debug_llm.py
"""
import asyncio, os, sys
os.environ.setdefault("LOGFIRE_IGNORE_NO_CONFIG", "1")
sys.path.insert(0, ".")

from dotenv import load_dotenv
load_dotenv()

from openai import AsyncOpenAI
from config import settings

# Current free models on OpenRouter (May 2026)
CANDIDATES = [
    "llama-3.1-8b-instant",
    "llama3-8b-8192",
    "llama-3.3-70b-versatile",
    "gemma2-9b-it",
    "mixtral-8x7b-32768",
]

TEST_MSG = 'I will send the report by Friday.'

async def try_model(client, model_name):
    try:
        response = await client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": "Reply with only a JSON object: {\"is_commitment\": true or false, \"confidence\": 0.0-1.0}"},
                {"role": "user", "content": f'Message: "{TEST_MSG}"'},
            ],
            temperature=0,
            max_tokens=100,
        )
        content = response.choices[0].message.content or ""
        return True, content[:120]
    except Exception as e:
        return False, str(e)[:100]

async def main():
    client = AsyncOpenAI(
        base_url="https://api.groq.com/openai/v1",
        api_key=settings.groq_api_key,
    )

    print(f"Testing {len(CANDIDATES)} candidate models...\n")
    working = []

    for model in CANDIDATES:
        ok, result = await try_model(client, model)
        status = "✓" if ok else "✗"
        short_name = model.split("/")[-1]
        print(f"  {status} {short_name}")
        print(f"    → {result}")
        if ok:
            working.append(model)

    print(f"\n{'='*50}")
    if working:
        print(f"Working free models ({len(working)}):")
        for m in working:
            print(f"  • {m}")
        print(f"\nRecommended primary: {working[0]}")
        print(f"\nPaste this into your .env:")
        print(f"  OPENROUTER_MODEL={working[0]}")
    else:
        print("No working models found. Check your API key.")

asyncio.run(main())
