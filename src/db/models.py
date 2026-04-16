"""
数据库模型定义
"""
from datetime import datetime
from typing import Optional, List
from sqlalchemy import (
    Column, String, Float, Integer, Boolean, DateTime,
    Text, JSON, ForeignKey, Index, Enum as SQLEnum
)
from sqlalchemy.orm import relationship, declarative_base
from sqlalchemy.sql import func

Base = declarative_base()


class Wallet(Base):
    """钱包表"""
    __tablename__ = "wallets"

    address = Column(String(42), primary_key=True)
    first_seen = Column(DateTime, nullable=True)  # 首次发现时间
    first_trade = Column(DateTime, nullable=True)  # 首次交易时间
    total_trades = Column(Integer, default=0)
    unique_markets = Column(Integer, default=0)
    total_volume = Column(Float, default=0)
    avg_trade_size = Column(Float, default=0)
    max_trade_size = Column(Float, default=0)
    win_rate = Column(Float, nullable=True)
    total_pnl = Column(Float, default=0)
    radar_score = Column(Float, default=0)
    tags = Column(JSON, default=list)  # 钱包标签列表
    is_watched = Column(Boolean, default=False)  # 是否在关注列表
    notes = Column(Text, nullable=True)  # 备注
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # 关系
    activities = relationship("WalletActivity", back_populates="wallet")
    positions = relationship("WalletPosition", back_populates="wallet")
    alerts = relationship("Alert", back_populates="wallet")

    __table_args__ = (
        Index('ix_wallets_radar_score_desc', radar_score.desc()),
        Index('ix_wallets_is_watched', is_watched),
    )


class WalletActivity(Base):
    """钱包活动记录表"""
    __tablename__ = "wallet_activities"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wallet_address = Column(String(42), ForeignKey("wallets.address"), index=True)
    timestamp = Column(DateTime, index=True)
    condition_id = Column(String(66), index=True)  # 市场 condition_id
    market_title = Column(String(500), nullable=True)
    trade_type = Column(String(20))  # TRADE, SPLIT, MERGE, REDEEM, etc.
    side = Column(String(10), nullable=True)  # BUY, SELL
    size = Column(Float)  # token 数量
    usdc_size = Column(Float)  # USDC 金额
    price = Column(Float, nullable=True)
    outcome = Column(String(50), nullable=True)  # Yes, No
    transaction_hash = Column(String(66), nullable=True, unique=True)
    created_at = Column(DateTime, server_default=func.now())

    # 关系
    wallet = relationship("Wallet", back_populates="activities")

    __table_args__ = (
        Index('ix_activity_wallet_time', wallet_address, timestamp.desc()),
        Index('ix_activity_condition', condition_id),
    )


class WalletPosition(Base):
    """钱包持仓表"""
    __tablename__ = "wallet_positions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wallet_address = Column(String(42), ForeignKey("wallets.address"), index=True)
    condition_id = Column(String(66), index=True)
    market_title = Column(String(500), nullable=True)
    asset = Column(String(100))  # token_id
    outcome = Column(String(50), nullable=True)
    size = Column(Float)
    avg_price = Column(Float)
    initial_value = Column(Float)
    current_value = Column(Float)
    cash_pnl = Column(Float)
    percent_pnl = Column(Float)
    is_redeemable = Column(Boolean, default=False)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # 关系
    wallet = relationship("Wallet", back_populates="positions")

    __table_args__ = (
        Index('ix_position_wallet_condition', wallet_address, condition_id),
    )


class Market(Base):
    """市场表"""
    __tablename__ = "markets"

    condition_id = Column(String(66), primary_key=True)
    market_id = Column(String(100), nullable=True)
    question = Column(String(1000))
    slug = Column(String(500), nullable=True)
    event_slug = Column(String(500), nullable=True)  # 事件级 slug (用于正确的 URL)
    volume = Column(Float, default=0)
    liquidity = Column(Float, default=0)
    end_date = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)
    is_closed = Column(Boolean, default=False)
    tokens = Column(JSON, default=list)  # token 信息列表
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    # 关系
    alerts = relationship("Alert", back_populates="market")

    __table_args__ = (
        Index('ix_markets_volume', volume.desc()),
        Index('ix_markets_active', is_active),
    )


