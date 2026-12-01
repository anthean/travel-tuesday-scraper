#!/usr/bin/env python3 -I
"""Quick one-shot test of the scraper — runs one check then exits."""

import asyncio
import json
import re
import random
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).parent))

ROUTES = [
    {"kayak": "LAX-TYO", "label": "LAX → Tokyo", "target": 1300},
    {"kayak": "LAX-SGN", "label": "LAX → HCMC", "target": 1100},
    {"kayak": "LAX-CXR", "label": "LAX → Nha Trang", "target": 1600},
]
DATES = ("2027-03-15", "2027-03-22")
PASSENGERS = 2
CHASE_CPP = 0.015


def build_kayak_url(route_code, depart, ret):
    return (
        f"https://www.kayak.com/flights/{route_code}/{depart}/{ret}"
        f"/{PASSENGERS}adults?sort=price_a&fs=stops=-2"
    )


async def extract_prices(page) -> list[int]:
    content = await page.content()
    raw = re.findall(r'\$\s*(\d{1,2},?\d{3})', content)
    prices = []
    for p in raw:
        try:
            val = int(p.replace(',', ''))
            if 300 <= val <= 20000:
                prices.append(val)
        except ValueError:
            pass
    return sorted(set(prices))


async def test():
    from playwright.async_api import async_playwright

    print("=" * 60)
    print("  SCRAPER TEST — one check, then exit")
    print(f"  Date window: {DATES[0]} → {DATES[1]}  |  {PASSENGERS} pax")
    print("=" * 60)

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            viewport={"width": 1366, "height": 768},
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="en-US",
            timezone_id="America/Los_Angeles",
        )
        await context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', { get: () => undefined });"
        )

        results = []
        for route in ROUTES:
            url = build_kayak_url(route["kayak"], DATES[0], DATES[1])
            print(f"\n  Checking {route['label']}...")
            print(f"    URL: {url}")

            page = await context.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                print("    Page loaded. Waiting for prices...")

                prices = []
                for attempt in range(5):
                    await asyncio.sleep(4)
                    prices = await extract_prices(page)
                    if prices:
                        break
                    print(f"    Attempt {attempt + 1}/5 — no prices yet, waiting...")

                if not prices:
                    # Try waiting for specific Kayak elements
                    try:
                        await page.wait_for_selector(
                            "[class*='price'], [class*='Price'], [data-resultid], .nrc6-price-section",
                            timeout=15000,
                        )
                        await asyncio.sleep(3)
                        prices = await extract_prices(page)
                    except Exception:
                        pass

                if prices:
                    cheapest = prices[0]
                    pts = round(cheapest / CHASE_CPP)
                    target_status = "✓ BELOW TARGET!" if cheapest <= route["target"] else f"+${cheapest - route['target']:,} above target"
                    print(f"    ✅ Found {len(prices)} prices")
                    print(f"    💰 Cheapest: ${cheapest:,} (for {PASSENGERS} pax)")
                    print(f"    💳 Chase Reserve: {pts:,} points")
                    print(f"    🎯 Target ${route['target']:,}: {target_status}")
                    print(f"    📊 Price range: ${prices[0]:,} — ${prices[-1]:,}")
                    results.append({"route": route["label"], "price": cheapest, "status": "OK"})
                else:
                    # Grab page title to diagnose
                    title = await page.title()
                    print(f"    ❌ No prices found. Page title: {title}")
                    # Check for CAPTCHA or block
                    content = await page.content()
                    if "captcha" in content.lower() or "verify" in content.lower():
                        print("    ⚠️  CAPTCHA detected — run without --headless to solve it")
                    elif "no results" in content.lower():
                        print("    ⚠️  Kayak returned no results for this search")
                    else:
                        # Save page for debugging
                        debug_file = Path(__file__).parent / f"debug_{route['kayak']}.html"
                        debug_file.write_text(content[:50000])
                        print(f"    📝 Saved page HTML to {debug_file.name} for debugging")
                    results.append({"route": route["label"], "price": None, "status": "FAILED"})

            except Exception as e:
                print(f"    ❌ Error: {e}")
                results.append({"route": route["label"], "price": None, "status": f"ERROR: {e}"})
            finally:
                await page.close()

            await asyncio.sleep(random.uniform(2, 4))

        await browser.close()

    # Summary
    print("\n" + "=" * 60)
    print("  TEST RESULTS")
    print("=" * 60)
    ok = sum(1 for r in results if r["price"])
    for r in results:
        icon = "✅" if r["price"] else "❌"
        price = f"${r['price']:,}" if r["price"] else r["status"]
        print(f"  {icon} {r['route']:<25s}  {price}")
    print(f"\n  {ok}/{len(results)} routes returned prices.")
    if ok == len(results):
        print("  🎉 Scraper is working! Run the full scraper with:")
        print("     cd ~/travel-scraper && source .venv/bin/activate")
        print("     python3 -I scraper.py")
    elif ok > 0:
        print("  ⚠️  Partial success. Some routes may need tweaking.")
    else:
        print("  ⚠️  No prices found. Try running without --headless")
        print("     to see if Kayak is showing a CAPTCHA.")
    print()


if __name__ == "__main__":
    asyncio.run(test())
