"""
预警服务
处理预警的生成、查询和发送
"""
from datetime import datetime, timedelta
from typing import List, Optional, Dict
from sqlalchemy import select, update, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from config.settings import get_settings
from src.db.models import Alert, Wallet, Market
from src.db.database import get_session
from src.db.cache import cache
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class AlertService:
    """预警服务"""

    async def get_unsent_alerts(self, limit: int = 50) -> List[Alert]:
        """获取未发送的预警"""
        async with get_session() as session:
            result = await session.execute(
                select(Alert)
                .options(selectinload(Alert.market))  # 预加载 market 关系
                .where(Alert.is_sent == False)
                .order_by(Alert.level.asc(), Alert.created_at.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_recent_alerts(
        self,
        level: Optional[int] = None,
        hours: int = 24,
        limit: int = 50
    ) -> List[Alert]:
        """获取最近的预警"""
        since = datetime.utcnow() - timedelta(hours=hours)

        async with get_session() as session:
            query = (
                select(Alert)
                .options(selectinload(Alert.market))  # 预加载 market 关系
                .where(Alert.created_at >= since)
            )

            if level:
                query = query.where(Alert.level == level)

            query = query.order_by(Alert.created_at.desc()).limit(limit)

            result = await session.execute(query)
            return list(result.scalars().all())

    async def mark_alert_sent(self, alert_id: int) -> bool:
        """标记预警已发送"""
        async with get_session() as session:
            result = await session.execute(
                update(Alert)
                .where(Alert.id == alert_id)
                .values(
                    is_sent=True,
                    sent_at=datetime.utcnow()
                )
            )
            await session.commit()  # 显式提交
            return result.rowcount > 0

    async def mark_alerts_sent(self, alert_ids: List[int]) -> int:
        """批量标记预警已发送"""
        async with get_session() as session:
            result = await session.execute(
                update(Alert)
                .where(Alert.id.in_(alert_ids))
                .values(
                    is_sent=True,
                    sent_at=datetime.utcnow()
                )
            )
            await session.commit()  # 显式提交
            return result.rowcount

    async def get_alert_stats(self, hours: int = 24) -> Dict:
        """获取预警统计"""
        since = datetime.utcnow() - timedelta(hours=hours)

        async with get_session() as session:
            # 总数
            result = await session.execute(
                select(Alert).where(Alert.created_at >= since)
            )
            alerts = list(result.scalars().all())

            stats = {
                "total": len(alerts),
                "level_1": len([a for a in alerts if a.level == 1]),
                "level_2": len([a for a in alerts if a.level == 2]),
                "level_3": len([a for a in alerts if a.level == 3]),
                "sent": len([a for a in alerts if a.is_sent]),
                "pending": len([a for a in alerts if not a.is_sent])
            }

            return stats

    async def format_alert_message(self, alert: Alert) -> str:
        """格式化预警消息（用于 Telegram）"""
        from src.api.polymarket_client import polymarket_client

        level_emoji = {1: "🚨", 2: "⚠️", 3: "📢"}
        level_text = {1: "一级预警 - 高度可疑", 2: "二级预警 - 中度可疑", 3: "三级预警 - 值得关注"}

        emoji = level_emoji.get(alert.level, "📢")
        text = level_text.get(alert.level, "预警")

        # 格式化标签
        tags_str = ""
        if alert.wallet_tags:
            tag_emojis = {
                "ultra_new": "🔥超新",
                "new": "✨新",
                "sniper": "🎯狙击手",
                "whale": "🐋大户",
                "mega_whale": "💎巨鲸",
                "high_win_rate": "🏆高胜率",
                "flash_trader": "⚡闪电",
                "prophet": "🔮先知"
            }
            tags = [tag_emojis.get(t, t) for t in alert.wallet_tags]
            tags_str = " ".join(tags)

        # 时间格式化（UTC + 北京时间）
        utc_time = alert.created_at.strftime('%Y-%m-%d %H:%M:%S')
        beijing_time = (alert.created_at + timedelta(hours=8)).strftime('%Y-%m-%d %H:%M:%S')

        # 市场链接 - 从 API 获取 event_slug
        market_title = alert.market_title[:50] + ('...' if len(alert.market_title) > 50 else '')
        slug = None

        # 从 API 获取正确的 event_slug
        try:
            activities = await polymarket_client.get_activity(
                user=alert.wallet_address,
                market=alert.condition_id,
                limit=1
            )
            if activities:
                slug = activities[0].event_slug or activities[0].slug
        except Exception as e:
            logger.warning(f"获取 event_slug 失败: {e}")

        if slug:
            market_link = f'<a href="https://polymarket.com/event/{slug}">{market_title}</a>'
        else:
            market_link = market_title

        message = f"""
{emoji} <b>{text}</b>

<b>市场:</b> {market_link}
<b>钱包:</b> <code>{alert.wallet_address}</code>
<b>操作:</b> {alert.action} ${alert.amount:,.2f}
<b>价格:</b> {alert.price:.4f}

<b>钱包特征:</b>
• Radar 评分: <b>{alert.radar_score:.1f}</b>/100
• 钱包年龄: {alert.wallet_age_hours:.1f} 小时
• 标签: {tags_str if tags_str else '无'}

<b>时间:</b> {utc_time} UTC
<b>北京:</b> {beijing_time}
"""
        return message.strip()

    async def process_alert_queue(self, callback) -> int:
        """
        处理预警队列

        Args:
            callback: 发送预警的回调函数，签名 async def callback(alert_data: dict) -> bool
        """
        processed = 0

        while True:
            alert_data = await cache.get_from_alert_queue()
            if not alert_data:
                break

            try:
                success = await callback(alert_data)
                if success and "id" in alert_data:
                    await self.mark_alert_sent(alert_data["id"])
                processed += 1
            except Exception as e:
                logger.error(f"处理预警失败: {e}")
                # 重新放回队列
                await cache.add_to_alert_queue(alert_data)
                break

        return processed


# 创建全局服务实例
alert_service = AlertService()