class Alert(Base):
    """预警记录表"""
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    level = Column(Integer, index=True)  # 1, 2, 3
    wallet_address = Column(String(42), ForeignKey("wallets.address"), index=True)
    condition_id = Column(String(66), ForeignKey("markets.condition_id"), index=True)
    market_title = Column(String(500))
    action = Column(String(10))  # BUY, SELL
    amount = Column(Float)
    price = Column(Float)
    radar_score = Column(Float)
    wallet_age_hours = Column(Float, nullable=True)
    wallet_tags = Column(JSON, default=list)
    is_sent = Column(Boolean, default=False, index=True)  # 是否已发送
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now(), index=True)

    # 关系
    wallet = relationship("Wallet", back_populates="alerts")
    market = relationship("Market", back_populates="alerts")

    __table_args__ = (
        Index('ix_alerts_level_created', level, created_at.desc()),
        Index('ix_alerts_unsent', is_sent, created_at.desc()),
    )


class UserSubscription(Base):
    """用户订阅表 (Telegram)"""
    __tablename__ = "user_subscriptions"

    chat_id = Column(String(50), primary_key=True)
    username = Column(String(100), nullable=True)
    is_active = Column(Boolean, default=True)

    # 会员等级: 0=免费, 1=VIP, 2=Pro, 99=Admin
    member_level = Column(Integer, default=0)
    member_expires = Column(DateTime, nullable=True)  # 会员过期时间，null表示永久

    alert_level_min = Column(Integer, default=3)  # 最低预警级别
    watched_wallets = Column(JSON, default=list)  # 关注的钱包地址列表
    watched_markets = Column(JSON, default=list)  # 关注的市场列表
    filters = Column(JSON, default=dict)  # 自定义筛选条件

    # 用户个人阈值设置
    follow_min_amount = Column(Float, default=0)  # 关注钱包最低交易额触发推送

    # 每日使用次数统计
    daily_wallet_queries = Column(Integer, default=0)  # 今日 /wallet 查询次数
    daily_scan_count = Column(Integer, default=0)  # 今日 /scan 次数
    last_usage_date = Column(String(10), nullable=True)  # 上次使用日期 YYYY-MM-DD

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())


class ScanJob(Base):
    """扫描任务记录表"""
    __tablename__ = "scan_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_type = Column(String(50), index=True)  # hot_markets, wallet_scan, etc.
    status = Column(String(20), default="pending")  # pending, running, completed, failed
    started_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    markets_scanned = Column(Integer, default=0)
    wallets_scanned = Column(Integer, default=0)
    alerts_generated = Column(Integer, default=0)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class SmartWalletTrade(Base):
    """聪明钱包交易记录表 - 用于监控和追踪"""
    __tablename__ = "smart_wallet_trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    wallet_address = Column(String(42), ForeignKey("wallets.address"), index=True)
    radar_score = Column(Float)  # 交易时的钱包评分
    timestamp = Column(DateTime, index=True)
    condition_id = Column(String(66), index=True)
    market_title = Column(String(500), nullable=True)
    side = Column(String(10), nullable=True)  # BUY, SELL
    size = Column(Float)  # token 数量
    usdc_size = Column(Float)  # USDC 金额
    price = Column(Float, nullable=True)
    outcome = Column(String(50), nullable=True)
    transaction_hash = Column(String(66), nullable=True, unique=True)
    is_notified = Column(Boolean, default=False)  # 是否已推送通知
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        Index('ix_smart_trades_wallet_time', wallet_address, timestamp.desc()),
        Index('ix_smart_trades_time', timestamp.desc()),
    )


class SystemConfig(Base):
    """系统配置表 - 存储动态配置"""
    __tablename__ = "system_config"

    key = Column(String(100), primary_key=True)
    value = Column(String(500))
    description = Column(String(200), nullable=True)
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())
