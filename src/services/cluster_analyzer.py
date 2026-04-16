"""
关联钱包分析服务（集群检测）
识别行为模式相似或资金关联的钱包群
"""
import asyncio
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Set, Tuple
from collections import defaultdict
from sqlalchemy import select

from config.settings import get_settings
from src.api.polymarket_client import polymarket_client
from src.api.models import Activity
from src.db.database import get_session
from src.db.models import Wallet
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class ClusterAnalyzer:
    """关联钱包分析器"""

    def __init__(self):
        self.client = polymarket_client
        # 协同交易时间窗口（秒）
        self.sync_trade_window = 300  # 5分钟内
        # 最小关联度阈值
        self.min_correlation = 0.5

    async def analyze_wallet_relations(self, address: str) -> Dict:
        """
        分析钱包的关联关系

        Returns:
            {
                "address": 目标钱包地址,
                "related_wallets": [关联钱包列表],
                "clusters": [所属集群],
                "correlation_score": 关联度评分,
                "analysis": 分析说明
            }
        """
        address = address.lower()

        # 获取钱包的交易历史
        activities = await self.client.get_activity(
            user=address,
            limit=200,
            sort_by="TIMESTAMP",
            sort_direction="DESC"
        )

        if not activities:
            return {
                "address": address,
                "related_wallets": [],
                "clusters": [],
                "correlation_score": 0,
                "analysis": "无交易记录"
            }

        trades = [a for a in activities if a.type.value == "TRADE"]
        if not trades:
            return {
                "address": address,
                "related_wallets": [],
                "clusters": [],
                "correlation_score": 0,
                "analysis": "无交易记录"
            }

        # 获取该钱包参与的市场
        markets = list(set(t.condition_id for t in trades))

        # 在这些市场中寻找同时交易的其他钱包
        related_wallets = await self._find_sync_traders(address, trades, markets)

        # 分析行为相似度
        behavior_similar = await self._find_behavior_similar(address, trades)

        # 合并结果
        all_related = {}
        for wallet, score, reason in related_wallets:
            if wallet not in all_related:
                all_related[wallet] = {"score": 0, "reasons": []}
            all_related[wallet]["score"] += score
            all_related[wallet]["reasons"].append(reason)

        for wallet, score, reason in behavior_similar:
            if wallet not in all_related:
                all_related[wallet] = {"score": 0, "reasons": []}
            all_related[wallet]["score"] += score
            all_related[wallet]["reasons"].append(reason)

        # 排序并过滤
        sorted_related = sorted(
            all_related.items(),
            key=lambda x: x[1]["score"],
            reverse=True
        )

        # 只保留高关联度的
        filtered_related = [
            {
                "address": wallet,
                "correlation_score": info["score"],
                "reasons": list(set(info["reasons"]))
            }
            for wallet, info in sorted_related
            if info["score"] >= self.min_correlation
        ][:10]  # 最多10个

        # 计算总体关联度
        total_score = sum(r["correlation_score"] for r in filtered_related) / max(len(filtered_related), 1)

        # 生成分析说明
        analysis = self._generate_analysis(filtered_related)

        return {
            "address": address,
            "related_wallets": filtered_related,
            "clusters": [],  # 集群检测需要更多数据
            "correlation_score": min(total_score, 1.0),
            "analysis": analysis
        }

    async def _find_sync_traders(
        self,
        target_address: str,
        target_trades: List[Activity],
        markets: List[str]
    ) -> List[Tuple[str, float, str]]:
        """
        找出与目标钱包同步交易的其他钱包

        Returns:
            [(钱包地址, 关联度, 原因)]
        """
        sync_traders = defaultdict(lambda: {"count": 0, "same_side": 0})

        for market in markets[:10]:  # 限制市场数量
            try:
                # 获取该市场的持仓者
                holders = await self.client.get_holders(market, limit=50)

                if not holders:
                    continue

                # 找出目标钱包在该市场的交易
                target_market_trades = [
                    t for t in target_trades
                    if t.condition_id == market
                ]

                if not target_market_trades:
                    continue

                # 检查每个持仓者
                for holder in holders:
                    if holder.address.lower() == target_address:
                        continue

                    # 获取该持仓者的交易
                    holder_activities = await self.client.get_activity(
                        user=holder.address,
                        market=market,
                        limit=20
                    )

                    if not holder_activities:
                        continue

                    holder_trades = [
                        a for a in holder_activities
                        if a.type.value == "TRADE"
                    ]

                    # 检查是否有同步交易
                    for target_trade in target_market_trades:
                        for holder_trade in holder_trades:
                            time_diff = abs(target_trade.timestamp - holder_trade.timestamp)

                            if time_diff <= self.sync_trade_window:
                                sync_traders[holder.address]["count"] += 1

                                # 检查是否同向交易
                                if (target_trade.side and holder_trade.side and
                                    target_trade.side.value == holder_trade.side.value):
                                    sync_traders[holder.address]["same_side"] += 1

                    await asyncio.sleep(0.1)

            except Exception as e:
                logger.debug(f"分析市场 {market[:20]}... 失败: {e}")
                continue

        # 转换为结果格式
        results = []
        for wallet, data in sync_traders.items():
            if data["count"] >= 2:  # 至少2次同步交易
                # 计算关联度
                score = min(data["count"] * 0.2, 0.8)  # 基础分
                if data["same_side"] >= 2:
                    score += 0.2  # 同向交易加分

                reason = f"同步交易{data['count']}次"
                if data["same_side"] > 0:
                    reason += f"(同向{data['same_side']}次)"

                results.append((wallet, score, reason))

        return results

    async def _find_behavior_similar(
        self,
        target_address: str,
        target_trades: List[Activity]
    ) -> List[Tuple[str, float, str]]:
        """
        找出行为模式相似的钱包

        检查维度：
        - 交易规模相似
        - 市场偏好相似
        - 交易时间模式相似
        """
        results = []

        # 计算目标钱包的特征
        target_features = self._extract_behavior_features(target_trades)

        # 从数据库获取高分钱包进行比对
        async with get_session() as session:
            result = await session.execute(
                select(Wallet)
                .where(Wallet.radar_score >= 50)
                .limit(50)
            )
            wallets = result.scalars().all()

        for wallet in wallets:
            if wallet.address == target_address:
                continue

            try:
                # 获取该钱包的交易
                activities = await self.client.get_activity(
                    user=wallet.address,
                    limit=50
                )

                if not activities:
                    continue

                trades = [a for a in activities if a.type.value == "TRADE"]
                if not trades:
                    continue

                # 计算特征
                wallet_features = self._extract_behavior_features(trades)

                # 计算相似度
                similarity, reasons = self._calculate_similarity(
                    target_features,
                    wallet_features
                )

                if similarity >= 0.3:
                    results.append((wallet.address, similarity, "行为相似: " + ", ".join(reasons)))

                await asyncio.sleep(0.1)

            except Exception as e:
                logger.debug(f"分析钱包 {wallet.address[:10]}... 失败: {e}")
                continue

        return results

    def _extract_behavior_features(self, trades: List[Activity]) -> Dict:
        """提取钱包行为特征"""
        if not trades:
            return {}

        usdc_sizes = [t.usdc_size for t in trades if t.usdc_size > 0]

        # 市场偏好
        markets = [t.condition_id for t in trades]
        market_count = len(set(markets))

        # 交易时间分布（按小时）
        hours = [datetime.utcfromtimestamp(t.timestamp).hour for t in trades]
        hour_dist = defaultdict(int)
        for h in hours:
            hour_dist[h] += 1

        # 买卖比例
        buys = len([t for t in trades if t.side and t.side.value == "BUY"])
        sells = len([t for t in trades if t.side and t.side.value == "SELL"])
        buy_ratio = buys / max(buys + sells, 1)

        return {
            "avg_trade_size": sum(usdc_sizes) / max(len(usdc_sizes), 1) if usdc_sizes else 0,
            "max_trade_size": max(usdc_sizes) if usdc_sizes else 0,
            "market_count": market_count,
            "trade_count": len(trades),
            "buy_ratio": buy_ratio,
            "peak_hours": sorted(hour_dist.items(), key=lambda x: x[1], reverse=True)[:3],
            "markets": set(markets)
        }

    def _calculate_similarity(self, f1: Dict, f2: Dict) -> Tuple[float, List[str]]:
        """计算两个特征集的相似度"""
        if not f1 or not f2:
            return 0, []

        score = 0
        reasons = []

        # 交易规模相似度
        if f1.get("avg_trade_size") and f2.get("avg_trade_size"):
            size_ratio = min(f1["avg_trade_size"], f2["avg_trade_size"]) / max(f1["avg_trade_size"], f2["avg_trade_size"], 1)
            if size_ratio > 0.7:
                score += 0.2
                reasons.append("交易规模相似")

        # 市场重叠度
        if f1.get("markets") and f2.get("markets"):
            common_markets = f1["markets"] & f2["markets"]
            if common_markets:
                overlap_ratio = len(common_markets) / min(len(f1["markets"]), len(f2["markets"]))
                if overlap_ratio > 0.3:
                    score += 0.3
                    reasons.append(f"共同市场{len(common_markets)}个")

        # 买卖比例相似
        if abs(f1.get("buy_ratio", 0) - f2.get("buy_ratio", 0)) < 0.2:
            score += 0.15
            reasons.append("买卖比例相似")

        # 交易时间模式相似
        if f1.get("peak_hours") and f2.get("peak_hours"):
            peak1 = set(h[0] for h in f1["peak_hours"])
            peak2 = set(h[0] for h in f2["peak_hours"])
            if peak1 & peak2:
                score += 0.15
                reasons.append("活跃时段相似")

        return score, reasons

    def _generate_analysis(self, related_wallets: List[Dict]) -> str:
        """生成分析说明"""
        if not related_wallets:
            return "未发现明显关联钱包"

        high_correlation = [r for r in related_wallets if r["correlation_score"] >= 0.7]
        medium_correlation = [r for r in related_wallets if 0.5 <= r["correlation_score"] < 0.7]

        parts = []

        if high_correlation:
            parts.append(f"发现 {len(high_correlation)} 个高度关联钱包")

        if medium_correlation:
            parts.append(f"{len(medium_correlation)} 个中度关联钱包")

        # 检查是否有同步交易模式
        sync_count = sum(1 for r in related_wallets if "同步交易" in str(r.get("reasons", [])))
        if sync_count > 0:
            parts.append(f"存在{sync_count}个协同交易嫌疑")

        if not parts:
            return "关联度较低，可能是独立交易者"

        return "，".join(parts)

    async def detect_cluster_activity(self, market: str) -> Dict:
        """
        检测特定市场中的集群活动

        Returns:
            {
                "market": 市场ID,
                "clusters": [
                    {
                        "wallets": [钱包列表],
                        "total_volume": 总交易量,
                        "direction": 交易方向 (BUY/SELL/MIXED),
                        "time_window": 时间窗口,
                        "risk_level": 风险等级
                    }
                ],
                "analysis": 分析说明
            }
        """
        # 获取市场持仓者
        holders = await self.client.get_holders(market, limit=100)

        if not holders:
            return {
                "market": market,
                "clusters": [],
                "analysis": "无持仓数据"
            }

        # 收集所有交易
        all_trades = []
        for holder in holders[:30]:  # 限制数量
            try:
                activities = await self.client.get_activity(
                    user=holder.address,
                    market=market,
                    limit=20
                )

                trades = [a for a in activities if a.type.value == "TRADE"]
                for trade in trades:
                    all_trades.append({
                        "wallet": holder.address,
                        "timestamp": trade.timestamp,
                        "side": trade.side.value if trade.side else "UNKNOWN",
                        "size": trade.usdc_size
                    })

                await asyncio.sleep(0.1)

            except Exception as e:
                logger.debug(f"获取 {holder.address[:10]}... 交易失败: {e}")
                continue

        if not all_trades:
            return {
                "market": market,
                "clusters": [],
                "analysis": "无交易数据"
            }

        # 检测时间窗口内的协同交易
        clusters = self._detect_time_clusters(all_trades)

        # 分析
        analysis = self._analyze_clusters(clusters)

        return {
            "market": market,
            "clusters": clusters,
            "analysis": analysis
        }

    def _detect_time_clusters(self, trades: List[Dict]) -> List[Dict]:
        """检测时间窗口内的交易集群"""
        if not trades:
            return []

        # 按时间排序
        sorted_trades = sorted(trades, key=lambda x: x["timestamp"])

        clusters = []
        current_cluster = [sorted_trades[0]]

        for trade in sorted_trades[1:]:
            # 检查是否在时间窗口内
            if trade["timestamp"] - current_cluster[-1]["timestamp"] <= self.sync_trade_window:
                current_cluster.append(trade)
            else:
                # 保存当前集群（如果有多个钱包）
                if len(set(t["wallet"] for t in current_cluster)) >= 2:
                    clusters.append(self._summarize_cluster(current_cluster))

                current_cluster = [trade]

        # 处理最后一个集群
        if len(set(t["wallet"] for t in current_cluster)) >= 2:
            clusters.append(self._summarize_cluster(current_cluster))

        return clusters

    def _summarize_cluster(self, trades: List[Dict]) -> Dict:
        """汇总集群信息"""
        wallets = list(set(t["wallet"] for t in trades))
        total_volume = sum(t["size"] for t in trades)

        buys = sum(1 for t in trades if t["side"] == "BUY")
        sells = sum(1 for t in trades if t["side"] == "SELL")

        if buys > sells * 2:
            direction = "BUY"
        elif sells > buys * 2:
            direction = "SELL"
        else:
            direction = "MIXED"

        time_window = max(t["timestamp"] for t in trades) - min(t["timestamp"] for t in trades)

        # 风险等级
        if len(wallets) >= 5 and direction != "MIXED":
            risk_level = "HIGH"
        elif len(wallets) >= 3:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        return {
            "wallets": wallets,
            "wallet_count": len(wallets),
            "total_volume": total_volume,
            "direction": direction,
            "time_window_seconds": time_window,
            "trade_count": len(trades),
            "risk_level": risk_level
        }

    def _analyze_clusters(self, clusters: List[Dict]) -> str:
        """分析集群"""
        if not clusters:
            return "未检测到协同交易"

        high_risk = [c for c in clusters if c["risk_level"] == "HIGH"]
        medium_risk = [c for c in clusters if c["risk_level"] == "MEDIUM"]

        parts = []

        if high_risk:
            parts.append(f"发现 {len(high_risk)} 个高风险集群交易")
            max_cluster = max(high_risk, key=lambda x: x["wallet_count"])
            parts.append(f"(最大集群 {max_cluster['wallet_count']} 个钱包)")

        if medium_risk:
            parts.append(f"{len(medium_risk)} 个中风险集群")

        total_volume = sum(c["total_volume"] for c in clusters)
        parts.append(f"集群总交易量 ${total_volume:,.0f}")

        return " ".join(parts)


# 创建全局分析器实例
cluster_analyzer = ClusterAnalyzer()
