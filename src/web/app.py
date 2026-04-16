"""
Web Dashboard 应用
基于 FastAPI 的数据可视化面板
"""
import asyncio
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from pathlib import Path

from fastapi import FastAPI, Request, Query, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from config.settings import get_settings
from src.db.database import get_session
from src.db.models import Wallet, Alert, SmartWalletTrade, UserSubscription
from src.services.wallet_analyzer import wallet_analyzer
from src.services.alert_service import alert_service
from src.services.smart_wallet_monitor import smart_wallet_monitor
from src.services.scanner import market_scanner
from src.api.polymarket_client import polymarket_client
from src.utils.logger import get_logger
from sqlalchemy import select, func, desc

logger = get_logger(__name__)
settings = get_settings()

# 创建 FastAPI 应用
app = FastAPI(
    title="Polymarket Smart Wallet Tracker",
    description="智能钱包追踪系统 - 数据可视化面板",
    version="1.0.0"
)

# CORS 配置
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 静态文件和模板
BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=BASE_DIR / "templates")


# ==================== API 数据模型 ====================

class DashboardStats(BaseModel):
    """仪表盘统计数据"""
    total_wallets: int
    high_score_wallets: int
    today_alerts: int
    today_trades: int
    monitored_wallets: int
    scanner_running: bool
    monitor_running: bool


class WalletListItem(BaseModel):
    """钱包列表项"""
    address: str
    radar_score: float
    total_volume: float
    total_trades: int
    unique_markets: int
    tags: List[str]
    first_trade: Optional[str]
    win_rate: Optional[float]


class AlertListItem(BaseModel):
    """预警列表项"""
    id: int
    level: int
    timestamp: str
    wallet_address: str
    market_title: str
    action: str
    amount: float
    radar_score: float


class TradeListItem(BaseModel):
    """交易列表项"""
    id: int
    timestamp: str
    wallet_address: str
    market_title: str
    side: str
    usdc_size: float
    price: Optional[float]
    radar_score: float


class MarketItem(BaseModel):
    """市场项"""
    condition_id: str
    question: str
    volume: float
    liquidity: float
    yes_price: Optional[float]


# ==================== API 端点 ====================

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    """主仪表盘页面"""
    return templates.TemplateResponse("dashboard.html", {"request": request})


@app.get("/wallets", response_class=HTMLResponse)
async def wallets_page(request: Request):
    """钱包列表页面"""
    return templates.TemplateResponse("wallets.html", {"request": request})


@app.get("/alerts", response_class=HTMLResponse)
async def alerts_page(request: Request):
    """预警列表页面"""
    return templates.TemplateResponse("alerts.html", {"request": request})


@app.get("/markets", response_class=HTMLResponse)
async def markets_page(request: Request):
    """市场列表页面"""
    return templates.TemplateResponse("markets.html", {"request": request})


@app.get("/wallet/{address}", response_class=HTMLResponse)
async def wallet_detail_page(request: Request, address: str):
    """钱包详情页面"""
    return templates.TemplateResponse("wallet_detail.html", {
        "request": request,
        "address": address
    })


# ==================== API 数据端点 ====================

@app.get("/api/stats", response_model=DashboardStats)
async def get_dashboard_stats():
    """获取仪表盘统计数据"""
    try:
        async with get_session() as session:
            # 总钱包数 (Wallet 使用 address 作为主键)
            total_result = await session.execute(select(func.count(Wallet.address)))
            total_wallets = total_result.scalar() or 0

            # 高分钱包数
            high_score_result = await session.execute(
                select(func.count(Wallet.address)).where(Wallet.radar_score >= 50)
            )
            high_score_wallets = high_score_result.scalar() or 0

            # 今日预警数 (使用 naive datetime，不带时区)
            today_start = datetime.utcnow().replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            alerts_result = await session.execute(
                select(func.count(Alert.id)).where(Alert.created_at >= today_start)
            )
            today_alerts = alerts_result.scalar() or 0

            # 今日交易数
            trades_result = await session.execute(
                select(func.count(SmartWalletTrade.id)).where(
                    SmartWalletTrade.timestamp >= today_start
                )
            )
            today_trades = trades_result.scalar() or 0

        # 监控状态
        monitor_stats = await smart_wallet_monitor.get_monitor_stats()

        return DashboardStats(
            total_wallets=total_wallets,
            high_score_wallets=high_score_wallets,
            today_alerts=today_alerts,
            today_trades=today_trades,
            monitored_wallets=monitor_stats.get("monitored_wallets", 0),
            scanner_running=market_scanner.is_running,
            monitor_running=monitor_stats.get("is_running", False)
        )

    except Exception as e:
        logger.error(f"获取统计数据失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/wallets")
