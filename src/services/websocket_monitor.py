"""
WebSocket 实时监控服务
订阅 Polymarket WebSocket 获取实时交易数据
"""
import asyncio
import json
from typing import Optional, Callable, List, Dict, Set
from datetime import datetime

try:
    import websockets
    WEBSOCKETS_AVAILABLE = True
except ImportError:
    WEBSOCKETS_AVAILABLE = False

from config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class WebSocketMonitor:
    """WebSocket 实时监控器"""

    def __init__(self):
        self.ws_url = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
        self.is_running = False
        self._ws = None
        self._task: Optional[asyncio.Task] = None
        self._subscribed_tokens: Set[str] = set()
        self._trade_callback: Optional[Callable] = None
        self._price_callback: Optional[Callable] = None
        self._reconnect_delay = 5
        self._max_reconnect_delay = 60

    def set_trade_callback(self, callback: Callable):
        """设置交易回调函数"""
        self._trade_callback = callback

    def set_price_callback(self, callback: Callable):
        """设置价格回调函数"""
        self._price_callback = callback

    async def start(self, token_ids: List[str] = None):
        """启动 WebSocket 监控"""
        if not WEBSOCKETS_AVAILABLE:
            logger.warning("⚠️ websockets 库未安装，WebSocket 监控不可用")
            logger.info("  安装方法: pip install websockets")
            return False

        if self.is_running:
            logger.warning("⚠️ WebSocket 监控已在运行")
            return True

        if token_ids:
            self._subscribed_tokens = set(token_ids)

        self.is_running = True
        self._task = asyncio.create_task(self._monitor_loop())
        logger.info("✅ WebSocket 监控服务已启动")
        return True

    async def stop(self):
        """停止 WebSocket 监控"""
        self.is_running = False

        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

        logger.info("⏹️ WebSocket 监控服务已停止")

    def _is_connected(self) -> bool:
        """检查 WebSocket 是否已连接"""
        if self._ws is None:
            return False
        try:
            # websockets >= 11.0 使用 state 属性
            # websockets < 11.0 使用 open 属性
            if hasattr(self._ws, 'state'):
                # 新版本: state 是 State 枚举
                from websockets.protocol import State
                return self._ws.state == State.OPEN
            elif hasattr(self._ws, 'open'):
                # 旧版本
                return self._ws.open
            else:
                # 尝试检查是否可用
                return True
        except Exception:
            return False

    async def subscribe_tokens(self, token_ids: List[str]):
        """订阅新的 token"""
        new_tokens = set(token_ids) - self._subscribed_tokens
        if not new_tokens:
            return

        self._subscribed_tokens.update(new_tokens)

        if self._ws and self._is_connected():
            try:
                subscribe_msg = {
                    "auth": {},
                    "markets": list(new_tokens)
                }
                await self._ws.send(json.dumps(subscribe_msg))
                logger.debug(f"📡 订阅 {len(new_tokens)} 个新 token")
            except Exception as e:
                logger.warning(f"订阅 token 失败: {e}")

    async def unsubscribe_tokens(self, token_ids: List[str]):
        """取消订阅 token"""
        self._subscribed_tokens -= set(token_ids)
        # WebSocket 需要重新连接来取消订阅
        # 这里简单处理，下次重连时会使用新的订阅列表

    async def _monitor_loop(self):
        """WebSocket 监控主循环"""
        reconnect_delay = self._reconnect_delay

        while self.is_running:
            try:
                await self._connect_and_listen()
                reconnect_delay = self._reconnect_delay  # 重置延迟
            except asyncio.CancelledError:
                break
            except Exception as e:
                error_msg = str(e)
                # 忽略常见的非致命错误
                if "no close frame" in error_msg.lower():
                    logger.debug(f"WebSocket 连接被服务器关闭，准备重连...")
                elif "connection closed" in error_msg.lower():
                    logger.debug(f"WebSocket 连接已关闭，准备重连...")
                else:
                    logger.warning(f"⚠️ WebSocket 连接异常: {e}")

            if self.is_running:
                logger.debug(f"🔄 {reconnect_delay} 秒后重新连接...")
                await asyncio.sleep(reconnect_delay)
                # 使用较小的递增，避免等待太久
                reconnect_delay = min(reconnect_delay + 5, self._max_reconnect_delay)

    async def _connect_and_listen(self):
        """连接并监听 WebSocket"""
        logger.info("🔌 正在连接 WebSocket...")

        try:
            async with websockets.connect(
                self.ws_url,
                ping_interval=20,
                ping_timeout=20,
                close_timeout=10,
                max_size=10 * 1024 * 1024,  # 10MB
            ) as ws:
                self._ws = ws
                logger.info("✅ WebSocket 已连接")

                # 订阅 token
                if self._subscribed_tokens:
                    subscribe_msg = {
                        "auth": {},
                        "markets": list(self._subscribed_tokens)
                    }
                    await ws.send(json.dumps(subscribe_msg))
                    logger.info(f"📡 已订阅 {len(self._subscribed_tokens)} 个市场")

                # 监听消息
                async for message in ws:
                    if not self.is_running:
                        break
                    try:
                        await self._handle_message(message)
                    except Exception as e:
                        logger.debug(f"处理消息失败: {e}")
        finally:
            self._ws = None

    async def _handle_message(self, message: str):
        """处理 WebSocket 消息"""
        try:
            data = json.loads(message)
        except json.JSONDecodeError:
            return

        event_type = data.get("event_type")

        if event_type == "last_trade_price":
            # 最新成交价
            await self._handle_trade(data)

        elif event_type == "price_change":
            # 价格变化
            await self._handle_price_change(data)

        elif event_type == "book":
            # 订单簿更新
            pass  # 暂不处理

    async def _handle_trade(self, data: dict):
        """处理交易消息"""
        if not self._trade_callback:
            return

        try:
            trade_info = {
                "token_id": data.get("asset_id") or data.get("market"),
                "price": float(data.get("price", 0)),
                "size": float(data.get("size", 0)),
                "side": data.get("side"),
                "timestamp": data.get("timestamp") or int(datetime.utcnow().timestamp()),
            }

            # 只关注大额交易
            if trade_info["size"] >= settings.smart_wallet_min_amount:
                await self._trade_callback(trade_info)

        except Exception as e:
            logger.debug(f"处理交易消息失败: {e}")

    async def _handle_price_change(self, data: dict):
        """处理价格变化消息"""
        if not self._price_callback:
            return

        try:
            price_info = {
                "token_id": data.get("asset_id") or data.get("market"),
                "price": float(data.get("price", 0)),
                "timestamp": int(datetime.utcnow().timestamp()),
            }

            await self._price_callback(price_info)

        except Exception as e:
            logger.debug(f"处理价格消息失败: {e}")

    async def get_status(self) -> Dict:
        """获取监控状态"""
        return {
            "is_running": self.is_running,
            "is_connected": self._is_connected(),
            "subscribed_tokens": len(self._subscribed_tokens),
            "websockets_available": WEBSOCKETS_AVAILABLE,
        }


# 创建全局实例
websocket_monitor = WebSocketMonitor()
