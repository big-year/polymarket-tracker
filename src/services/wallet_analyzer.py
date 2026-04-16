"""
钱包分析服务
负责获取钱包数据、计算特征、评分并存储
"""
from datetime import datetime
from typing import Optional, List, Dict
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.polymarket_client import polymarket_client
from src.api.models import Activity, Position, WalletProfile
from src.core.radar_scorer import RadarScorer, WalletFeatures, WalletTag, radar_scorer
from src.db.models import Wallet, WalletActivity, WalletPosition
from src.db.database import get_session
from src.db.cache import cache
from src.utils.logger import get_logger

logger = get_logger(__name__)


class WalletAnalyzer:
    """钱包分析器"""

    def __init__(self):
        self.client = polymarket_client
        self.scorer = radar_scorer

    async def analyze_wallet(
        self,
        address: str,
        force_refresh: bool = False,
        max_activities: int = 500
    ) -> Optional[WalletProfile]:
        """
        分析钱包并返回完整档案

        Args:
            address: 钱包地址
            force_refresh: 是否强制刷新（忽略缓存）
            max_activities: 最多获取的交易数量（避免超时）
        """
        address = address.lower()

        # 检查缓存
        if not force_refresh:
            cached = await cache.get_wallet_profile(address)
            if cached:
                logger.debug(f"从缓存获取钱包档案: {address[:10]}...")
                return WalletProfile(**cached)

        # 获取交易活动（限制数量，避免超时）
        activities = await self.client.get_activity(
            user=address,
            limit=max_activities,
            sort_by="TIMESTAMP",
            sort_direction="DESC"  # 获取最近的交易
        )
        if not activities:
            logger.info(f"钱包无交易记录: {address[:10]}...")
            return None

        # 筛选交易类型活动
        trades = [a for a in activities if a.type.value == "TRADE"]
        if not trades:
            logger.info(f"钱包无交易记录: {address[:10]}...")
            return None

        # 判断是否获取了完整历史
        # 如果返回数量等于请求的最大数量，说明可能还有更多历史记录
        is_full_history = len(activities) < max_activities
        analyzed_trades = len(trades)

        # 获取当前持仓
        positions = await self.client.get_positions(address)

        # 计算特征
        features = self._calculate_features(address, trades, positions)

        # 计算评分
        radar_score = self.scorer.calculate_radar_score(features)
        tags = self.scorer.get_wallet_tags(features)

        # 计算详细 PnL（基于持仓）
        pnl_info = self._calculate_pnl(positions)

        # 按时间排序找到分析范围内的首次交易
        trades_sorted = sorted(trades, key=lambda x: x.timestamp)
        first_trade_in_range = datetime.utcfromtimestamp(trades_sorted[0].timestamp) if trades_sorted else None

        # 构建钱包档案
        profile = WalletProfile(
            address=address,
            first_seen=first_trade_in_range,
            first_trade=first_trade_in_range,
            total_trades=features.total_trades,
            unique_markets=features.unique_markets,
            total_volume=features.total_volume,
            avg_trade_size=features.avg_trade_size,
            max_trade_size=features.max_trade_size,
            win_rate=features.win_rate,
            radar_score=radar_score,
            tags=[t.value for t in tags],
            last_updated=datetime.utcnow(),
            # PnL 信息
            total_pnl=pnl_info["total_pnl"],
            realized_pnl=pnl_info["realized_pnl"],
            unrealized_pnl=pnl_info["unrealized_pnl"],
            profitable_positions=pnl_info["profitable_positions"],
            losing_positions=pnl_info["losing_positions"],
            current_positions=pnl_info["current_positions"],
            # 分析范围
            analyzed_trades=analyzed_trades,
            is_full_history=is_full_history
        )

        # 缓存结果
        await cache.set_wallet_profile(address, profile.model_dump(mode='json'))

        return profile

    def _calculate_features(
        self,
        address: str,
        trades: List[Activity],
        positions: List[Position]
    ) -> WalletFeatures:
        """
        计算钱包特征

        注意：如果交易数量被限制，首次交易时间可能不准确，
        但对于快速扫描场景可以接受，因为我们主要关注近期活跃的钱包
        """
        now = datetime.utcnow().timestamp()

        # 按时间排序
        trades_sorted = sorted(trades, key=lambda x: x.timestamp)

        # 首次交易时间
        first_trade_ts = trades_sorted[0].timestamp
        last_trade_ts = trades_sorted[-1].timestamp

        # 钱包年龄（以首次交易为准）
        wallet_age_hours = (now - first_trade_ts) / 3600

        # 首次交易延迟（假设钱包创建时间约等于首次交易时间前一点）
        # 由于无法直接获取钱包创建时间，使用首次交易作为近似
        first_trade_delay_hours = 0.5  # 假设默认延迟

        # 活跃时长
        active_duration = last_trade_ts - first_trade_ts
        if active_duration > 0:
            wc_tx_ratio = first_trade_delay_hours / (active_duration / 3600)
        else:
            wc_tx_ratio = 0

        # 唯一市场数
        unique_markets = len(set(t.condition_id for t in trades_sorted))

        # 交易统计
        total_trades = len(trades_sorted)
        usdc_sizes = [t.usdc_size for t in trades_sorted if t.usdc_size > 0]
        total_volume = sum(usdc_sizes)
        avg_trade_size = total_volume / len(usdc_sizes) if usdc_sizes else 0
        max_trade_size = max(usdc_sizes) if usdc_sizes else 0

        # 计算胜率和盈亏（基于持仓数据）
        win_rate = None
        profitable_trades = 0
        losing_trades = 0
        total_pnl = 0

        if positions:
            for pos in positions:
                total_pnl += pos.cash_pnl
                if pos.percent_pnl > 0:
                    profitable_trades += 1
                elif pos.percent_pnl < 0:
                    losing_trades += 1

            total_closed = profitable_trades + losing_trades
            if total_closed > 0:
                win_rate = profitable_trades / total_closed

        return WalletFeatures(
            address=address,
            wallet_age_hours=wallet_age_hours,
            first_trade_delay_hours=first_trade_delay_hours,
            unique_markets=unique_markets,
            total_trades=total_trades,
            total_volume=total_volume,
            avg_trade_size=avg_trade_size,
            max_trade_size=max_trade_size,
            win_rate=win_rate,
            profitable_trades=profitable_trades,
            losing_trades=losing_trades,
            total_pnl=total_pnl,
            wc_tx_ratio=wc_tx_ratio
        )

    def _calculate_pnl(self, positions: List[Position]) -> dict:
        """计算详细的 PnL 信息"""
        total_pnl = 0
        realized_pnl = 0
        unrealized_pnl = 0
        profitable_positions = 0
        losing_positions = 0

        for pos in positions:
            # 未实现盈亏 = 当前价值 - 初始价值
            unrealized_pnl += pos.current_value - pos.initial_value

            # 已实现盈亏（如果有）
            if pos.realized_pnl:
                realized_pnl += pos.realized_pnl

            # 总盈亏 (cash_pnl 是 API 提供的总 PnL)
            total_pnl += pos.cash_pnl

            # 统计盈利/亏损持仓
            if pos.percent_pnl > 0:
                profitable_positions += 1
            elif pos.percent_pnl < 0:
                losing_positions += 1

        return {
            "total_pnl": total_pnl,
            "realized_pnl": realized_pnl,
            "unrealized_pnl": unrealized_pnl,
            "profitable_positions": profitable_positions,
            "losing_positions": losing_positions,
            "current_positions": len(positions)
        }

    async def save_wallet_to_db(self, profile: WalletProfile, session: AsyncSession) -> Wallet:
        """保存钱包档案到数据库"""
        # 检查是否已存在
        result = await session.execute(
            select(Wallet).where(Wallet.address == profile.address)
        )
        wallet = result.scalar_one_or_none()

        if wallet:
            # 更新现有记录
            wallet.first_seen = profile.first_seen
            wallet.first_trade = profile.first_trade
            wallet.total_trades = profile.total_trades
            wallet.unique_markets = profile.unique_markets
            wallet.total_volume = profile.total_volume
            wallet.avg_trade_size = profile.avg_trade_size
            wallet.max_trade_size = profile.max_trade_size
            wallet.win_rate = profile.win_rate
            wallet.radar_score = profile.radar_score
            wallet.tags = profile.tags
        else:
            # 创建新记录
            wallet = Wallet(
                address=profile.address,
                first_seen=profile.first_seen,
                first_trade=profile.first_trade,
                total_trades=profile.total_trades,
                unique_markets=profile.unique_markets,
                total_volume=profile.total_volume,
                avg_trade_size=profile.avg_trade_size,
                max_trade_size=profile.max_trade_size,
                win_rate=profile.win_rate,
                radar_score=profile.radar_score,
                tags=profile.tags,
            )
            session.add(wallet)

        return wallet

    async def save_activities_to_db(
        self,
        address: str,
        activities: List[Activity],
        session: AsyncSession
    ):
        """保存交易活动到数据库"""
        for activity in activities:
            # 检查是否已存在（通过 transaction_hash）
            if activity.transaction_hash:
                result = await session.execute(
                    select(WalletActivity).where(
                        WalletActivity.transaction_hash == activity.transaction_hash
                    )
                )
                if result.scalar_one_or_none():
                    continue

            record = WalletActivity(
                wallet_address=address,
                timestamp=datetime.utcfromtimestamp(activity.timestamp),
                condition_id=activity.condition_id,
                market_title=activity.title,
                trade_type=activity.type.value,
                side=activity.side.value if activity.side else None,
                size=activity.size,
                usdc_size=activity.usdc_size,
                price=activity.price,
                outcome=activity.outcome,
                transaction_hash=activity.transaction_hash
            )
            session.add(record)

    async def get_wallet_from_db(self, address: str) -> Optional[Wallet]:
        """从数据库获取钱包"""
        async with get_session() as session:
            result = await session.execute(
                select(Wallet).where(Wallet.address == address.lower())
            )
            return result.scalar_one_or_none()

    async def get_high_score_wallets(
        self,
        min_score: float = 50,
        limit: int = 100
    ) -> List[Wallet]:
        """获取高分钱包列表"""
        async with get_session() as session:
            result = await session.execute(
                select(Wallet)
                .where(Wallet.radar_score >= min_score)
                .order_by(Wallet.radar_score.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def get_watched_wallets(self) -> List[Wallet]:
        """获取关注的钱包列表"""
        async with get_session() as session:
            result = await session.execute(
                select(Wallet)
                .where(Wallet.is_watched == True)
                .order_by(Wallet.radar_score.desc())
            )
            return list(result.scalars().all())

    async def watch_wallet(self, address: str, watch: bool = True) -> bool:
        """设置钱包关注状态"""
        async with get_session() as session:
            result = await session.execute(
                update(Wallet)
                .where(Wallet.address == address.lower())
                .values(is_watched=watch)
            )
            return result.rowcount > 0


# 创建全局分析器实例
wallet_analyzer = WalletAnalyzer()
