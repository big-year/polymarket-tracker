"""
Radar 评分算法
用于评估钱包的可疑程度 (0-100分)
"""
from dataclasses import dataclass
from typing import List, Optional
from datetime import datetime
from enum import Enum

from config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class WalletTag(str, Enum):
    """钱包标签"""
    ULTRA_NEW = "ultra_new"  # 超新钱包 (<24h)
    NEW = "new"  # 新钱包 (<7d)
    SNIPER = "sniper"  # 狙击手 (参与市场 <=3)
    WHALE = "whale"  # 大户 (单笔 >$10k)
    MEGA_WHALE = "mega_whale"  # 巨鲸 (单笔 >$50k)
    HIGH_WIN_RATE = "high_win_rate"  # 高胜率 (>70%)
    FLASH_TRADER = "flash_trader"  # 闪电交易 (wc/tx <10%)
    CLUSTER = "cluster"  # 集群钱包
    PROPHET = "prophet"  # 先知 (多次提前布局获利)


@dataclass
class WalletFeatures:
    """钱包特征数据"""
    address: str
    wallet_age_hours: float  # 钱包年龄(小时)
    first_trade_delay_hours: float  # 首次交易延迟(小时)
    unique_markets: int  # 参与的唯一市场数
    total_trades: int  # 总交易次数
    total_volume: float  # 总交易量(USDC)
    avg_trade_size: float  # 平均交易规模
    max_trade_size: float  # 最大单笔交易
    win_rate: Optional[float]  # 胜率 (0-1)
    profitable_trades: int  # 盈利交易数
    losing_trades: int  # 亏损交易数
    total_pnl: float  # 总盈亏
    wc_tx_ratio: float  # wc/tx 比率 (首次交易延迟/活跃时长)


