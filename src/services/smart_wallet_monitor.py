"""
聪明钱包实时监控服务
监控高分钱包和用户关注的钱包，发现新交易时推送预警
支持 WebSocket 实时监控和 REST API 轮询两种模式
"""
import asyncio
from datetime import datetime
from typing import List, Dict, Optional, Set, Callable
from sqlalchemy import select, or_

from config.settings import get_settings
from src.api.polymarket_client import polymarket_client
from src.api.models import Activity
from src.db.database import get_session
from src.db.models import Wallet, SmartWalletTrade, UserSubscription
from src.db.cache import cache
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class SmartWalletMonitor:
    """聪明钱包监控器"""

    def __init__(self):
        self.client = polymarket_client
        self.is_running = False
        self._monitor_task: Optional[asyncio.Task] = None
        self._smart_wallet_callback = None  # 聪明钱包交易回调（推送到频道）
        self._followed_wallet_callback = None  # 关注钱包交易回调（推送给用户）
        self.monitor_interval = 30  # 监控间隔（秒）
        self._websocket_monitor = None  # WebSocket 监控器
        self._use_websocket = False  # 禁用 WebSocket（连接不稳定且无法获取交易者地址）

    def set_alert_callback(self, callback):
        """设置聪明钱包预警回调函数（推送到频道）"""
        self._smart_wallet_callback = callback

    def set_followed_wallet_callback(self, callback):
        """设置关注钱包交易回调函数（推送给关注者）"""
        self._followed_wallet_callback = callback

    async def _get_config_value(self, key: str, default: int) -> int:
        """获取系统配置值"""
        from src.services.config_service import config_service
        return await config_service.get_int(key, default)

    async def start(self):
        """启动监控器"""
        if self.is_running:
            logger.warning("⚠️ 聪明钱包监控器已在运行")
            return

        self.is_running = True

        # 尝试启动 WebSocket 监控
        if self._use_websocket:
            await self._start_websocket_monitor()

        # 启动轮询任务（作为 WebSocket 的补充或后备）
        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info("✅ 聪明钱包监控器已启动")

    async def _start_websocket_monitor(self):
        """启动 WebSocket 监控"""
        try:
            from src.services.websocket_monitor import websocket_monitor

            # 获取热门市场的 token IDs
            markets = await self.client.get_markets(limit=50, active=True, order="-volume")
            token_ids = []
            for m in markets:
                if m.tokens:
                    token_ids.extend([t.token_id for t in m.tokens if t.token_id])

            if token_ids:
                # 设置回调
                websocket_monitor.set_trade_callback(self._handle_websocket_trade)

                # 启动 WebSocket
                success = await websocket_monitor.start(token_ids[:100])  # 限制订阅数量
                if success:
                    self._websocket_monitor = websocket_monitor
                    logger.info(f"📡 WebSocket 已订阅 {len(token_ids[:100])} 个市场")
                else:
                    logger.warning("⚠️ WebSocket 启动失败，使用轮询模式")
        except Exception as e:
            logger.warning(f"⚠️ WebSocket 初始化失败: {e}，使用轮询模式")

    async def _handle_websocket_trade(self, trade_info: dict):
        """处理 WebSocket 交易消息"""
        try:
            # 获取交易者地址（WebSocket 可能不直接提供）
            # 这里需要通过其他方式获取，暂时跳过
            logger.debug(f"📡 WebSocket 交易: ${trade_info.get('size', 0):,.0f}")
        except Exception as e:
            logger.debug(f"处理 WebSocket 交易失败: {e}")

    async def stop(self):
        """停止监控器"""
        self.is_running = False

        # 停止 WebSocket 监控
        if self._websocket_monitor:
            await self._websocket_monitor.stop()
            self._websocket_monitor = None

        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        logger.info("⏹️ 聪明钱包监控器已停止")

    async def _monitor_loop(self):
        """监控循环"""
        while self.is_running:
            try:
                # 1. 检查聪明钱包（高分钱包）
                await self._check_smart_wallets()

                # 2. 检查用户关注的钱包
                await self._check_followed_wallets()
            except Exception as e:
                logger.error(f"❌ 监控出错: {e}")

            await asyncio.sleep(self.monitor_interval)

    async def _check_smart_wallets(self):
        """检查所有聪明钱包的最新交易"""
        # 从系统配置获取最低监控分数
        min_score = await self._get_config_value("smart_min_score", 50)

        # 获取需要监控的钱包
        wallets = await self._get_wallets_to_monitor(min_score)

        if not wallets:
            logger.debug("暂无需要监控的钱包")
            return

        logger.info(f"👀 监控 {len(wallets)} 个聪明钱包 (最低评分: {min_score})...")

        new_trades_count = 0

        for wallet in wallets:
            try:
                new_trades = await self._check_wallet_activity(wallet)
                if new_trades:
                    new_trades_count += len(new_trades)
                    for trade in new_trades:
                        await self._handle_new_trade(wallet, trade)

                # 避免请求过快
                await asyncio.sleep(0.2)

            except Exception as e:
                logger.warning(f"检查钱包 {wallet.address[:10]}... 出错: {e}")
                continue

        if new_trades_count > 0:
            logger.info(f"🔔 发现 {new_trades_count} 笔新交易")

    async def _get_wallets_to_monitor(self, min_score: int = 50) -> List[Wallet]:
        """获取需要监控的钱包列表"""
        async with get_session() as session:
            # 监控条件：高分钱包 或 用户关注的钱包
            result = await session.execute(
                select(Wallet)
                .where(
                    or_(
                        Wallet.radar_score >= min_score,
                        Wallet.is_watched == True
                    )
                )
                .order_by(Wallet.radar_score.desc())
                .limit(100)  # 限制监控数量，避免请求过多
            )
            return list(result.scalars().all())

    async def _check_wallet_activity(self, wallet: Wallet) -> List[Activity]:
        """检查钱包的最新活动，返回新交易列表"""
        # 获取最近的交易
        activities = await self.client.get_activity(
            user=wallet.address,
            limit=10,
            sort_by="TIMESTAMP",
            sort_direction="DESC"
        )

        if not activities:
            return []

        # 获取上次检查的最新交易时间戳
        last_check_ts = await cache.get_wallet_last_check(wallet.address)

        # 首次监控该钱包，只记录时间戳，不推送历史交易
        if not last_check_ts:
            latest_ts = max(a.timestamp for a in activities)
            await cache.set_wallet_last_check(wallet.address, latest_ts)
            logger.debug(f"首次监控钱包 {wallet.address[:10]}...，记录时间戳，跳过历史交易")
            return []

        new_trades = []
        for activity in activities:
            # 只处理交易类型
            if activity.type.value != "TRADE":
                continue

            # 检查是否是新交易
            if activity.timestamp <= last_check_ts:
                break

            new_trades.append(activity)

        # 更新最后检查时间
        if activities:
            latest_ts = max(a.timestamp for a in activities)
            await cache.set_wallet_last_check(wallet.address, latest_ts)

        return new_trades

    async def _handle_new_trade(self, wallet: Wallet, trade: Activity):
        """处理聪明钱包新交易 - 保存并发送到频道"""
        # 从系统配置获取频道推送阈值
        channel_min_score = await self._get_config_value("channel_min_score", 50)
        channel_min_amount = await self._get_config_value("channel_min_amount", 100)

        # 保存到数据库（无论是否推送都保存）
        await self._save_trade(wallet, trade)

        # 检查是否满足频道推送条件
        if wallet.radar_score < channel_min_score:
            logger.debug(f"跳过频道推送: 评分 {wallet.radar_score} < {channel_min_score}")
            return

        if trade.usdc_size < channel_min_amount:
            logger.debug(f"跳过频道推送: 金额 ${trade.usdc_size} < ${channel_min_amount}")
            return

        # 构建预警消息
        alert_data = {
            "wallet_address": wallet.address,
            "radar_score": wallet.radar_score,
            "tags": wallet.tags or [],
            "trade": {
                "condition_id": trade.condition_id,
                "market": trade.title or trade.condition_id[:20],
                "slug": trade.event_slug or trade.slug,  # 优先使用 event_slug
                "side": trade.side.value if trade.side else "UNKNOWN",
                "usdc_size": trade.usdc_size,
                "size": trade.size,
                "price": trade.price,
                "outcome": trade.outcome,
                "timestamp": trade.timestamp
            }
        }

        logger.info(
            f"🚨 聪明钱包交易: {wallet.address[:10]}... "
            f"{'买入' if trade.side and trade.side.value == 'BUY' else '卖出'} "
            f"${trade.usdc_size:,.0f} @ {trade.title or trade.condition_id[:20]}..."
        )

        # 发送到频道
        if self._smart_wallet_callback:
            await self._smart_wallet_callback(alert_data)

    async def _check_followed_wallets(self):
        """检查用户关注的钱包"""
        # 获取所有用户关注的钱包地址及其阈值设置
        followed_wallets = await self._get_followed_wallets_with_thresholds()

        if not followed_wallets:
            return

        logger.debug(f"👀 检查 {len(followed_wallets)} 个用户关注的钱包...")

        for address, follower_info in followed_wallets.items():
            try:
                new_trades = await self._check_address_activity(address)
                if new_trades:
                    for trade in new_trades:
                        await self._handle_followed_wallet_trade(address, trade, follower_info)

                await asyncio.sleep(0.2)
            except Exception as e:
                logger.warning(f"检查关注钱包 {address[:10]}... 出错: {e}")
                continue

    async def _get_followed_wallets_with_thresholds(self) -> Dict[str, List[Dict]]:
        """获取所有用户关注的钱包，返回 {钱包地址: [{chat_id, min_amount}]}"""
        followed = {}

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.is_active == True)
            )
            subscribers = result.scalars().all()

            for sub in subscribers:
                if sub.watched_wallets:
                    for wallet_addr in sub.watched_wallets:
                        addr_lower = wallet_addr.lower()
                        if addr_lower not in followed:
                            followed[addr_lower] = []
                        followed[addr_lower].append({
                            "chat_id": sub.chat_id,
                            "min_amount": sub.follow_min_amount or 0
                        })

        return followed

    async def _check_address_activity(self, address: str) -> List[Activity]:
        """检查钱包地址的最新活动（用于关注钱包）"""
        activities = await self.client.get_activity(
            user=address,
            limit=10,
            sort_by="TIMESTAMP",
            sort_direction="DESC"
        )

        if not activities:
            return []

        # 使用不同的缓存 key 前缀，避免和聪明钱包监控冲突
        cache_key = f"followed_{address}"
        last_check_ts = await cache.get_wallet_last_check(cache_key)

        # 首次监控，只记录时间戳
        if not last_check_ts:
            latest_ts = max(a.timestamp for a in activities)
            await cache.set_wallet_last_check(cache_key, latest_ts)
            return []

        new_trades = []
        for activity in activities:
            if activity.type.value != "TRADE":
                continue
            if activity.timestamp <= last_check_ts:
                break
            new_trades.append(activity)

        if activities:
            latest_ts = max(a.timestamp for a in activities)
            await cache.set_wallet_last_check(cache_key, latest_ts)

        return new_trades

    async def _handle_followed_wallet_trade(self, address: str, trade: Activity, follower_info: List[Dict]):
        """处理关注钱包的新交易 - 推送给关注者（按阈值过滤）"""
        trade_amount = trade.usdc_size or 0

        # 过滤出满足阈值条件的关注者
        qualified_followers = []
        for info in follower_info:
            min_amount = info.get("min_amount", 0)
            if trade_amount >= min_amount:
                qualified_followers.append(info["chat_id"])
            else:
                logger.debug(
                    f"用户 {info['chat_id']} 阈值过滤: "
                    f"交易 ${trade_amount:.2f} < 设置阈值 ${min_amount:.2f}"
                )

        if not qualified_followers:
            logger.debug(f"关注钱包 {address[:10]}... 交易 ${trade_amount:.2f} 无符合阈值的关注者")
            return

        # 构建消息数据
        alert_data = {
            "wallet_address": address,
            "followers": qualified_followers,
            "trade": {
                "condition_id": trade.condition_id,
                "market": trade.title or trade.condition_id[:20],
                "slug": trade.event_slug or trade.slug,  # 优先使用 event_slug
                "side": trade.side.value if trade.side else "UNKNOWN",
                "usdc_size": trade.usdc_size,
                "size": trade.size,
                "price": trade.price,
                "outcome": trade.outcome,
                "timestamp": trade.timestamp
            }
        }

        logger.info(
            f"⭐ 关注钱包交易: {address[:10]}... "
            f"{'买入' if trade.side and trade.side.value == 'BUY' else '卖出'} "
            f"${trade.usdc_size:,.0f} (通知 {len(qualified_followers)}/{len(follower_info)} 个关注者)"
        )

        # 发送给符合条件的关注者
        if self._followed_wallet_callback:
            await self._followed_wallet_callback(alert_data)

    async def _save_trade(self, wallet: Wallet, trade: Activity):
        """保存交易记录到数据库"""
        async with get_session() as session:
            # 检查是否已存在
            if trade.transaction_hash:
                result = await session.execute(
                    select(SmartWalletTrade).where(
                        SmartWalletTrade.transaction_hash == trade.transaction_hash
                    )
                )
                if result.scalar_one_or_none():
                    return

            record = SmartWalletTrade(
                wallet_address=wallet.address,
                radar_score=wallet.radar_score,
                timestamp=datetime.utcfromtimestamp(trade.timestamp),
                condition_id=trade.condition_id,
                market_title=trade.title,
                side=trade.side.value if trade.side else None,
                size=trade.size,
                usdc_size=trade.usdc_size,
                price=trade.price,
                outcome=trade.outcome,
                transaction_hash=trade.transaction_hash,
                is_notified=True
            )
            session.add(record)

    async def get_recent_smart_trades(self, hours: int = 24, limit: int = 20) -> List[Dict]:
        """获取最近的聪明钱包交易"""
        async with get_session() as session:
            cutoff = datetime.utcnow().timestamp() - hours * 3600
            result = await session.execute(
                select(SmartWalletTrade)
                .where(SmartWalletTrade.timestamp >= datetime.utcfromtimestamp(cutoff))
                .order_by(SmartWalletTrade.timestamp.desc())
                .limit(limit)
            )
            trades = result.scalars().all()

            return [
                {
                    "wallet": t.wallet_address,
                    "score": t.radar_score,
                    "market": t.market_title,
                    "side": t.side,
                    "amount": t.usdc_size,
                    "price": t.price,
                    "time": t.timestamp
                }
                for t in trades
            ]

    async def get_monitor_stats(self) -> Dict:
        """获取监控统计"""
        wallets = await self._get_wallets_to_monitor()

        async with get_session() as session:
            # 统计今日交易
            today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
            result = await session.execute(
                select(SmartWalletTrade)
                .where(SmartWalletTrade.timestamp >= today_start)
            )
            today_trades = len(result.scalars().all())

        # WebSocket 状态
        ws_status = None
        if self._websocket_monitor:
            ws_status = await self._websocket_monitor.get_status()

        return {
            "monitored_wallets": len(wallets),
            "today_trades": today_trades,
            "is_running": self.is_running,
            "interval_seconds": self.monitor_interval,
            "websocket": ws_status
        }


# 创建全局监控器实例
smart_wallet_monitor = SmartWalletMonitor()