async def get_wallets(
    min_score: float = Query(0, ge=0, le=100),
    tag: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0)
):
    """获取钱包列表"""
    try:
        async with get_session() as session:
            query = select(Wallet).where(Wallet.radar_score >= min_score)

            if tag:
                query = query.where(Wallet.tags.contains([tag]))

            query = query.order_by(desc(Wallet.radar_score)).offset(offset).limit(limit)

            result = await session.execute(query)
            wallets = result.scalars().all()

            # 获取总数 (Wallet 使用 address 作为主键)
            count_query = select(func.count(Wallet.address)).where(Wallet.radar_score >= min_score)
            if tag:
                count_query = count_query.where(Wallet.tags.contains([tag]))
            count_result = await session.execute(count_query)
            total = count_result.scalar() or 0

            return {
                "total": total,
                "items": [
                    {
                        "address": w.address,
                        "radar_score": w.radar_score,
                        "total_volume": w.total_volume or 0,
                        "total_trades": w.total_trades or 0,
                        "unique_markets": w.unique_markets or 0,
                        "tags": w.tags or [],
                        "first_trade": w.first_trade.isoformat() if w.first_trade else None,
                        "win_rate": w.win_rate
                    }
                    for w in wallets
                ]
            }

    except Exception as e:
        logger.error(f"获取钱包列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/alerts")
async def get_alerts(
    level: Optional[int] = None,
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0)
):
    """获取预警列表"""
    try:
        async with get_session() as session:
            # 使用 naive datetime，不带时区
            cutoff = datetime.utcnow() - timedelta(hours=hours)

            # Alert 使用 created_at 作为时间字段
            query = select(Alert).where(Alert.created_at >= cutoff)

            if level:
                query = query.where(Alert.level == level)

            query = query.order_by(desc(Alert.created_at)).offset(offset).limit(limit)

            result = await session.execute(query)
            alerts = result.scalars().all()

            # 获取总数
            count_query = select(func.count(Alert.id)).where(Alert.created_at >= cutoff)
            if level:
                count_query = count_query.where(Alert.level == level)
            count_result = await session.execute(count_query)
            total = count_result.scalar() or 0

            return {
                "total": total,
                "items": [
                    {
                        "id": a.id,
                        "level": a.level,
                        "timestamp": a.created_at.isoformat() if a.created_at else None,
                        "wallet_address": a.wallet_address,
                        "market_title": a.market_title,
                        "action": a.action,
                        "amount": a.amount,
                        "radar_score": a.radar_score
                    }
                    for a in alerts
                ]
            }

    except Exception as e:
        logger.error(f"获取预警列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/trades")
async def get_trades(
    wallet: Optional[str] = None,
    hours: int = Query(24, ge=1, le=168),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0)
):
    """获取聪明钱包交易列表"""
    try:
        async with get_session() as session:
            # 使用 naive datetime，不带时区
            cutoff = datetime.utcnow() - timedelta(hours=hours)

            query = select(SmartWalletTrade).where(SmartWalletTrade.timestamp >= cutoff)

            if wallet:
                query = query.where(SmartWalletTrade.wallet_address == wallet.lower())

            query = query.order_by(desc(SmartWalletTrade.timestamp)).offset(offset).limit(limit)

            result = await session.execute(query)
            trades = result.scalars().all()

            # 获取总数
            count_query = select(func.count(SmartWalletTrade.id)).where(
                SmartWalletTrade.timestamp >= cutoff
            )
            if wallet:
                count_query = count_query.where(
                    SmartWalletTrade.wallet_address == wallet.lower()
                )
            count_result = await session.execute(count_query)
            total = count_result.scalar() or 0

            return {
                "total": total,
                "items": [
                    {
                        "id": t.id,
                        "timestamp": t.timestamp.isoformat(),
                        "wallet_address": t.wallet_address,
                        "market_title": t.market_title,
                        "side": t.side,
                        "usdc_size": t.usdc_size,
                        "price": t.price,
                        "radar_score": t.radar_score
                    }
                    for t in trades
                ]
            }

    except Exception as e:
        logger.error(f"获取交易列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/wallet/{address}")