class RadarScorer:
    """Radar 评分计算器"""

    def __init__(self):
        # 评分权重
        self.weight_freshness = settings.score_weight_freshness
        self.weight_focus = settings.score_weight_focus
        self.weight_trade_size = settings.score_weight_trade_size
        self.weight_win_rate = settings.score_weight_win_rate
        self.weight_wc_tx = settings.score_weight_wc_tx
        self.weight_other = settings.score_weight_other

    def calculate_freshness_score(self, wallet_age_hours: float) -> float:
        """
        计算钱包新鲜度得分 (0-100)
        越新的钱包得分越高
        """
        if wallet_age_hours < 24:  # <24小时
            return 100
        elif wallet_age_hours < 72:  # <3天
            return 80
        elif wallet_age_hours < 168:  # <7天
            return 60
        elif wallet_age_hours < 720:  # <30天
            return 30
        else:
            return 10

    def calculate_focus_score(self, unique_markets: int) -> float:
        """
        计算市场专注度得分 (0-100)
        参与市场越少得分越高(更像狙击手)
        """
        if unique_markets == 1:
            return 100
        elif unique_markets == 2:
            return 85
        elif unique_markets == 3:
            return 70
        elif unique_markets <= 5:
            return 50
        elif unique_markets <= 10:
            return 25
        else:
            return 10

    def calculate_trade_size_score(self, max_trade_size: float, avg_trade_size: float) -> float:
        """
        计算交易规模得分 (0-100)
        大额交易得分更高
        """
        # 基于最大单笔交易
        if max_trade_size >= 100000:  # >$100k
            max_score = 100
        elif max_trade_size >= 50000:  # >$50k
            max_score = 90
        elif max_trade_size >= 20000:  # >$20k
            max_score = 75
        elif max_trade_size >= 10000:  # >$10k
            max_score = 60
        elif max_trade_size >= 5000:  # >$5k
            max_score = 40
        elif max_trade_size >= 1000:  # >$1k
            max_score = 20
        else:
            max_score = 5

        # 基于平均交易规模
        if avg_trade_size >= 50000:
            avg_score = 100
        elif avg_trade_size >= 20000:
            avg_score = 80
        elif avg_trade_size >= 10000:
            avg_score = 60
        elif avg_trade_size >= 5000:
            avg_score = 40
        elif avg_trade_size >= 1000:
            avg_score = 20
        else:
            avg_score = 5

        # 综合得分 (最大值权重更高)
        return max_score * 0.7 + avg_score * 0.3

    def calculate_win_rate_score(self, win_rate: Optional[float], total_trades: int) -> float:
        """
        计算胜率得分 (0-100)
        高胜率得分更高，但需要足够的交易次数才有统计意义
        """
        if win_rate is None or total_trades < 3:
            # 交易次数太少，无法判断，给中等分数
            return 50

        # 基础胜率得分
        if win_rate >= 0.9:
            base_score = 100
        elif win_rate >= 0.8:
            base_score = 90
        elif win_rate >= 0.7:
            base_score = 75
        elif win_rate >= 0.6:
            base_score = 55
        elif win_rate >= 0.5:
            base_score = 35
        else:
            base_score = 15

        # 交易次数置信度调整
        if total_trades >= 20:
            confidence = 1.0
        elif total_trades >= 10:
            confidence = 0.9
        elif total_trades >= 5:
            confidence = 0.7
        else:
            confidence = 0.5

        # 最终得分 = 基础分 * 置信度 + 中性分 * (1-置信度)
        return base_score * confidence + 50 * (1 - confidence)

    def calculate_wc_tx_score(self, wc_tx_ratio: float, first_trade_delay_hours: float) -> float:
        """
        计算 wc/tx 比率得分 (0-100)
        首次交易延迟越短得分越高(快速行动的钱包更可疑)
        """
        # 首先看首次交易延迟的绝对值
        if first_trade_delay_hours < 1:  # <1小时就开始交易
            delay_score = 100
        elif first_trade_delay_hours < 6:
            delay_score = 85
        elif first_trade_delay_hours < 24:
            delay_score = 65
        elif first_trade_delay_hours < 72:
            delay_score = 40
        else:
            delay_score = 15

        # wc/tx 比率得分
        if wc_tx_ratio < 0.05:  # <5%
            ratio_score = 100
        elif wc_tx_ratio < 0.1:  # <10%
            ratio_score = 85
        elif wc_tx_ratio < 0.2:  # <20%
            ratio_score = 65
        elif wc_tx_ratio < 0.5:
            ratio_score = 40
        else:
            ratio_score = 15

        return delay_score * 0.6 + ratio_score * 0.4

    def calculate_other_score(self, features: WalletFeatures) -> float:
        """
        计算其他因素得分 (0-100)
        包括：交易次数少但金额大、盈利情况等
        """
        score = 50  # 基准分

        # 交易次数少但单笔金额大 -> 更可疑
        if features.total_trades <= 5 and features.max_trade_size >= 10000:
            score += 30

        # 全部盈利 -> 更可疑
        if features.total_trades >= 3 and features.losing_trades == 0:
            score += 20

        # 高总盈利 -> 更可疑
        if features.total_pnl > 10000:
            score += 15
        elif features.total_pnl > 5000:
            score += 10

        return min(score, 100)

    def calculate_radar_score(self, features: WalletFeatures) -> float:
        """
        计算综合 Radar 评分 (0-100)
        """
        # 计算各维度分数
        freshness_score = self.calculate_freshness_score(features.wallet_age_hours)
        focus_score = self.calculate_focus_score(features.unique_markets)
        trade_size_score = self.calculate_trade_size_score(
            features.max_trade_size, features.avg_trade_size
        )
        win_rate_score = self.calculate_win_rate_score(
            features.win_rate, features.total_trades
        )
        wc_tx_score = self.calculate_wc_tx_score(
            features.wc_tx_ratio, features.first_trade_delay_hours
        )
        other_score = self.calculate_other_score(features)

        # 加权计算总分
        total_score = (
            freshness_score * self.weight_freshness +
            focus_score * self.weight_focus +
            trade_size_score * self.weight_trade_size +
            win_rate_score * self.weight_win_rate +
            wc_tx_score * self.weight_wc_tx +
            other_score * self.weight_other
        )

        logger.debug(
            f"钱包 {features.address[:10]}... 评分明细: "
            f"新鲜度={freshness_score:.1f}, 专注度={focus_score:.1f}, "
            f"交易规模={trade_size_score:.1f}, 胜率={win_rate_score:.1f}, "
            f"wc/tx={wc_tx_score:.1f}, 其他={other_score:.1f}, "
            f"总分={total_score:.1f}"
        )

        return round(total_score, 2)

    def get_wallet_tags(self, features: WalletFeatures) -> List[WalletTag]:
        """
        根据特征生成钱包标签
        """
        tags = []

        # 新鲜度标签
        if features.wallet_age_hours < 24:
            tags.append(WalletTag.ULTRA_NEW)
        elif features.wallet_age_hours < 168:
            tags.append(WalletTag.NEW)

        # 专注度标签
        if features.unique_markets <= 3:
            tags.append(WalletTag.SNIPER)

        # 交易规模标签
        if features.max_trade_size >= 50000:
            tags.append(WalletTag.MEGA_WHALE)
        elif features.max_trade_size >= 10000:
            tags.append(WalletTag.WHALE)

        # 胜率标签
        if features.win_rate and features.win_rate >= 0.7 and features.total_trades >= 5:
            tags.append(WalletTag.HIGH_WIN_RATE)

        # 闪电交易标签
        if features.wc_tx_ratio < 0.1:
            tags.append(WalletTag.FLASH_TRADER)

        # 先知标签 (高胜率 + 高盈利)
        if (features.win_rate and features.win_rate >= 0.8 and
            features.total_pnl > 5000 and features.total_trades >= 3):
            tags.append(WalletTag.PROPHET)

        return tags

    def get_alert_level(self, radar_score: float, features: WalletFeatures) -> int:
        """
        根据评分和特征确定预警级别
        返回: 1(高), 2(中), 3(低), 0(不预警)
        """
        # 一级预警条件
        if radar_score >= settings.alert_level1_score:
            return 1

        # 特殊情况触发一级预警
        if (features.wallet_age_hours < 24 and
            features.max_trade_size >= settings.whale_trade_threshold):
            return 1

        # 二级预警
        if radar_score >= settings.alert_level2_score:
            return 2

        # 三级预警
        if radar_score >= settings.alert_level3_score:
            return 3

        return 0


# 创建全局评分器实例
radar_scorer = RadarScorer()
