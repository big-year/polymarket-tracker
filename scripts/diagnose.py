"""
全面诊断测试 - 检查市场数据和持仓者数据
"""
import asyncio
import sys
from pathlib import Path
from datetime import datetime

project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))


async def diagnose():
    from src.api.polymarket_client import polymarket_client

    print("=" * 70)
    print("  全面诊断测试")
    print("=" * 70)

    # 1. 获取市场数据
    print("\n[1] 获取市场列表...")
    markets = await polymarket_client.get_markets(limit=10, active=True, order="-volume")

    print(f"    获取到 {len(markets)} 个市场\n")

    for i, m in enumerate(markets[:5], 1):
        print(f"  市场 {i}: {m.question[:50]}...")
        print(f"    - condition_id: {m.condition_id[:40]}...")
        print(f"    - 交易量: ${m.volume:,.0f}")
        print(f"    - 流动性: ${m.liquidity:,.0f}")
        print(f"    - active: {m.active}")
        print(f"    - closed: {m.closed}")
        print(f"    - end_date_iso: {m.end_date_iso}")

        # 检查结束日期
        if m.end_date_iso:
            try:
                date_part = m.end_date_iso.split("T")[0] if "T" in m.end_date_iso else m.end_date_iso[:10]
                end_date = datetime.strptime(date_part, "%Y-%m-%d")
                now = datetime.utcnow()
                if end_date < now:
                    print(f"    ⚠️ 已过期! 结束日期: {date_part}, 当前: {now.strftime('%Y-%m-%d')}")
                else:
                    days_left = (end_date - now).days
                    print(f"    ✅ 未过期，还剩 {days_left} 天")
            except Exception as e:
                print(f"    ❌ 解析日期失败: {e}")

        # 获取持仓者
        print(f"\n    获取持仓者...")
        holders = await polymarket_client.get_holders(m.condition_id, limit=5)
        print(f"    持仓者数量: {len(holders)}")

        if holders:
            for h in holders[:3]:
                print(f"      - {h.address[:20]}... 持仓: {h.position_size:,.0f}")

        print()

    # 2. 测试一个已知有持仓者的市场
    print("\n" + "=" * 70)
    print("[2] 测试特定市场的持仓者 API")
    print("=" * 70)

    # 使用你之前测试成功的市场
    test_condition_id = "0x1cfde498b977cf83dd6a0276fb287de98dbeb79554c61368d074736730883ad8"
    print(f"\n  测试 condition_id: {test_condition_id[:40]}...")

    holders = await polymarket_client.get_holders(test_condition_id, limit=10)
    print(f"  持仓者数量: {len(holders)}")

    if holders:
        for h in holders[:5]:
            print(f"    - {h.address[:20]}... 持仓: {h.position_size:,.0f}")

    # 3. 检查原始 API 响应
    print("\n" + "=" * 70)
    print("[3] 检查原始 API 响应")
    print("=" * 70)

    import httpx
    async with httpx.AsyncClient(timeout=30.0) as client:
        # 检查 holders API 原始响应
        url = f"https://data-api.polymarket.com/holders?market={test_condition_id}&limit=3"
        print(f"\n  请求: {url}")

        response = await client.get(url)
        print(f"  状态码: {response.status_code}")
        print(f"  响应内容 (前500字符):")
        print(f"  {response.text[:500]}")


if __name__ == "__main__":
    asyncio.run(diagnose())
