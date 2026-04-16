"""
修复脚本 - 为现有市场更新 event_slug
"""
import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx
from sqlalchemy import select, update
from config.settings import get_settings
from src.db.database import get_session
from src.db.models import Market
from src.utils.logger import setup_logger, get_logger

setup_logger()
logger = get_logger(__name__)
settings = get_settings()


async def fetch_markets_from_api(limit=100):
    """从 API 获取市场数据"""
    url = f"{settings.gamma_api_url}/markets"
    params = {
        "limit": limit,
        "active": "true",
        "closed": "false",
        "order": "-volume"
    }

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(url, params=params)
        return response.json()


async def update_event_slugs():
    """更新数据库中市场的 event_slug"""
    print("正在从 API 获取市场数据...")
    api_markets = await fetch_markets_from_api(limit=200)
    print(f"获取到 {len(api_markets)} 个市场")

    # 构建 condition_id -> event_slug 的映射
    slug_map = {}
    for item in api_markets:
        condition_id = item.get("conditionId") or item.get("condition_id")
        events = item.get("events", [])
        if condition_id and events and len(events) > 0:
            event_slug = events[0].get("slug")
            if event_slug:
                slug_map[condition_id] = event_slug

    print(f"构建了 {len(slug_map)} 个 event_slug 映射")

    # 更新数据库
    updated = 0
    async with get_session() as session:
        result = await session.execute(select(Market))
        markets = result.scalars().all()

        for market in markets:
            if market.condition_id in slug_map:
                new_slug = slug_map[market.condition_id]
                if market.event_slug != new_slug:
                    market.event_slug = new_slug
                    updated += 1
                    print(f"✅ 更新: {market.question[:40]}...")
                    print(f"   event_slug: {new_slug}")

    print()
    print("=" * 50)
    print(f"更新完成！共更新 {updated} 个市场")


if __name__ == "__main__":
    asyncio.run(update_event_slugs())
