"""
Telegram Bot 主程序
负责 Bot 初始化、命令注册和预警推送
"""
import asyncio
from datetime import datetime
from telegram import Update, Bot
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters
)
from telegram.constants import ParseMode

from config.settings import get_settings
from src.bot.handlers import bot_handlers
from src.services.alert_service import alert_service
from src.services.scanner import market_scanner
from src.services.smart_wallet_monitor import smart_wallet_monitor
from src.db.database import init_db
from src.db.cache import cache
from src.db.models import UserSubscription
from src.utils.logger import get_logger, print_banner, print_status
from sqlalchemy import select
from src.db.database import get_session

logger = get_logger(__name__)
settings = get_settings()


class TelegramBot:
    """Telegram Bot 主类"""

    def __init__(self):
        self.app: Application = None
        self.bot: Bot = None
        self._alert_task: asyncio.Task = None
        self._is_running = False

    async def initialize(self):
        """初始化 Bot"""
        if not settings.telegram_bot_token:
            logger.error("❌ 未配置 TELEGRAM_BOT_TOKEN")
            raise ValueError("请在 .env 文件中配置 TELEGRAM_BOT_TOKEN")

        # 创建 Application，增加超时配置
        self.app = (
            Application.builder()
            .token(settings.telegram_bot_token)
            .connect_timeout(30.0)
            .read_timeout(30.0)
            .write_timeout(30.0)
            .build()
        )
        self.bot = self.app.bot

        # 注册命令处理器
        self._register_handlers()

        logger.info("✅ Telegram Bot 初始化完成")

    def _register_handlers(self):
        """注册命令处理器"""
        handlers = bot_handlers

        # 基础命令
        self.app.add_handler(CommandHandler("start", handlers.start))
        self.app.add_handler(CommandHandler("help", handlers.help))
        self.app.add_handler(CommandHandler("upgrade", handlers.upgrade))
        self.app.add_handler(CommandHandler("status", handlers.status))

        # 预警命令
        self.app.add_handler(CommandHandler("alerts", handlers.alerts))
        self.app.add_handler(CommandHandler("alerts1", handlers.alerts_level1))
        self.app.add_handler(CommandHandler("alerts2", handlers.alerts_level2))

        # 查询命令
        self.app.add_handler(CommandHandler("wallet", handlers.wallet))
        self.app.add_handler(CommandHandler("top", handlers.top))
        self.app.add_handler(CommandHandler("smart", handlers.smart))
        self.app.add_handler(CommandHandler("new", handlers.new_wallets))
        self.app.add_handler(CommandHandler("market", handlers.market_search))
        self.app.add_handler(CommandHandler("holders", handlers.holders))
        self.app.add_handler(CommandHandler("filter", handlers.filter_wallets))

        # 关联分析命令
        self.app.add_handler(CommandHandler("cluster", handlers.cluster))
        self.app.add_handler(CommandHandler("mcluster", handlers.market_cluster))

        # 扫描命令
        self.app.add_handler(CommandHandler("scan", handlers.scan))

        # 订阅命令
        self.app.add_handler(CommandHandler("follow", handlers.follow))
        self.app.add_handler(CommandHandler("unfollow", handlers.unfollow))
        self.app.add_handler(CommandHandler("following", handlers.following))

        # 设置命令
        self.app.add_handler(CommandHandler("settings", handlers.settings_cmd))

        # 管理员命令
        self.app.add_handler(CommandHandler("admin", handlers.admin))
        self.app.add_handler(CommandHandler("setlevel", handlers.setlevel))
        self.app.add_handler(CommandHandler("getuser", handlers.getuser))
        self.app.add_handler(CommandHandler("config", handlers.config_cmd))
        self.app.add_handler(CommandHandler("promo", handlers.promo))

        # 回调处理
        self.app.add_handler(CallbackQueryHandler(handlers.callback_handler))

        logger.info("✅ 已注册 26 个命令处理器")

    async def start_alert_pusher(self):
        """启动预警推送任务"""
        self._alert_task = asyncio.create_task(self._alert_push_loop())
        logger.info("✅ 预警推送服务已启动")

    async def stop_alert_pusher(self):
        """停止预警推送任务"""
        if self._alert_task:
            self._alert_task.cancel()
            try:
                await self._alert_task
            except asyncio.CancelledError:
                pass
        logger.info("⏹️ 预警推送服务已停止")

    async def start_scheduler(self):
        """启动定时任务"""
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())
        logger.info("✅ 定时任务服务已启动")

    async def stop_scheduler(self):
        """停止定时任务"""
        if self._scheduler_task:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
        logger.info("⏹️ 定时任务服务已停止")

    async def _scheduler_loop(self):
        """定时任务循环 - 处理每日重置和会员过期检查"""
        from src.services.permission_service import (
            reset_daily_limits,
            check_expired_members,
            get_expiring_members
        )

        last_daily_reset = None
        last_hourly_check = None
        last_expiry_notify = None

        while True:
            try:
                # 使用不带时区的 UTC 时间
                now = datetime.utcnow()
                today = now.date()
                current_hour = now.hour

                # 每日重置（UTC 00:00）
                if last_daily_reset != today and current_hour == 0:
                    logger.info("🔄 执行每日使用次数重置...")
                    await reset_daily_limits()
                    last_daily_reset = today

                # 每小时检查会员过期
                if last_hourly_check != current_hour:
                    logger.info("🔍 检查会员过期状态...")
                    expired_count = await check_expired_members(self.bot)
                    if expired_count > 0:
                        logger.info(f"📢 已处理 {expired_count} 个过期会员")
                    last_hourly_check = current_hour

                # 每天检查一次即将过期的会员（UTC 12:00 发送提醒）
                if last_expiry_notify != today and current_hour == 12:
                    expiring_users = await get_expiring_members(days=3)
                    for user in expiring_users:
                        try:
                            days_left = (user.member_expires - now).days
                            await self.bot.send_message(
                                chat_id=user.chat_id,
                                text=(
                                    f"📢 <b>会员即将到期提醒</b>\n\n"
                                    f"您的会员将在 <b>{days_left}</b> 天后到期。\n\n"
                                    f"续费请联系管理员: @isdanianx\n"
                                    f"或使用 /upgrade 查看套餐详情"
                                ),
                                parse_mode=ParseMode.HTML
                            )
                        except Exception as e:
                            logger.warning(f"发送到期提醒失败 {user.chat_id}: {e}")
                    last_expiry_notify = today

            except Exception as e:
                logger.error(f"❌ 定时任务出错: {e}")

            # 每分钟检查一次
            await asyncio.sleep(60)

    async def _alert_push_loop(self):
        """预警推送循环 - 每5秒检查一次未发送的预警"""
        while True:
            try:
                await self._process_alerts()
            except Exception as e:
                logger.error(f"❌ 预警推送出错: {e}")

            await asyncio.sleep(5)

    async def _process_alerts(self):
        """处理并推送预警给订阅用户和Admin"""
        from src.services.permission_service import permission_service, MemberLevel

        # 获取未发送的预警
        alerts = await alert_service.get_unsent_alerts(limit=10)

        if not alerts:
            return

        # 获取所有活跃订阅者（包括 Admin）
        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.is_active == True)
            )
            subscribers = list(result.scalars().all())

        for alert in alerts:
            message = await alert_service.format_alert_message(alert)

            # 发送给符合条件的用户（包括 Admin）
            for sub in subscribers:
                # 获取用户可接收的预警级别
                allowed_levels = await permission_service.get_alert_levels(sub.chat_id)

                # 检查此预警级别是否在用户权限范围内
                if alert.level not in allowed_levels:
                    continue

                # 检查用户设置的最低预警级别
                # alert_level_min 表示用户愿意接收的最低优先级（数字越大优先级越低）
                # 例如：alert_level_min=2 表示接收 1级和2级，不接收3级
                if alert.level > sub.alert_level_min:
                    continue

                try:
                    await self.bot.send_message(
                        chat_id=sub.chat_id,
                        text=message,
                        parse_mode=ParseMode.HTML
                    )
                    logger.debug(f"📤 预警已推送到用户 {sub.chat_id}")
                except Exception as e:
                    logger.warning(f"❌ 推送失败 {sub.chat_id}: {e}")

            # 标记已发送
            await alert_service.mark_alert_sent(alert.id)

    async def send_message(self, chat_id: str, message: str):
        """发送消息给指定用户"""
        try:
            await self.bot.send_message(
                chat_id=chat_id,
                text=message,
                parse_mode=ParseMode.HTML
            )
            return True
        except Exception as e:
            logger.error(f"❌ 发送消息失败: {e}")
            return False

    async def broadcast(self, message: str, level_filter: int = None):
        """广播消息给所有订阅者"""
        async with get_session() as session:
            query = select(UserSubscription).where(UserSubscription.is_active == True)
            if level_filter:
                query = query.where(UserSubscription.alert_level_min >= level_filter)

            result = await session.execute(query)
            subscribers = list(result.scalars().all())

        sent = 0
        for sub in subscribers:
            try:
                await self.bot.send_message(
                    chat_id=sub.chat_id,
                    text=message,
                    parse_mode=ParseMode.HTML
                )
                sent += 1
            except Exception as e:
                logger.warning(f"❌ 广播失败 {sub.chat_id}: {e}")

        return sent

    async def _handle_followed_wallet_trade(self, alert_data: dict):
        """处理关注钱包的交易 - 推送给关注者"""
        trade = alert_data.get("trade", {})
        wallet = alert_data.get("wallet_address", "")
        followers = alert_data.get("followers", [])

        if not followers:
            return

        # 交易方向
        side = trade.get("side", "UNKNOWN")
        side_emoji = "🟢 买入" if side == "BUY" else "🔴 卖出" if side == "SELL" else "⚪ 交易"

        # 交易金额
        usdc_size = trade.get("usdc_size", 0) or trade.get("size", 0) or 0

        # 交易时间
        trade_ts = trade.get("timestamp", 0)
        if trade_ts:
            utc_time = datetime.utcfromtimestamp(trade_ts)
            beijing_time = datetime.utcfromtimestamp(trade_ts + 8 * 3600)
            trade_time = f"{utc_time.strftime('%Y-%m-%d %H:%M:%S')} UTC\n<b>北京:</b> {beijing_time.strftime('%Y-%m-%d %H:%M:%S')}"
        else:
            trade_time = "N/A"

        # 获取市场链接
        market_title = (trade.get('market') or 'Unknown')[:50]
        slug = trade.get("slug")
        if slug:
            market_link = f'<a href="https://polymarket.com/event/{slug}">{market_title}</a>'
        else:
            market_link = market_title

        message = f"""
⭐ <b>关注钱包交易</b>

<b>钱包:</b> <code>{wallet}</code>

<b>交易:</b> {side_emoji} <b>${usdc_size:,.2f}</b>
<b>价格:</b> {trade.get('price', 0):.2f}
<b>结果:</b> {trade.get('outcome', 'N/A')}
<b>时间:</b> {trade_time}

<b>市场:</b> {market_link}
"""

        # 推送给每个关注者
        for chat_id in followers:
            try:
                await self.bot.send_message(
                    chat_id=chat_id,
                    text=message,
                    parse_mode=ParseMode.HTML
                )
                logger.debug(f"📤 关注钱包交易已推送给用户 {chat_id}")
            except Exception as e:
                logger.warning(f"❌ 推送关注钱包交易给 {chat_id} 失败: {e}")

    async def _handle_smart_wallet_trade(self, alert_data: dict):
        """处理聪明钱包交易预警 - 只推送到频道"""
        trade = alert_data.get("trade", {})
        wallet = alert_data.get("wallet_address", "")
        score = alert_data.get("radar_score", 0)
        tags = alert_data.get("tags", [])

        # 评分颜色
        score_emoji = "🔴" if score >= 80 else "🟠" if score >= 60 else "🟡"

        # 交易方向
        side = trade.get("side", "UNKNOWN")
        side_emoji = "🟢 买入" if side == "BUY" else "🔴 卖出" if side == "SELL" else "⚪ 交易"

        # 标签格式化
        tags_str = " ".join([f"#{t}" for t in tags[:3]]) if tags else ""

        # 交易金额
        usdc_size = trade.get("usdc_size", 0) or trade.get("size", 0) or 0

        # 交易时间
        trade_ts = trade.get("timestamp", 0)
        if trade_ts:
            utc_time = datetime.utcfromtimestamp(trade_ts)
            beijing_time = datetime.utcfromtimestamp(trade_ts + 8 * 3600)  # UTC+8
            trade_time = f"{utc_time.strftime('%Y-%m-%d %H:%M:%S')} UTC\n<b>北京:</b> {beijing_time.strftime('%Y-%m-%d %H:%M:%S')}"
        else:
            trade_time = "N/A"

        # 获取市场链接
        market_title = (trade.get('market') or 'Unknown')[:50]
        slug = trade.get("slug")
        if slug:
            market_link = f'<a href="https://polymarket.com/event/{slug}">{market_title}</a>'
        else:
            market_link = market_title

        message = f"""
🧠 <b>聪明钱包交易</b>

<b>钱包:</b> <code>{wallet}</code>
<b>评分:</b> {score_emoji} {score:.0f}/100 {tags_str}

<b>交易:</b> {side_emoji} <b>${usdc_size:,.2f}</b>
<b>价格:</b> {trade.get('price', 0):.2f}
<b>结果:</b> {trade.get('outcome', 'N/A')}
<b>时间:</b> {trade_time}

<b>市场:</b> {market_link}
"""

        # 只推送到频道
        if settings.telegram_channel_id:
            try:
                await self.bot.send_message(
                    chat_id=settings.telegram_channel_id,
                    text=message,
                    parse_mode=ParseMode.HTML
                )
            except Exception as e:
                logger.error(f"❌ 推送到频道失败: {e}")

    async def run(self):
        """运行 Bot"""
        # 打印启动横幅
        print_banner()

        # 初始化 Bot
        logger.info("🚀 正在初始化系统...")
        await self.initialize()

        # 初始化数据库
        logger.info("📦 正在连接数据库...")
        await init_db()
        logger.info("✅ 数据库连接成功")

        # 连接 Redis
        logger.info("📦 正在连接 Redis...")
        redis_ok = await cache.connect()
        if not redis_ok:
            logger.warning("⚠️ Redis 未连接，将在无缓存模式下运行")

        # 启动预警推送
        await self.start_alert_pusher()

        # 启动定时任务（每日重置、会员过期检查等）
        await self.start_scheduler()

        # 启动市场扫描器
        logger.info("🔍 正在启动市场扫描器...")
        await market_scanner.start()

        # 启动聪明钱包监控器
        logger.info("👀 正在启动聪明钱包监控器...")
        smart_wallet_monitor.set_alert_callback(self._handle_smart_wallet_trade)
        smart_wallet_monitor.set_followed_wallet_callback(self._handle_followed_wallet_trade)
        await smart_wallet_monitor.start()

        # 运行 Bot
        logger.info("🤖 正在连接 Telegram...")
        await self.app.initialize()
        await self.app.start()
        await self.app.updater.start_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True
        )

        self._is_running = True

        # 打印状态信息
        monitor_stats = await smart_wallet_monitor.get_monitor_stats()
        print_status("🟢 系统启动成功", {
            "Telegram Bot": "已连接",
            "数据库": "已连接",
            "Redis 缓存": "已连接" if redis_ok else "未连接（功能受限）",
            "市场扫描器": f"运行中（间隔 {settings.scan_interval_seconds} 秒）",
            "钱包监控器": f"运行中（监控 {monitor_stats['monitored_wallets']} 个钱包）",
            "预警推送": "运行中",
        })

        print("💡 提示: 按 Ctrl+C 停止服务\n")

        # 保持运行
        try:
            while True:
                await asyncio.sleep(1)
        except asyncio.CancelledError:
            pass

    async def shutdown(self):
        """关闭 Bot"""
        logger.info("🛑 正在关闭系统...")

        # 停止扫描器
        await market_scanner.stop()
        logger.info("⏹️ 市场扫描器已停止")

        # 停止监控器
        await smart_wallet_monitor.stop()
        logger.info("⏹️ 聪明钱包监控器已停止")

        # 停止预警推送
        await self.stop_alert_pusher()

        # 关闭 Redis
        await cache.disconnect()
        logger.info("⏹️ Redis 连接已关闭")

        # 停止 Bot（只在成功启动后才停止）
        if self.app and self._is_running:
            try:
                await self.app.updater.stop()
                await self.app.stop()
                await self.app.shutdown()
            except Exception as e:
                logger.warning(f"⚠️ 关闭 Bot 时出错: {e}")
        elif self.app:
            try:
                await self.app.shutdown()
            except Exception:
                pass

        self._is_running = False
        logger.info("👋 系统已关闭，再见！")


# 创建全局 Bot 实例
telegram_bot = TelegramBot()


async def main():
    """主函数"""
    from src.utils.logger import setup_logger
    setup_logger()

    bot = TelegramBot()

    try:
        await bot.run()
    except KeyboardInterrupt:
        logger.info("📍 收到停止信号")
    finally:
        await bot.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
