"""
市场扫描器
定期扫描热门市场，识别可疑钱包并生成预警
"""
import asyncio
from datetime import datetime
from typing import List, Optional, Dict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config.settings import get_settings
from src.api.polymarket_client import polymarket_client
from src.api.models import Market, Holder, Alert as AlertModel
from src.services.wallet_analyzer import wallet_analyzer
from src.core.radar_scorer import radar_scorer
from src.db.models import Alert, Market as MarketDB, ScanJob
from src.db.database import get_session
from src.db.cache import cache
from src.utils.logger import get_logger, print_scan_result, print_alert

logger = get_logger(__name__)
settings = get_settings()


class MarketScanner:
    """市场扫描器"""

    def __init__(self):
        self.client = polymarket_client
        self.analyzer = wallet_analyzer
        self.is_running = False
        self._scan_task: Optional[asyncio.Task] = None

    async def start(self):
        """启动扫描器"""
        if self.is_running:
            logger.warning("⚠️ 扫描器已在运行")
            return

        self.is_running = True
        self._scan_task = asyncio.create_task(self._scan_loop())
        logger.info("✅ 市场扫描器已启动")

    async def stop(self):
        """停止扫描器"""
        self.is_running = False
        if self._scan_task:
            self._scan_task.cancel()
            try:
                await self._scan_task
            except asyncio.CancelledError:
                pass
        logger.info("⏹️ 市场扫描器已停止")

    async def _scan_loop(self):
        """扫描循环 - 定时扫描热门市场"""
        while self.is_running:
            try:
                await self.scan_hot_markets()
            except Exception as e:
                logger.error(f"❌ 扫描出错: {e}")

            # 等待下一次扫描
            await asyncio.sleep(settings.scan_interval_seconds)

    async def scan_hot_markets(self) -> Dict:
        """扫描热门市场，分析持仓者钱包"""
        logger.info("🔍 开始扫描热门市场...")

        # 记录扫描任务
        scan_job = await self._create_scan_job("hot_markets")

        try:
            # 获取热门市场（按交易量降序，获取更多以便过滤后还有足够的市场）
            markets = await self.client.get_markets(
                limit=500,
                active=True,
                order="-volume"  # 降序：交易量从大到小
            )

            if not markets:
                logger.warning("⚠️ 未获取到市场数据")
                return {"markets": 0, "wallets": 0, "alerts": 0}

            # 过滤掉不适合分析的市场
            filtered_markets = []
            skipped_reasons = {"up_or_down": 0, "too_short": 0, "closed": 0, "ended": 0}
            now = datetime.utcnow()

            for m in markets:
                question_lower = m.question.lower()

                # 跳过短期价格预测市场（holders API 返回空）
                if "up or down" in question_lower:
                    skipped_reasons["up_or_down"] += 1
                    continue

                # 跳过标题太短的市场
                if len(m.question) < 15:
                    skipped_reasons["too_short"] += 1
                    continue

                # 跳过已关闭的市场
                if m.closed:
                    skipped_reasons["closed"] += 1
                    continue

                # 跳过已结束的市场（根据结束日期判断）
                if m.end_date_iso:
                    try:
                        # 解析日期，支持多种格式:
                        # - "2025-12-31" (纯日期)
                        # - "2025-12-31T23:59:59Z" (ISO 格式)
                        date_str = m.end_date_iso
                        if "T" in date_str:
                            date_part = date_str.split("T")[0]
                        else:
                            date_part = date_str[:10]  # 取前10个字符 YYYY-MM-DD

                        end_date = datetime.strptime(date_part, "%Y-%m-%d")
                        if end_date < now:
                            skipped_reasons["ended"] += 1
                            continue
                    except Exception:
                        pass  # 解析失败则不过滤

                filtered_markets.append(m)

                # 最多取前50个有效市场
                if len(filtered_markets) >= settings.hot_markets_limit:
                    break

            total_skipped = sum(skipped_reasons.values())
            logger.info(
                f"📊 获取到 {len(filtered_markets)} 个有效市场 "
                f"（跳过 {total_skipped} 个: {skipped_reasons['up_or_down']} 短期, "
                f"{skipped_reasons['ended']} 已结束, {skipped_reasons['closed']} 已关闭）"
            )

            if not filtered_markets:
                logger.warning("⚠️ 没有找到有效市场，本轮跳过")
                return {"markets": 0, "wallets": 0, "alerts": 0}

            total_wallets_scanned = 0
            total_alerts = 0
            markets_with_holders = 0

            for i, market in enumerate(filtered_markets):
                try:
                    # 保存市场信息
                    await self._save_market(market)

                    # 获取市场持有者
                    holders = await self.client.get_holders(
                        market.condition_id,
                        limit=settings.holders_limit
                    )

                    if not holders:
                        logger.debug(f"市场无持仓者: {market.question[:30]}...")
                        continue

                    markets_with_holders += 1
                    logger.info(f"📍 [{markets_with_holders}] {market.question[:40]}... ({len(holders)} 持仓者)")

                    # 分析每个持有者
                    for idx, holder in enumerate(holders, 1):
                        # 检查是否已扫描过（需要 Redis）
                        if await cache.is_wallet_scanned(holder.address):
                            continue

                        # 显示进度（可配置）
                        if settings.show_scan_progress:
                            logger.info(f"    🔎 [{idx}/{len(holders)}] 分析钱包 {holder.address[:16]}...")

                        # 分析钱包
                        profile = await self.analyzer.analyze_wallet(holder.address)

                        if profile:
                            total_wallets_scanned += 1

                            # 先保存钱包到数据库（确保外键约束满足）
                            async with get_session() as session:
                                await self.analyzer.save_wallet_to_db(profile, session)
                                await session.commit()

                            # 检查是否需要生成预警
                            if profile.radar_score >= settings.alert_level3_score:
                                alert = await self._create_alert(
                                    profile=profile,
                                    market=market,
                                    holder=holder
                                )
                                if alert:
                                    total_alerts += 1
                                    # 打印预警信息到终端
                                    print_alert(
                                        level=alert.level,
                                        wallet=profile.address,
                                        market=market.question,
                                        score=profile.radar_score
                                    )

                        # 标记已扫描
                        await cache.add_scanned_wallet(holder.address)

                        # 避免请求过快
                        await asyncio.sleep(0.1)

                except Exception as e:
                    logger.warning(f"⚠️ 扫描市场出错: {market.question[:30]}... - {e}")
                    continue

            # 更新扫描任务
            await self._complete_scan_job(
                scan_job.id,
                markets_scanned=len(filtered_markets),
                wallets_scanned=total_wallets_scanned,
                alerts_generated=total_alerts
            )

            # 打印扫描结果
            print_scan_result(
                markets=markets_with_holders,
                wallets=total_wallets_scanned,
                alerts=total_alerts
            )

            return {
                "markets": len(filtered_markets),
                "wallets": total_wallets_scanned,
                "alerts": total_alerts
            }

        except Exception as e:
            logger.error(f"❌ 扫描失败: {e}")
            await self._fail_scan_job(scan_job.id, str(e))
            raise

    async def scan_single_market(self, condition_id: str) -> Dict:
        """扫描单个市场"""
        logger.info(f"扫描市场: {condition_id}")

        # 获取市场信息
        markets = await self.client.get_markets(limit=100, active=True)
        market = next((m for m in markets if m.condition_id == condition_id), None)

        if not market:
            logger.warning(f"未找到市场: {condition_id}")
            return {"wallets": 0, "alerts": 0}

        # 获取持有者
        holders = await self.client.get_holders(condition_id, limit=settings.holders_limit)

        results = {
            "market": market.question,
            "wallets_scanned": 0,
            "alerts": []
        }

        for holder in holders:
            profile = await self.analyzer.analyze_wallet(holder.address, force_refresh=True)

            if profile:
                results["wallets_scanned"] += 1

                if profile.radar_score >= settings.alert_level3_score:
                    alert = await self._create_alert(
                        profile=profile,
                        market=market,
                        holder=holder
                    )
                    if alert:
                        results["alerts"].append({
                            "wallet": profile.address,
                            "score": profile.radar_score,
                            "level": alert.level
                        })

            await asyncio.sleep(0.1)

        return results

    async def _create_alert(
        self,
        profile,
        market: Market,
        holder: Holder
    ) -> Optional[Alert]:
        """创建预警"""
        from src.core.radar_scorer import WalletFeatures

        # 计算预警级别
        features = WalletFeatures(
            address=profile.address,
            wallet_age_hours=(datetime.utcnow() - profile.first_trade).total_seconds() / 3600 if profile.first_trade else 24,
            first_trade_delay_hours=0.5,
            unique_markets=profile.unique_markets,
            total_trades=profile.total_trades,
            total_volume=profile.total_volume,
            avg_trade_size=profile.avg_trade_size,
            max_trade_size=profile.max_trade_size,
            win_rate=profile.win_rate,
            profitable_trades=0,
            losing_trades=0,
            total_pnl=0,
            wc_tx_ratio=0.1
        )

        level = radar_scorer.get_alert_level(profile.radar_score, features)

        if level == 0:
            return None

        # 获取最近的交易活动
        activities = await self.client.get_activity(
            user=profile.address,
            market=market.condition_id,
            limit=1
        )

        action = "BUY"
        amount = holder.position_size
        price = 0.5

        if activities:
            action = activities[0].side.value if activities[0].side else "BUY"
            amount = activities[0].usdc_size
            price = activities[0].price or 0.5

        # 保存到数据库
        async with get_session() as session:
            alert = Alert(
                level=level,
                wallet_address=profile.address,
                condition_id=market.condition_id,
                market_title=market.question,
                action=action,
                amount=amount,
                price=price,
                radar_score=profile.radar_score,
                wallet_age_hours=features.wallet_age_hours,
                wallet_tags=profile.tags,
                is_sent=False
            )
            session.add(alert)
            await session.commit()

            # 添加到预警队列
            await cache.add_to_alert_queue({
                "id": alert.id,
                "level": level,
                "wallet": profile.address,
                "market": market.question,
                "action": action,
                "amount": amount,
                "score": profile.radar_score,
                "tags": profile.tags
            })

            logger.info(
                f"生成 {level} 级预警: {profile.address[:10]}... "
                f"评分={profile.radar_score} 市场={market.question[:30]}..."
            )

            return alert

    async def _save_market(self, market: Market):
        """保存市场信息到数据库"""
        async with get_session() as session:
            result = await session.execute(
                select(MarketDB).where(MarketDB.condition_id == market.condition_id)
            )
            existing = result.scalar_one_or_none()

            if existing:
                existing.volume = market.volume
                existing.liquidity = market.liquidity
                existing.is_active = market.active
                existing.is_closed = market.closed
            else:
                db_market = MarketDB(
                    condition_id=market.condition_id,
                    market_id=market.id,
                    question=market.question,
                    slug=market.slug,
                    volume=market.volume,
                    liquidity=market.liquidity,
                    is_active=market.active,
                    is_closed=market.closed,
                    tokens=[{"token_id": t.token_id, "outcome": t.outcome} for t in market.tokens]
                )
                session.add(db_market)

    async def _create_scan_job(self, job_type: str) -> ScanJob:
        """创建扫描任务记录"""
        async with get_session() as session:
            job = ScanJob(
                job_type=job_type,
                status="running",
                started_at=datetime.utcnow()  # 使用不带时区的 UTC 时间
            )
            session.add(job)
            await session.commit()
            await session.refresh(job)
            return job

    async def _complete_scan_job(
        self,
        job_id: int,
        markets_scanned: int,
        wallets_scanned: int,
        alerts_generated: int
    ):
        """完成扫描任务"""
        async with get_session() as session:
            result = await session.execute(
                select(ScanJob).where(ScanJob.id == job_id)
            )
            job = result.scalar_one_or_none()
            if job:
                job.status = "completed"
                job.completed_at = datetime.utcnow()  # 使用不带时区的 UTC 时间
                job.markets_scanned = markets_scanned
                job.wallets_scanned = wallets_scanned
                job.alerts_generated = alerts_generated

    async def _fail_scan_job(self, job_id: int, error: str):
        """标记扫描任务失败"""
        async with get_session() as session:
            result = await session.execute(
                select(ScanJob).where(ScanJob.id == job_id)
            )
            job = result.scalar_one_or_none()
            if job:
                job.status = "failed"
                job.error_message = error


# 创建全局扫描器实例
market_scanner = MarketScanner()
