#!/usr/bin/env python3
"""Quick smoke test for streaming service."""

import asyncio
import sys

sys.path.insert(0, "/Users/lukasz/finra")


async def main():
    from backend.services.whale_main_service import run_analysis_stream

    print("Starting stream test for NVDA...")
    count = 0
    async for line in run_analysis_stream("NVDA", 15.0):
        print(f"[{count:03d}] {line}")
        count += 1
        if count >= 10:
            print("=== First 10 lines received — streaming OK ===")
            break
    print(f"Total lines received: {count}")


asyncio.run(main())