async def get_wallet_detail(address: str):
    """获取钱包详情"""
    try:
        profile = await wallet_analyzer.analyze_wallet(address, force_refresh=False)

        if not profile:
            raise HTTPException(status_code=404, detail="钱包未找到")

        return {
            "address": profile.address,
            "radar_score": profile.radar_score,
            "tags": profile.tags,
            "total_trades": profile.total_trades,
            "unique_markets": profile.unique_markets,
            "total_volume": profile.total_volume,
            "avg_trade_size": profile.avg_trade_size,
            "max_trade_size": profile.max_trade_size,
            "win_rate": profile.win_rate,
            "first_trade": profile.first_trade.isoformat() if profile.first_trade else None,
            "total_pnl": profile.total_pnl,
            "realized_pnl": profile.realized_pnl,
            "unrealized_pnl": profile.unrealized_pnl,
            "profitable_positions": profile.profitable_positions,
            "losing_positions": profile.losing_positions,
            "current_positions": profile.current_positions,
            "analyzed_trades": profile.analyzed_trades,
            "is_full_history": profile.is_full_history,
            "last_updated": profile.last_updated.isoformat() if profile.last_updated else None
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"获取钱包详情失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/markets")
async def get_markets(
    keyword: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200)
):
    """获取热门市场列表"""
    try:
        markets = await polymarket_client.get_markets(
            limit=limit,
            active=True,
            order="-volume"
        )

        if keyword:
            keyword_lower = keyword.lower()
            markets = [m for m in markets if keyword_lower in m.question.lower()]

        return {
            "total": len(markets),
            "items": [
                {
                    "condition_id": m.condition_id,
                    "question": m.question,
                    "slug": m.slug,
                    "volume": m.volume or 0,
                    "liquidity": m.liquidity or 0,
                    "yes_price": m.tokens[0].price if m.tokens else None
                }
                for m in markets
            ]
        }

    except Exception as e:
        logger.error(f"获取市场列表失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/market/{condition_id}/holders")
async def get_market_holders(condition_id: str, limit: int = Query(30, ge=1, le=100)):
    """获取市场持仓者"""
    try:
        holders = await polymarket_client.get_holders(condition_id, limit=limit)

        return {
            "total": len(holders),
            "items": [
                {
                    "address": h.address,
                    "position_size": h.position_size,
                    "value": h.value
                }
                for h in holders
            ]
        }

    except Exception as e:
        logger.error(f"获取持仓者失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/score-distribution")
async def get_score_distribution():
    """获取评分分布数据（用于图表）"""
    try:
        async with get_session() as session:
            # 按评分区间统计 (Wallet 使用 address 作为主键)
            ranges = [
                (0, 30, "0-30"),
                (30, 50, "30-50"),
                (50, 60, "50-60"),
                (60, 80, "60-80"),
                (80, 100, "80-100")
            ]

            distribution = []
            for min_score, max_score, label in ranges:
                result = await session.execute(
                    select(func.count(Wallet.address)).where(
                        Wallet.radar_score >= min_score,
                        Wallet.radar_score < max_score
                    )
                )
                count = result.scalar() or 0
                distribution.append({
                    "range": label,
                    "count": count
                })

            return distribution

    except Exception as e:
        logger.error(f"获取评分分布失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/alerts-trend")
async def get_alerts_trend(days: int = Query(7, ge=1, le=30)):
    """获取预警趋势数据（用于图表）"""
    try:
        async with get_session() as session:
            trend = []
            # 使用 naive datetime，不带时区
            now = datetime.utcnow()

            for i in range(days - 1, -1, -1):
                day_start = (now - timedelta(days=i)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                day_end = day_start + timedelta(days=1)

                # Alert 使用 created_at 作为时间字段
                result = await session.execute(
                    select(func.count(Alert.id)).where(
                        Alert.created_at >= day_start,
                        Alert.created_at < day_end
                    )
                )
                count = result.scalar() or 0

                trend.append({
                    "date": day_start.strftime("%m-%d"),
                    "count": count
                })

            return trend

    except Exception as e:
        logger.error(f"获取预警趋势失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/tag-stats")
async def get_tag_stats():
    """获取标签统计数据"""
    try:
        async with get_session() as session:
            result = await session.execute(
                select(Wallet).where(Wallet.radar_score >= 50)
            )
            wallets = result.scalars().all()

            tag_counts = {}
            for w in wallets:
                for tag in (w.tags or []):
                    tag_counts[tag] = tag_counts.get(tag, 0) + 1

            # 排序并返回
            sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)

            return [
                {"tag": tag, "count": count}
                for tag, count in sorted_tags[:10]
            ]

    except Exception as e:
        logger.error(f"获取标签统计失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ==================== 启动函数 ====================

def create_app():
    """创建应用实例"""
    return app
