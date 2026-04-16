"""
Polymarket API 客户端 - 数据模型
"""
from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime
from enum import Enum


class TradeType(str, Enum):
    """交易类型"""
    TRADE = "TRADE"
    SPLIT = "SPLIT"
    MERGE = "MERGE"
    REDEEM = "REDEEM"
    REWARD = "REWARD"
    CONVERSION = "CONVERSION"
    YIELD = "YIELD"
    # 预留其他可能的类型
    UNKNOWN = "UNKNOWN"


class TradeSide(str, Enum):
    """交易方向"""
    BUY = "BUY"
    SELL = "SELL"


class Token(BaseModel):
    """市场代币"""
    token_id: str
    outcome: str
    price: Optional[float] = None


class Market(BaseModel):
    """市场信息"""
    id: str
    condition_id: str
    question: str
    slug: Optional[str] = None
    tokens: List[Token] = []
    volume: Optional[float] = 0
    liquidity: Optional[float] = 0
    end_date_iso: Optional[str] = None
    enable_order_book: bool = True
    active: bool = True
    closed: bool = False


class Activity(BaseModel):
    """用户交易活动"""
    proxy_wallet: str = Field(alias="proxyWallet")
    timestamp: int
    condition_id: str = Field(alias="conditionId")
    type: TradeType
    size: float
    usdc_size: float = Field(alias="usdcSize")
    transaction_hash: Optional[str] = Field(None, alias="transactionHash")
    price: Optional[float] = None
    asset: Optional[str] = None
    side: Optional[TradeSide] = None
    outcome_index: Optional[int] = Field(None, alias="outcomeIndex")
    title: Optional[str] = None
    slug: Optional[str] = None
    event_slug: Optional[str] = Field(None, alias="eventSlug")  # 事件级 slug (用于正确的 URL)
    outcome: Optional[str] = None

    class Config:
        populate_by_name = True


class Position(BaseModel):
    """用户持仓"""
    proxy_wallet: str = Field(alias="proxyWallet")
    asset: str
    condition_id: str = Field(alias="conditionId")
    size: float
    avg_price: float = Field(alias="avgPrice")
    initial_value: float = Field(alias="initialValue")
    current_value: float = Field(alias="currentValue")
    cash_pnl: float = Field(alias="cashPnl")
    percent_pnl: float = Field(alias="percentPnl")
    total_bought: Optional[float] = Field(None, alias="totalBought")
    realized_pnl: Optional[float] = Field(None, alias="realizedPnl")
    cur_price: Optional[float] = Field(None, alias="curPrice")
    redeemable: bool = False
    title: Optional[str] = None
    outcome: Optional[str] = None
    outcome_index: Optional[int] = Field(None, alias="outcomeIndex")

    class Config:
        populate_by_name = True


class Holder(BaseModel):
    """市场持有者"""
    address: str
    position_size: float = Field(alias="positionSize")
    value: Optional[float] = None


class OrderBookEntry(BaseModel):
    """订单簿条目"""
    price: str
    size: str


class OrderBook(BaseModel):
    """订单簿"""
    market: str
    asset_id: str
    bids: List[OrderBookEntry] = []
    asks: List[OrderBookEntry] = []


class WalletProfile(BaseModel):
    """钱包档案"""
    address: str
    first_seen: Optional[datetime] = None
    first_trade: Optional[datetime] = None
    total_trades: int = 0
    unique_markets: int = 0
    total_volume: float = 0
    avg_trade_size: float = 0
    max_trade_size: float = 0
    win_rate: Optional[float] = None
    radar_score: float = 0
    tags: List[str] = []
    last_updated: Optional[datetime] = None
    # PnL 相关
    total_pnl: float = 0  # 总盈亏
    realized_pnl: float = 0  # 已实现盈亏
    unrealized_pnl: float = 0  # 未实现盈亏
    profitable_positions: int = 0  # 盈利持仓数
    losing_positions: int = 0  # 亏损持仓数
    current_positions: int = 0  # 当前持仓数
    # 分析范围说明
    analyzed_trades: int = 0  # 实际分析的交易数
    is_full_history: bool = True  # 是否为完整历史（False表示只分析了部分）


class Alert(BaseModel):
    """预警信息"""
    id: str
    level: int  # 1, 2, 3
    timestamp: datetime
    wallet_address: str
    market_title: str
    market_condition_id: str
    action: TradeSide
    amount: float
    price: float
    radar_score: float
    wallet_age_hours: Optional[float] = None
    wallet_tags: List[str] = []
    is_sent: bool = False


class UserProfile(BaseModel):
    """用户公开资料（来自 /profiles API）"""
    id: Optional[str] = None
    address: str
    display_name: Optional[str] = Field(None, alias="displayName")
    handle: Optional[str] = None
    bio: Optional[str] = None
    image: Optional[str] = None
    banner: Optional[str] = None
    is_verified: bool = Field(False, alias="isVerified")
    is_banned: bool = Field(False, alias="isBanned")
    referral_code: Optional[str] = Field(None, alias="referralCode")
    last_seen: Optional[str] = Field(None, alias="lastSeen")
    created_at: Optional[str] = Field(None, alias="createdAt")
    updated_at: Optional[str] = Field(None, alias="updatedAt")

    class Config:
        populate_by_name = True


class SearchResult(BaseModel):
    """搜索结果"""
    events: List[dict] = []
    markets: List[dict] = []
    profiles: List[dict] = []


class Event(BaseModel):
    """事件信息"""
    id: int
    title: str
    slug: Optional[str] = None
    description: Optional[str] = None
    image: Optional[str] = None
    icon: Optional[str] = None
    active: bool = True
    closed: bool = False
    archived: bool = False
    volume: Optional[float] = 0
    liquidity: Optional[float] = 0
    category: Optional[str] = None
    tags: List[dict] = []
    markets: List[dict] = []
