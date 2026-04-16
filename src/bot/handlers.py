"""
Telegram Bot 处理器
定义所有命令和消息处理函数
"""
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Optional
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ContextTypes
from telegram.constants import ParseMode

from config.settings import get_settings
from src.services.wallet_analyzer import wallet_analyzer
from src.services.alert_service import alert_service
from src.services.scanner import market_scanner
from src.services.smart_wallet_monitor import smart_wallet_monitor
from src.services.permission_service import permission_service, MemberLevel
from src.db.database import get_session
from src.db.models import UserSubscription
from src.utils.logger import get_logger
from sqlalchemy import select, update as sql_update
from sqlalchemy.orm.attributes import flag_modified

logger = get_logger(__name__)
settings = get_settings()


class BotHandlers:
    """Bot 命令处理器"""

    # ==================== 基础命令 ====================

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """启动命令"""
        user = update.effective_user
        chat_id = str(update.effective_chat.id)

        # 保存用户
        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            sub = result.scalar_one_or_none()

            if not sub:
                sub = UserSubscription(
                    chat_id=chat_id,
                    username=user.username,
                    is_active=True,
                    member_level=MemberLevel.FREE
                )
                session.add(sub)

        # 获取用户等级
        level = await permission_service.get_user_level(chat_id)
        level_name = permission_service.get_level_name(level)
        level_emoji = permission_service.get_level_emoji(level)

        welcome_message = f"""
👋 欢迎使用 <b>Polymarket 智能钱包追踪系统</b>!

{level_emoji} 当前等级: <b>{level_name}</b>
🆔 用户ID: <code>{chat_id}</code>

我可以帮你:
• 🔍 监控聪明钱交易动态
• 🚨 实时推送可疑交易预警
• 📊 分析钱包交易行为
• ⭐ 关注钱包获取交易推送

<b>快速开始:</b>
/wallet [地址] - 查询钱包详情
/smart - 查看聪明钱包交易
/follow [地址] - 关注钱包
/upgrade - 升级会员

/help - 查看完整帮助
"""
        await update.message.reply_text(welcome_message, parse_mode=ParseMode.HTML)

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """帮助命令 - 根据用户等级显示不同内容"""
        chat_id = str(update.effective_chat.id)
        level = await permission_service.get_user_level(chat_id)

        # 基础帮助
        help_text = """
📖 <b>命令帮助</b>

<b>基础命令:</b>
/start - 开始使用
/help - 显示此帮助
/upgrade - 升级会员
/wallet [地址] - 查询钱包详情
/smart [地址] - 查看钱包交易记录
/market [关键词] - 搜索市场
/follow [地址] - 关注钱包
/unfollow [地址] - 取消关注
/following - 查看关注列表
"""

        # VIP及以上功能
        if level >= MemberLevel.VIP:
            help_text += """
<b>会员功能:</b>
/status - 系统状态
/settings - 预警设置
/alerts - 查看预警列表
/alerts2 - 只看二级预警
/top - 高分钱包排行
/new - 新钱包大额交易
/filter - 高级筛选
/holders [id] - 市场持仓者
/cluster [地址] - 关联钱包分析
/scan - 手动扫描
"""

        # Pro及以上功能
        if level >= MemberLevel.PRO:
            help_text += """/alerts1 - 只看一级预警
/mcluster [id] - 市场集群检测
"""

        # Admin功能
        if level >= MemberLevel.ADMIN:
            help_text += """
<b>管理员命令:</b>
/admin - 管理员面板
/setlevel [用户ID] [等级] [天数] - 设置会员
/getuser [用户ID] - 查看用户信息
/config - 查看/修改系统配置
"""

        help_text += """
<b>预警级别说明:</b>
🚨 一级 - 评分≥80，高度可疑
⚠️ 二级 - 评分60-80，中度可疑
📢 三级 - 评分50-60，值得关注

<b>钱包标签:</b>
🔥超新 🎯狙击手 🐋大户 💎巨鲸 🏆高胜率 ⚡闪电 🔮先知
"""
        await update.message.reply_text(help_text, parse_mode=ParseMode.HTML)

    async def upgrade(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """升级会员"""
        chat_id = str(update.effective_chat.id)
        level = await permission_service.get_user_level(chat_id)
        level_name = permission_service.get_level_name(level)
        level_emoji = permission_service.get_level_emoji(level)

        # 获取用户信息
        user = await permission_service.get_user(chat_id)
        expires_text = ""
        if user and user.member_expires:
            expires_text = f"\n📅 到期时间: {user.member_expires.strftime('%Y-%m-%d %H:%M')} UTC"

        # 获取套餐文案（支持特惠）
        package_text = await permission_service.get_upgrade_text_async()

        message = f"""
{level_emoji} 当前等级: <b>{level_name}</b>{expires_text}

━━━━━━━━━━━━━━━━
{package_text}"""
        await update.message.reply_text(message, parse_mode=ParseMode.HTML)

    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """系统状态 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        # 权限检查
        if not await permission_service.check_permission(chat_id, "can_use_status"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("系统状态"),
                parse_mode=ParseMode.HTML
            )
            return

        stats = await alert_service.get_alert_stats(hours=24)
        monitor_stats = await smart_wallet_monitor.get_monitor_stats()

        # WebSocket 状态
        ws_status = "未启用"
        if monitor_stats.get("websocket"):
            ws = monitor_stats["websocket"]
            if ws.get("is_connected"):
                ws_status = f"🟢 已连接 ({ws.get('subscribed_tokens', 0)} 市场)"
            elif ws.get("is_running"):
                ws_status = "🟡 重连中..."
            elif not ws.get("websockets_available"):
                ws_status = "❌ 未安装"
            else:
                ws_status = "🔴 已断开"

        status_text = f"""
📊 <b>系统状态</b>

<b>过去24小时预警:</b>
• 总计: {stats['total']}
• 一级: {stats['level_1']} 🚨
• 二级: {stats['level_2']} ⚠️
• 三级: {stats['level_3']} 📢
• 已发送: {stats['sent']}
• 待发送: {stats['pending']}

<b>扫描器:</b> {'🟢 运行中' if market_scanner.is_running else '🔴 已停止'}
<b>监控器:</b> {'🟢 运行中' if monitor_stats['is_running'] else '🔴 已停止'}
• 监控钱包: {monitor_stats['monitored_wallets']} 个
• 今日交易: {monitor_stats['today_trades']} 笔
<b>WebSocket:</b> {ws_status}

🕐 {datetime.now(tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC
"""
        await update.message.reply_text(status_text, parse_mode=ParseMode.HTML)

    # ==================== 预警命令 ====================

    async def alerts(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看预警 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        # 权限检查
        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("预警查看"),
                parse_mode=ParseMode.HTML
            )
            return

        # 获取限制
        limit = await permission_service.get_limit(chat_id, "alerts_limit")
        allowed_levels = await permission_service.get_alert_levels(chat_id)

        # 解析参数
        level = None
        if context.args:
            try:
                level = int(context.args[0])
                if level not in allowed_levels:
                    await update.message.reply_text(
                        f"⚠️ 您的会员等级无法查看 {level} 级预警\n\n使用 /upgrade 升级会员",
                        parse_mode=ParseMode.HTML
                    )
                    return
            except ValueError:
                pass

        alerts = await alert_service.get_recent_alerts(level=level, hours=24, limit=limit)

        # 按权限过滤
        alerts = [a for a in alerts if a.level in allowed_levels]

        if not alerts:
            await update.message.reply_text("📭 过去24小时没有预警")
            return

        # 发送预警
        for alert in alerts[:5]:
            message = await alert_service.format_alert_message(alert)
            await update.message.reply_text(message, parse_mode=ParseMode.HTML)
            await asyncio.sleep(0.3)

        if len(alerts) > 5:
            await update.message.reply_text(f"📋 还有 {len(alerts) - 5} 条预警")

    async def alerts_level1(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看一级预警 - 需要Pro"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts1"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("一级预警"),
                parse_mode=ParseMode.HTML
            )
            return

        context.args = ["1"]
        await self.alerts(update, context)

    async def alerts_level2(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看二级预警 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("预警查看"),
                parse_mode=ParseMode.HTML
            )
            return

        context.args = ["2"]
        await self.alerts(update, context)

    # ==================== 查询命令 ====================

    async def wallet(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查询钱包 - 有次数限制"""
        chat_id = str(update.effective_chat.id)

        if not context.args:
            await update.message.reply_text("❌ 请提供钱包地址\n用法: /wallet [地址]")
            return

        address = context.args[0].lower()

        if not address.startswith("0x") or len(address) != 42:
            await update.message.reply_text("❌ 无效的钱包地址格式")
            return

        # 检查使用次数
        allowed, used, limit = await permission_service.check_and_increment_usage(chat_id, "wallet")
        if not allowed:
            await update.message.reply_text(
                permission_service.get_limit_reached_text("查询", used, limit),
                parse_mode=ParseMode.HTML
            )
            return

        await update.message.reply_text(f"🔍 正在分析钱包... ({used}/{limit})")

        try:
            profile = await wallet_analyzer.analyze_wallet(address, force_refresh=True)

            if not profile:
                await update.message.reply_text("❌ 未找到该钱包的交易记录")
                return

            message = self._format_wallet_profile(profile)

            keyboard = [
                [
                    InlineKeyboardButton("📊 刷新", callback_data=f"refresh_{address}"),
                    InlineKeyboardButton("⭐ 关注", callback_data=f"follow_{address}")
                ]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            await update.message.reply_text(
                message,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup
            )

        except Exception as e:
            logger.error(f"查询钱包失败: {e}")
            await update.message.reply_text(f"❌ 查询失败: {str(e)}")

    async def top(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看高分钱包 - 需要VIP，支持标签筛选"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_top"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("高分钱包"),
                parse_mode=ParseMode.HTML
            )
            return

        # 解析标签参数
        tag_filter = None
        if context.args:
            tag_filter = context.args[0].lower()

        await update.message.reply_text("🔍 正在获取高分钱包...")

        try:
            limit = await permission_service.get_limit(chat_id, "top_limit")
            wallets = await wallet_analyzer.get_high_score_wallets(min_score=50, limit=limit)

            if not wallets:
                await update.message.reply_text("📭 暂无高分钱包数据，请先运行 /scan")
                return

            # 按标签筛选
            if tag_filter:
                wallets = [w for w in wallets if tag_filter in [t.lower() for t in (w.tags or [])]]
                if not wallets:
                    await update.message.reply_text(f"📭 没有找到标签为 #{tag_filter} 的钱包")
                    return

            # 显示第一页
            page = 0
            page_size = 10
            await self._send_top_page(update.message, wallets, page, page_size, tag_filter)

        except Exception as e:
            logger.error(f"获取高分钱包失败: {e}")
            await update.message.reply_text(f"❌ 获取失败: {str(e)}")

    async def _send_top_page(self, message, wallets, page: int, page_size: int, tag_filter: str = None, edit: bool = False):
        """发送 TOP 钱包分页"""
        total = len(wallets)
        total_pages = (total + page_size - 1) // page_size
        start = page * page_size
        end = min(start + page_size, total)

        tag_text = f" #{tag_filter}" if tag_filter else ""
        msg = f"🏆 <b>高分可疑钱包{tag_text} ({page + 1}/{total_pages})</b>\n\n"

        for i, w in enumerate(wallets[start:end], start + 1):
            score_emoji = "🔴" if w.radar_score >= 80 else "🟠" if w.radar_score >= 60 else "🟡"
            tags = " ".join([f"#{t}" for t in (w.tags or [])[:2]])

            msg += f"{i}. {score_emoji} <b>{w.radar_score:.0f}</b> "
            msg += f"<code>{w.address}</code>\n"
            msg += f"   ${w.total_volume:,.0f} | {w.unique_markets}个市场"
            if tags:
                msg += f" | {tags}"
            msg += "\n"

        msg += f"\n💡 点击地址复制，使用 /wallet 查询"
        msg += f"\n📌 按标签筛选: /top [标签名]"

        # 构建分页按钮
        keyboard = []
        nav_row = []

        if page > 0:
            callback = f"top_page_{page - 1}_{tag_filter or ''}"
            nav_row.append(InlineKeyboardButton("« 上一页", callback_data=callback))

        if page < total_pages - 1:
            callback = f"top_page_{page + 1}_{tag_filter or ''}"
            nav_row.append(InlineKeyboardButton("下一页 »", callback_data=callback))

        if nav_row:
            keyboard.append(nav_row)

        # 标签快捷筛选
        tag_row = [
            InlineKeyboardButton("🎯狙击手", callback_data="top_tag_sniper"),
            InlineKeyboardButton("🐋大户", callback_data="top_tag_whale"),
            InlineKeyboardButton("🔥超新", callback_data="top_tag_ultra_new"),
        ]
        keyboard.append(tag_row)

        if tag_filter:
            keyboard.append([InlineKeyboardButton("🔄 显示全部", callback_data="top_tag_all")])

        reply_markup = InlineKeyboardMarkup(keyboard)

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def smart(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看钱包交易记录 - 支持查询指定钱包"""
        chat_id = str(update.effective_chat.id)

        # 检查是否指定了钱包地址
        if not context.args:
            await update.message.reply_text(
                "用法: /smart [钱包地址]\n\n"
                "示例: /smart 0x1234...abcd\n\n"
                "获取指定钱包的最近交易记录"
            )
            return

        address = context.args[0].lower()

        if not address.startswith("0x") or len(address) != 42:
            await update.message.reply_text("❌ 无效的钱包地址格式")
            return

        await update.message.reply_text(f"🔍 正在获取钱包交易记录...")

        try:
            # 直接从 API 获取交易记录
            from src.api.polymarket_client import polymarket_client

            activities = await polymarket_client.get_activity(
                user=address,
                limit=50,
                sort_by="TIMESTAMP",
                sort_direction="DESC"
            )

            # 只保留交易类型
            trades = [a for a in activities if a.type.value == "TRADE"]

            if not trades:
                await update.message.reply_text(
                    f"📭 该钱包没有交易记录\n\n"
                    f"<code>{address}</code>",
                    parse_mode=ParseMode.HTML
                )
                return

            # 显示第一页
            await self._send_wallet_trades_page(update.message, address, trades, 0)

        except Exception as e:
            logger.error(f"获取钱包交易记录失败: {e}")
            await update.message.reply_text(f"❌ 获取失败: {str(e)}")

    async def _send_wallet_trades_page(self, message, address: str, trades, page: int, edit: bool = False):
        """发送钱包交易记录分页"""
        page_size = 5
        total = len(trades)
        total_pages = (total + page_size - 1) // page_size
        start = page * page_size
        end = min(start + page_size, total)

        msg = f"📜 <b>钱包交易记录</b> ({page + 1}/{total_pages})\n"
        msg += f"<code>{address}</code>\n\n"

        for i, t in enumerate(trades[start:end], start + 1):
            side_emoji = "🟢" if t.side and t.side.value == "BUY" else "🔴" if t.side and t.side.value == "SELL" else "⚪"
            side_text = "买入" if t.side and t.side.value == "BUY" else "卖出" if t.side and t.side.value == "SELL" else "交易"
            trade_time = datetime.fromtimestamp(t.timestamp).strftime('%m-%d %H:%M') if t.timestamp else "N/A"

            msg += f"{i}. {side_emoji} <b>{side_text}</b> ${t.usdc_size:,.2f}"
            if t.price:
                msg += f" @ {t.price:.2f}"
            msg += f"\n"
            msg += f"   📍 {(t.title or 'Unknown')}\n"
            msg += f"   🕐 {trade_time}\n\n"

        # 构建分页按钮
        keyboard = []
        nav_row = []

        if page > 0:
            nav_row.append(InlineKeyboardButton("« 上一页", callback_data=f"trades_{address}_{page - 1}"))

        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton("下一页 »", callback_data=f"trades_{address}_{page + 1}"))

        if nav_row:
            keyboard.append(nav_row)

        # 添加查看钱包详情按钮
        keyboard.append([
            InlineKeyboardButton("📊 钱包详情", callback_data=f"refresh_{address}"),
            InlineKeyboardButton("⭐ 关注", callback_data=f"follow_{address}")
        ])

        reply_markup = InlineKeyboardMarkup(keyboard)

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    # ==================== 新钱包大额交易 ====================

    async def new_wallets(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看新钱包大额交易 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("新钱包交易"),
                parse_mode=ParseMode.HTML
            )
            return

        await update.message.reply_text(
            "🔍 正在后台扫描新钱包大额交易...\n"
            "⏳ 预计需要30-60秒，完成后会自动通知你"
        )

        # 在后台运行扫描任务
        asyncio.create_task(self._scan_new_wallets_background(update.effective_chat.id, context))

    async def _scan_new_wallets_background(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE):
        """后台扫描新钱包大额交易"""
        try:
            from src.api.polymarket_client import polymarket_client

            markets = await polymarket_client.get_markets(
                limit=20,
                active=True,
                order="-volume"
            )

            if not markets:
                await context.bot.send_message(chat_id=chat_id, text="📭 未获取到市场数据")
                return

            new_wallet_trades = []
            scanned_wallets = set()  # 避免重复扫描同一钱包

            for market in markets[:10]:  # 减少到10个市场
                try:
                    holders = await polymarket_client.get_holders(
                        market.condition_id,
                        limit=15  # 减少持仓者数量
                    )

                    for holder in holders:
                        # 跳过已扫描的钱包
                        if holder.address in scanned_wallets:
                            continue
                        scanned_wallets.add(holder.address)

                        if holder.position_size < 1000:
                            continue

                        # 获取钱包活动
                        activities = await polymarket_client.get_activity(
                            user=holder.address,
                            limit=20,
                            sort_by="TIMESTAMP",
                            sort_direction="ASC"
                        )

                        if not activities:
                            continue

                        trades = [a for a in activities if a.type.value == "TRADE"]
                        if not trades:
                            continue

                        # 计算钱包年龄
                        first_trade_ts = trades[0].timestamp
                        wallet_age_hours = (datetime.now(tz=timezone.utc).timestamp() - first_trade_ts) / 3600

                        # 筛选条件：新钱包 + 大额交易
                        if wallet_age_hours <= 72:
                            max_trade = max(trades, key=lambda x: x.usdc_size)
                            if max_trade.usdc_size >= 5000:
                                new_wallet_trades.append({
                                    "address": holder.address,
                                    "age_hours": wallet_age_hours,
                                    "max_trade": max_trade.usdc_size,
                                    "total_trades": len(trades),
                                    "markets": len(set(t.condition_id for t in trades)),
                                    "market_title": market.question,
                                    "last_trade": trades[-1] if trades else None
                                })

                        await asyncio.sleep(0.1)  # 避免请求过快

                except Exception as e:
                    logger.debug(f"扫描市场失败: {e}")
                    continue

            if not new_wallet_trades:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text="📭 未发现新钱包大额交易\n\n"
                         "筛选条件:\n"
                         "• 钱包年龄 ≤ 72小时\n"
                         "• 最大单笔 ≥ $5,000"
                )
                return

            # 按最大交易额排序
            new_wallet_trades.sort(key=lambda x: x["max_trade"], reverse=True)

            # 发送结果
            await self._send_new_wallets_result(chat_id, context, new_wallet_trades)

        except Exception as e:
            logger.error(f"扫描新钱包失败: {e}")
            await context.bot.send_message(chat_id=chat_id, text=f"❌ 扫描失败: {str(e)}")

    async def _send_new_wallets_result(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE, wallets: list):
        """发送新钱包扫描结果"""
        total = len(wallets)
        msg = f"🔥 <b>新钱包大额交易</b>\n"
        msg += f"找到 {total} 个符合条件的钱包\n\n"

        for i, w in enumerate(wallets[:10], 1):  # 最多显示10个
            age_text = f"{w['age_hours']:.1f}小时" if w['age_hours'] < 24 else f"{w['age_hours']/24:.1f}天"

            msg += f"{i}. <code>{w['address']}</code>\n"
            msg += f"   💰 最大单笔: <b>${w['max_trade']:,.0f}</b>\n"
            msg += f"   ⏰ 钱包年龄: {age_text}\n"
            msg += f"   📊 交易数: {w['total_trades']} | 市场: {w['markets']}\n"
            msg += f"   📍 {w['market_title']}\n\n"

        msg += "💡 点击地址复制，使用 /wallet 查询详情"

        await context.bot.send_message(
            chat_id=chat_id,
            text=msg,
            parse_mode=ParseMode.HTML
        )

    async def _send_new_wallets_page(self, message, wallets, page: int, edit: bool = False):
        """发送新钱包交易分页"""
        page_size = 5
        total = len(wallets)
        total_pages = (total + page_size - 1) // page_size
        start = page * page_size
        end = min(start + page_size, total)

        msg = f"🔥 <b>新钱包大额交易</b> ({page + 1}/{total_pages})\n\n"

        for i, w in enumerate(wallets[start:end], start + 1):
            age_text = f"{w['age_hours']:.1f}小时" if w['age_hours'] < 24 else f"{w['age_hours']/24:.1f}天"

            msg += f"{i}. <code>{w['address']}</code>\n"
            msg += f"   💰 最大单笔: <b>${w['max_trade']:,.0f}</b>\n"
            msg += f"   ⏰ 钱包年龄: {age_text}\n"
            msg += f"   📊 交易数: {w['total_trades']} | 市场: {w['markets']}\n"
            msg += f"   📍 {w['market_title']}\n\n"

        msg += "💡 点击地址复制，使用 /wallet 查询详情"

        # 分页按钮
        keyboard = []
        nav_row = []

        if page > 0:
            nav_row.append(InlineKeyboardButton("« 上一页", callback_data=f"new_page_{page - 1}"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton("下一页 »", callback_data=f"new_page_{page + 1}"))

        if nav_row:
            keyboard.append(nav_row)

        reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    # ==================== 市场搜索 ====================

    async def market_search(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """搜索市场"""
        if not context.args:
            await update.message.reply_text(
                "用法: /market <关键词>\n\n"
                "示例:\n"
                "/market trump\n"
                "/market bitcoin\n"
                "/market election"
            )
            return

        keyword = " ".join(context.args).lower()
        await update.message.reply_text(f"🔍 正在搜索: {keyword}...")

        try:
            from src.api.polymarket_client import polymarket_client

            # 获取市场列表
            markets = await polymarket_client.get_markets(
                limit=200,
                active=True,
                order="-volume"
            )

            # 筛选匹配的市场
            matched = [m for m in markets if keyword in m.question.lower()]

            if not matched:
                await update.message.reply_text(f"📭 未找到包含 \"{keyword}\" 的市场")
                return

            # 显示结果
            await self._send_market_search_page(update.message, matched, keyword, 0)

        except Exception as e:
            logger.error(f"搜索市场失败: {e}")
            await update.message.reply_text(f"❌ 搜索失败: {str(e)}")

    async def _send_market_search_page(self, message, markets, keyword: str, page: int, edit: bool = False):
        """发送市场搜索结果分页"""
        page_size = 5
        total = len(markets)
        total_pages = (total + page_size - 1) // page_size
        start = page * page_size
        end = min(start + page_size, total)

        msg = f"🔍 <b>市场搜索: {keyword}</b> ({page + 1}/{total_pages})\n"
        msg += f"找到 {total} 个市场\n\n"

        for i, m in enumerate(markets[start:end], start + 1):
            volume_text = f"${m.volume:,.0f}" if m.volume else "N/A"
            liquidity_text = f"${m.liquidity:,.0f}" if m.liquidity else "N/A"

            # 获取当前价格
            yes_price = "N/A"
            if m.tokens and len(m.tokens) > 0:
                yes_price = f"{m.tokens[0].price:.2f}" if m.tokens[0].price else "N/A"

            msg += f"{i}. <b>{m.question}</b>\n"
            msg += f"   💰 交易量: {volume_text} | 流动性: {liquidity_text}\n"
            msg += f"   📊 YES价格: {yes_price}\n"
            msg += f"   🔗 <code>{m.condition_id}</code>\n\n"

        msg += "💡 使用 /holders [condition_id] 查看持仓者"

        # 分页按钮
        keyboard = []
        nav_row = []

        if page > 0:
            nav_row.append(InlineKeyboardButton("« 上一页", callback_data=f"market_{keyword}_{page - 1}"))
        if page < total_pages - 1:
            nav_row.append(InlineKeyboardButton("下一页 »", callback_data=f"market_{keyword}_{page + 1}"))

        if nav_row:
            keyboard.append(nav_row)

        reply_markup = InlineKeyboardMarkup(keyboard) if keyboard else None

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    # ==================== 市场持仓者 ====================

    async def holders(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看市场持仓者"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("持仓者查看"),
                parse_mode=ParseMode.HTML
            )
            return

        if not context.args:
            await update.message.reply_text(
                "用法: /holders [condition_id]\n\n"
                "先使用 /market 搜索市场获取 condition_id"
            )
            return

        condition_id = context.args[0]
        await update.message.reply_text("🔍 正在获取持仓者...")

        try:
            from src.api.polymarket_client import polymarket_client

            holders = await polymarket_client.get_holders(condition_id, limit=30)

            if not holders:
                await update.message.reply_text("📭 未找到持仓者数据")
                return

            # 获取市场信息
            markets = await polymarket_client.get_markets(limit=100, active=True)
            market = next((m for m in markets if m.condition_id == condition_id), None)
            market_title = market.question if market else "Unknown"

            msg = f"👥 <b>市场持仓者</b>\n"
            msg += f"📍 {market_title}\n\n"

            for i, h in enumerate(holders[:15], 1):
                position_text = f"${h.position_size:,.0f}" if h.position_size else "N/A"
                msg += f"{i}. <code>{h.address}</code>\n"
                msg += f"   💰 持仓: {position_text}\n"

            msg += f"\n💡 点击地址复制，使用 /wallet 查询详情"

            await update.message.reply_text(msg, parse_mode=ParseMode.HTML)

        except Exception as e:
            logger.error(f"获取持仓者失败: {e}")
            await update.message.reply_text(f"❌ 获取失败: {str(e)}")

    # ==================== 筛选命令 ====================

    async def filter_wallets(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """高级筛选钱包"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("钱包筛选"),
                parse_mode=ParseMode.HTML
            )
            return

        # 显示筛选菜单
        keyboard = [
            [
                InlineKeyboardButton("🔴 评分≥80", callback_data="filter_score_80"),
                InlineKeyboardButton("🟠 评分≥60", callback_data="filter_score_60"),
            ],
            [
                InlineKeyboardButton("🔥 超新钱包", callback_data="filter_tag_ultra_new"),
                InlineKeyboardButton("🎯 狙击手", callback_data="filter_tag_sniper"),
            ],
            [
                InlineKeyboardButton("🐋 大户", callback_data="filter_tag_whale"),
                InlineKeyboardButton("🏆 高胜率", callback_data="filter_tag_high_win_rate"),
            ],
            [
                InlineKeyboardButton("💎 巨鲸", callback_data="filter_tag_mega_whale"),
                InlineKeyboardButton("⚡ 闪电", callback_data="filter_tag_flash_trader"),
            ],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await update.message.reply_text(
            "🔍 <b>钱包筛选</b>\n\n"
            "选择筛选条件:\n\n"
            "<b>按评分:</b>\n"
            "• 🔴 评分≥80: 高度可疑钱包\n"
            "• 🟠 评分≥60: 中度可疑钱包\n\n"
            "<b>按标签:</b>\n"
            "• 🔥 超新: 创建≤24小时\n"
            "• 🎯 狙击手: 参与市场≤3个\n"
            "• 🐋 大户: 单笔≥$10,000\n"
            "• 💎 巨鲸: 单笔≥$50,000\n"
            "• 🏆 高胜率: 胜率≥70%\n"
            "• ⚡ 闪电: 快速交易者",
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )

    async def _handle_filter_callback(self, query, chat_id: str, data: str):
        """处理筛选回调"""
        try:
            wallets = await wallet_analyzer.get_high_score_wallets(min_score=0, limit=100)

            if not wallets:
                await query.edit_message_text("📭 暂无钱包数据")
                return

            if data.startswith("filter_score_"):
                min_score = int(data.replace("filter_score_", ""))
                wallets = [w for w in wallets if w.radar_score >= min_score]
                filter_text = f"评分≥{min_score}"

            elif data.startswith("filter_tag_"):
                tag = data.replace("filter_tag_", "")
                wallets = [w for w in wallets if tag in (w.tags or [])]
                tag_names = {
                    "ultra_new": "🔥超新",
                    "sniper": "🎯狙击手",
                    "whale": "🐋大户",
                    "mega_whale": "💎巨鲸",
                    "high_win_rate": "🏆高胜率",
                    "flash_trader": "⚡闪电"
                }
                filter_text = tag_names.get(tag, tag)

            if not wallets:
                await query.edit_message_text(f"📭 没有找到符合条件的钱包\n筛选: {filter_text}")
                return

            # 显示结果
            msg = f"🔍 <b>筛选结果: {filter_text}</b>\n"
            msg += f"找到 {len(wallets)} 个钱包\n\n"

            for i, w in enumerate(wallets[:10], 1):
                score_emoji = "🔴" if w.radar_score >= 80 else "🟠" if w.radar_score >= 60 else "🟡"
                tags = " ".join([f"#{t}" for t in (w.tags or [])[:2]])

                msg += f"{i}. {score_emoji} <b>{w.radar_score:.0f}</b> "
                msg += f"<code>{w.address}</code>\n"
                msg += f"   ${w.total_volume:,.0f} | {w.unique_markets}个市场"
                if tags:
                    msg += f" | {tags}"
                msg += "\n"

            msg += "\n💡 点击地址复制，使用 /wallet 查询"

            await query.edit_message_text(msg, parse_mode=ParseMode.HTML)

        except Exception as e:
            logger.error(f"筛选钱包失败: {e}")
            await query.edit_message_text(f"❌ 筛选失败: {str(e)}")

    # ==================== 扫描命令 ====================

    async def scan(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """手动扫描 - 需要VIP，有次数限制"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_scan"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("手动扫描"),
                parse_mode=ParseMode.HTML
            )
            return

        # 检查使用次数
        allowed, used, limit = await permission_service.check_and_increment_usage(chat_id, "scan")
        if not allowed:
            await update.message.reply_text(
                permission_service.get_limit_reached_text("扫描", used, limit),
                parse_mode=ParseMode.HTML
            )
            return

        await update.message.reply_text(
            f"🔄 扫描任务已启动 ({used}/{limit})\n"
            "📊 完成后会自动通知你"
        )

        asyncio.create_task(self._run_scan_and_notify(update.effective_chat.id, context))

    async def _run_scan_and_notify(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE):
        """后台执行扫描"""
        try:
            result = await market_scanner.scan_hot_markets()

            message = f"""
✅ <b>扫描完成</b>

• 扫描市场: {result['markets']}
• 分析钱包: {result['wallets']}
• 生成预警: {result['alerts']}

{'📬 新预警将自动推送！' if result['alerts'] > 0 else '📭 未发现新的可疑钱包'}
"""
            await context.bot.send_message(
                chat_id=chat_id,
                text=message,
                parse_mode=ParseMode.HTML
            )

        except Exception as e:
            logger.error(f"扫描失败: {e}")
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"❌ 扫描失败: {str(e)}"
            )

    # ==================== 关注命令 ====================

    async def follow(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """关注钱包 - 有数量限制"""
        chat_id = str(update.effective_chat.id)

        if not context.args:
            await update.message.reply_text("❌ 请提供钱包地址\n用法: /follow [地址]")
            return

        address = context.args[0].lower()

        # 检查关注数量限制
        can_follow, current, limit = await permission_service.check_follow_limit(chat_id)

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            sub = result.scalar_one_or_none()

            if not sub:
                await update.message.reply_text("❌ 请先使用 /start 激活账户")
                return

            watched = list(sub.watched_wallets or [])

            if address in watched:
                await update.message.reply_text("ℹ️ 该钱包已在关注列表中")
                return

            if not can_follow:
                await update.message.reply_text(
                    f"⚠️ 关注数量已达上限 ({current}/{limit})\n\n"
                    "升级会员获取更多关注名额！\n"
                    "使用 /upgrade 查看套餐详情",
                    parse_mode=ParseMode.HTML
                )
                return

            watched.append(address)
            sub.watched_wallets = watched
            flag_modified(sub, "watched_wallets")

            await update.message.reply_text(
                f"✅ 已关注钱包 ({current + 1}/{limit})\n<code>{address}</code>",
                parse_mode=ParseMode.HTML
            )

    async def unfollow(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """取消关注"""
        chat_id = str(update.effective_chat.id)

        if not context.args:
            await update.message.reply_text("❌ 请提供钱包地址\n用法: /unfollow [地址]")
            return

        address = context.args[0].lower()

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            sub = result.scalar_one_or_none()

            if not sub:
                await update.message.reply_text("❌ 请先使用 /start 激活账户")
                return

            if not sub.watched_wallets:
                await update.message.reply_text("📭 关注列表为空")
                return

            watched = list(sub.watched_wallets)

            # 尝试精确匹配或不区分大小写匹配
            matched = None
            for w in watched:
                if w == address or w.lower() == address.lower():
                    matched = w
                    break

            if matched:
                watched.remove(matched)
                sub.watched_wallets = watched
                flag_modified(sub, "watched_wallets")
                await session.commit()
                await update.message.reply_text(
                    f"✅ 已取消关注\n<code>{matched}</code>",
                    parse_mode=ParseMode.HTML
                )
            else:
                await update.message.reply_text(
                    f"ℹ️ 该钱包不在关注列表中\n\n当前关注: {len(watched)} 个钱包"
                )

    async def following(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看关注列表"""
        chat_id = str(update.effective_chat.id)
        _, current, limit = await permission_service.check_follow_limit(chat_id)

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            sub = result.scalar_one_or_none()

            if sub and sub.watched_wallets:
                message = f"⭐ <b>关注的钱包</b> ({current}/{limit})\n\n"
                for addr in sub.watched_wallets:
                    message += f"• <code>{addr}</code>\n"
            else:
                message = f"📭 关注列表为空 (0/{limit})\n使用 /follow [地址] 添加关注"

            await update.message.reply_text(message, parse_mode=ParseMode.HTML)

    # ==================== 设置命令 ====================

    async def settings_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """预警设置 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_settings"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("预警设置"),
                parse_mode=ParseMode.HTML
            )
            return

        allowed_levels = await permission_service.get_alert_levels(chat_id)

        # 获取当前设置
        user = await permission_service.get_user(chat_id)
        current_level = user.alert_level_min if user else 3
        current_min_amount = user.follow_min_amount if user else 0

        keyboard = []
        row = []
        # 只显示用户有权限的选项
        if 1 in allowed_levels:
            label = "🚨 仅一级" + (" ✓" if current_level == 1 else "")
            row.append(InlineKeyboardButton(label, callback_data="set_level_1"))
        if 2 in allowed_levels:
            label = "⚠️ 一二级" + (" ✓" if current_level == 2 else "")
            row.append(InlineKeyboardButton(label, callback_data="set_level_2"))
        if 3 in allowed_levels:
            label = "📢 全部" + (" ✓" if current_level == 3 else "")
            row.append(InlineKeyboardButton(label, callback_data="set_level_3"))
        if row:
            keyboard.append(row)

        keyboard.append([
            InlineKeyboardButton("🔕 关闭预警", callback_data="set_level_0"),
        ])

        # 关注钱包交易阈值设置
        keyboard.append([
            InlineKeyboardButton("💰 设置交易阈值", callback_data="set_threshold_menu"),
        ])

        reply_markup = InlineKeyboardMarkup(keyboard)

        current_text = {0: "已关闭", 1: "仅一级", 2: "一二级", 3: "全部"}.get(current_level, "未知")
        threshold_text = f"${current_min_amount:,.0f}" if current_min_amount > 0 else "无限制"

        await update.message.reply_text(
            f"⚙️ <b>预警设置</b>\n\n"
            f"<b>预警级别:</b> {current_text}\n"
            f"<b>关注钱包交易阈值:</b> {threshold_text}\n\n"
            f"<b>预警级别说明:</b>\n"
            f"• 仅一级: 只收🚨高度可疑预警\n"
            f"• 一二级: 收🚨一级 + ⚠️二级预警\n"
            f"• 全部: 收所有级别预警\n\n"
            f"<b>交易阈值说明:</b>\n"
            f"关注的钱包交易金额≥阈值时才推送",
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )

    # ==================== 管理员命令 ====================

    async def admin(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """管理员面板"""
        chat_id = str(update.effective_chat.id)

        if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
            return  # 静默忽略

        # 统计信息
        async with get_session() as session:
            result = await session.execute(select(UserSubscription))
            users = list(result.scalars().all())

        total = len(users)
        free_count = len([u for u in users if u.member_level == 0])
        vip_count = len([u for u in users if u.member_level == 1])
        pro_count = len([u for u in users if u.member_level == 2])

        message = f"""
👑 <b>管理员面板</b>

<b>用户统计:</b>
• 总用户: {total}
• 免费用户: {free_count}
• VIP会员: {vip_count}
• Pro会员: {pro_count}

<b>管理命令:</b>
/setlevel [用户ID] [等级] [天数]
  等级: 0=免费, 1=VIP, 2=Pro
  示例: /setlevel 123456 1 30

/getuser [用户ID]
  查看用户详情

/config
  查看/修改系统配置
"""
        await update.message.reply_text(message, parse_mode=ParseMode.HTML)

    async def config_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """系统配置管理 - 交互式面板"""
        from src.services.config_service import config_service

        chat_id = str(update.effective_chat.id)

        if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
            return

        # 如果有参数，设置配置
        if len(context.args) >= 2:
            key = context.args[0]
            value = context.args[1]

            await config_service.set(key, value)
            await update.message.reply_text(
                f"✅ 配置已更新\n\n<code>{key}</code> = <b>{value}</b>",
                parse_mode=ParseMode.HTML
            )
            return

        # 显示交互式配置面板
        await self._send_config_panel(update.message, config_service)

    async def _send_config_panel(self, message, config_service, page: int = 0, edit: bool = False):
        """发送配置面板"""
        configs = await config_service.get_all()

        # 配置分组
        groups = {
            "🎁 特惠活动": ["promo_enabled", "promo_title", "promo_vip_original", "promo_vip_price",
                          "promo_pro_original", "promo_pro_price", "promo_end_date"],
            "🧠 聪明钱包": ["smart_min_score", "smart_min_amount"],
            "🚨 预警推送": ["alert_min_amount"],
            "📢 频道推送": ["channel_min_score", "channel_min_amount"],
        }

        group_names = list(groups.keys())
        current_group = group_names[page] if page < len(group_names) else group_names[0]
        current_keys = groups[current_group]

        # 构建消息
        msg = f"⚙️ <b>系统配置</b>\n\n"
        msg += f"<b>{current_group}</b>\n"
        msg += "┌─────────────────────────\n"

        for key in current_keys:
            if key in configs:
                info = configs[key]
                value = info.get("value", "")
                desc = info.get("description", "")

                # 特殊处理布尔值显示
                if value == "true":
                    display_value = "✅ 开启"
                elif value == "false":
                    display_value = "❌ 关闭"
                else:
                    display_value = f"<b>{value}</b>"

                msg += f"│ <code>{key}</code>\n"
                msg += f"│ 　➜ {display_value}\n"
                if desc:
                    msg += f"│ 　<i>{desc}</i>\n"
                msg += "│\n"

        msg += "└─────────────────────────\n\n"
        msg += "💡 点击下方按钮修改配置"

        # 构建按钮 - 每个配置一个编辑按钮
        keyboard = []

        for key in current_keys:
            if key in configs:
                info = configs[key]
                value = info.get("value", "")

                # 简短显示
                if len(str(value)) > 10:
                    short_value = str(value)[:8] + ".."
                else:
                    short_value = value

                if value == "true":
                    short_value = "✅"
                elif value == "false":
                    short_value = "❌"

                # 简化 key 显示
                display_key = key.replace("promo_", "").replace("smart_", "").replace("alert_", "").replace("channel_", "")

                keyboard.append([
                    InlineKeyboardButton(f"📝 {display_key}: {short_value}", callback_data=f"cfg_edit_{key}")
                ])

        # 分组导航
        nav_row = []
        if page > 0:
            nav_row.append(InlineKeyboardButton("◀️", callback_data=f"cfg_page_{page-1}"))
        nav_row.append(InlineKeyboardButton(f"{page+1}/{len(group_names)}", callback_data="cfg_noop"))
        if page < len(group_names) - 1:
            nav_row.append(InlineKeyboardButton("▶️", callback_data=f"cfg_page_{page+1}"))
        keyboard.append(nav_row)

        # 关闭按钮
        keyboard.append([InlineKeyboardButton("❌ 关闭", callback_data="cfg_close")])

        reply_markup = InlineKeyboardMarkup(keyboard)

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def _send_config_edit_panel(self, message, config_service, key: str):
        """发送单个配置编辑面板"""
        configs = await config_service.get_all()

        if key not in configs:
            await message.edit_text("❌ 配置项不存在")
            return

        info = configs[key]
        value = info.get("value", "")
        desc = info.get("description", "")

        msg = f"✏️ <b>编辑配置</b>\n\n"
        msg += "┌─────────────────────────\n"
        msg += f"│ <b>配置项</b>\n"
        msg += f"│ <code>{key}</code>\n"
        msg += "│\n"
        msg += f"│ <b>当前值</b>\n"
        msg += f"│ <code>{value}</code>\n"
        msg += "│\n"
        if desc:
            msg += f"│ <b>说明</b>\n"
            msg += f"│ <i>{desc}</i>\n"
        msg += "└─────────────────────────\n\n"

        keyboard = []

        # 根据配置类型提供快捷选项
        if value in ["true", "false"]:
            # 布尔值切换
            new_value = "false" if value == "true" else "true"
            keyboard.append([
                InlineKeyboardButton(
                    f"{'🔴 关闭' if value == 'true' else '🟢 开启'}",
                    callback_data=f"cfg_set_{key}_{new_value}"
                )
            ])
        elif key in ["smart_min_score", "channel_min_score"]:
            # 评分预设
            keyboard.append([
                InlineKeyboardButton("40", callback_data=f"cfg_set_{key}_40"),
                InlineKeyboardButton("50", callback_data=f"cfg_set_{key}_50"),
                InlineKeyboardButton("60", callback_data=f"cfg_set_{key}_60"),
                InlineKeyboardButton("70", callback_data=f"cfg_set_{key}_70"),
            ])
        elif key in ["smart_min_amount", "alert_min_amount"]:
            # 金额预设
            keyboard.append([
                InlineKeyboardButton("$50", callback_data=f"cfg_set_{key}_50"),
                InlineKeyboardButton("$100", callback_data=f"cfg_set_{key}_100"),
                InlineKeyboardButton("$500", callback_data=f"cfg_set_{key}_500"),
                InlineKeyboardButton("$1000", callback_data=f"cfg_set_{key}_1000"),
            ])
        elif key == "channel_min_amount":
            # 频道金额预设（更大）
            keyboard.append([
                InlineKeyboardButton("$10K", callback_data=f"cfg_set_{key}_10000"),
                InlineKeyboardButton("$50K", callback_data=f"cfg_set_{key}_50000"),
                InlineKeyboardButton("$100K", callback_data=f"cfg_set_{key}_100000"),
                InlineKeyboardButton("$1M", callback_data=f"cfg_set_{key}_1000000"),
            ])
        elif key in ["promo_vip_price", "promo_vip_original"]:
            # VIP价格预设
            keyboard.append([
                InlineKeyboardButton("$6.9", callback_data=f"cfg_set_{key}_6.9"),
                InlineKeyboardButton("$7.9", callback_data=f"cfg_set_{key}_7.9"),
                InlineKeyboardButton("$8.9", callback_data=f"cfg_set_{key}_8.9"),
                InlineKeyboardButton("$9.9", callback_data=f"cfg_set_{key}_9.9"),
            ])
        elif key in ["promo_pro_price", "promo_pro_original"]:
            # Pro价格预设
            keyboard.append([
                InlineKeyboardButton("$12.9", callback_data=f"cfg_set_{key}_12.9"),
                InlineKeyboardButton("$14.9", callback_data=f"cfg_set_{key}_14.9"),
                InlineKeyboardButton("$16.9", callback_data=f"cfg_set_{key}_16.9"),
                InlineKeyboardButton("$19.9", callback_data=f"cfg_set_{key}_19.9"),
            ])

        msg += "💡 点击快捷选项或发送命令修改:\n"
        msg += f"<code>/config {key} [新值]</code>"

        # 返回和关闭按钮
        keyboard.append([
            InlineKeyboardButton("◀️ 返回", callback_data="cfg_back"),
            InlineKeyboardButton("❌ 关闭", callback_data="cfg_close"),
        ])

        reply_markup = InlineKeyboardMarkup(keyboard)
        await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def promo(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """特惠活动管理 - 管理员专用"""
        from src.services.config_service import config_service

        chat_id = str(update.effective_chat.id)

        if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
            return

        # 获取当前特惠状态
        promo_enabled = await config_service.get_bool("promo_enabled", False)
        promo_title = await config_service.get("promo_title", "限时特惠")
        vip_price = await config_service.get_float("promo_vip_price", 9.9)
        pro_price = await config_service.get_float("promo_pro_price", 19.9)
        vip_original = await config_service.get_float("promo_vip_original", 9.9)
        pro_original = await config_service.get_float("promo_pro_original", 19.9)
        end_date = await config_service.get("promo_end_date", "")

        status_emoji = "🟢 开启中" if promo_enabled else "🔴 已关闭"

        # 构建按钮
        keyboard = []

        if promo_enabled:
            keyboard.append([
                InlineKeyboardButton("🔴 关闭特惠", callback_data="promo_disable")
            ])
        else:
            keyboard.append([
                InlineKeyboardButton("🟢 开启特惠", callback_data="promo_enable")
            ])

        keyboard.append([
            InlineKeyboardButton("💰 设置VIP价格", callback_data="promo_set_vip"),
            InlineKeyboardButton("💎 设置Pro价格", callback_data="promo_set_pro"),
        ])
        keyboard.append([
            InlineKeyboardButton("📝 设置活动标题", callback_data="promo_set_title"),
            InlineKeyboardButton("📅 设置截止日期", callback_data="promo_set_date"),
        ])
        keyboard.append([
            InlineKeyboardButton("👁️ 预览效果", callback_data="promo_preview"),
        ])

        reply_markup = InlineKeyboardMarkup(keyboard)

        message = f"""
🎁 <b>特惠活动管理</b>

<b>当前状态:</b> {status_emoji}
<b>活动标题:</b> {promo_title}
<b>截止日期:</b> {end_date or "未设置"}

<b>VIP价格:</b>
• 原价: ${vip_original}
• 特惠: ${vip_price}

<b>Pro价格:</b>
• 原价: ${pro_original}
• 特惠: ${pro_price}

━━━━━━━━━━━━━━━━
<b>快捷命令:</b>
/promo on - 开启特惠
/promo off - 关闭特惠
/promo vip [原价] [特惠价]
/promo pro [原价] [特惠价]
/promo title [标题]
/promo date [YYYY-MM-DD]
"""

        # 处理命令参数
        if context.args:
            action = context.args[0].lower()

            if action == "on":
                await config_service.set("promo_enabled", "true")
                await update.message.reply_text("✅ 特惠活动已开启")
                return

            elif action == "off":
                await config_service.set("promo_enabled", "false")
                await update.message.reply_text("✅ 特惠活动已关闭")
                return

            elif action == "vip" and len(context.args) >= 3:
                try:
                    original = float(context.args[1])
                    promo = float(context.args[2])
                    await config_service.set("promo_vip_original", str(original))
                    await config_service.set("promo_vip_price", str(promo))
                    discount = int((1 - promo / original) * 100) if original > 0 else 0
                    await update.message.reply_text(
                        f"✅ VIP价格已更新\n\n"
                        f"原价: ${original}\n"
                        f"特惠: ${promo}\n"
                        f"折扣: {discount}%"
                    )
                    return
                except ValueError:
                    await update.message.reply_text("❌ 价格格式错误，请输入数字")
                    return

            elif action == "pro" and len(context.args) >= 3:
                try:
                    original = float(context.args[1])
                    promo = float(context.args[2])
                    await config_service.set("promo_pro_original", str(original))
                    await config_service.set("promo_pro_price", str(promo))
                    discount = int((1 - promo / original) * 100) if original > 0 else 0
                    await update.message.reply_text(
                        f"✅ Pro价格已更新\n\n"
                        f"原价: ${original}\n"
                        f"特惠: ${promo}\n"
                        f"折扣: {discount}%"
                    )
                    return
                except ValueError:
                    await update.message.reply_text("❌ 价格格式错误，请输入数字")
                    return

            elif action == "title" and len(context.args) >= 2:
                title = " ".join(context.args[1:])
                await config_service.set("promo_title", title)
                await update.message.reply_text(f"✅ 活动标题已更新: {title}")
                return

            elif action == "date" and len(context.args) >= 2:
                date_str = context.args[1]
                await config_service.set("promo_end_date", date_str)
                await update.message.reply_text(f"✅ 截止日期已更新: {date_str}")
                return

        await update.message.reply_text(message, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def setlevel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """设置用户等级"""
        chat_id = str(update.effective_chat.id)

        if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
            return

        if len(context.args) < 2:
            await update.message.reply_text(
                "用法: /setlevel [用户ID] [等级] [天数]\n"
                "等级: 0=免费, 1=VIP, 2=Pro\n"
                "天数: 可选，默认30天，0=永久\n\n"
                "示例: /setlevel 123456789 1 30"
            )
            return

        target_id = context.args[0]

        try:
            level = int(context.args[1])
        except ValueError:
            await update.message.reply_text("❌ 等级必须是数字 (0/1/2)")
            return

        # 校验等级范围
        if level not in [0, 1, 2]:
            await update.message.reply_text("❌ 等级无效，必须是 0=免费, 1=VIP, 2=Pro")
            return

        days = 30
        if len(context.args) > 2:
            try:
                days = int(context.args[2])
            except ValueError:
                await update.message.reply_text("❌ 天数必须是数字")
                return

        success = await permission_service.set_user_level(target_id, level, days)

        if success:
            level_name = permission_service.get_level_name(level)
            days_text = "永久" if days == 0 else f"{days}天"
            await update.message.reply_text(
                f"✅ 已设置用户 {target_id}\n"
                f"等级: {level_name}\n"
                f"有效期: {days_text}"
            )
        else:
            await update.message.reply_text("❌ 设置失败")

    async def getuser(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """查看用户信息"""
        chat_id = str(update.effective_chat.id)

        if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
            return

        if not context.args:
            await update.message.reply_text("用法: /getuser [用户ID]")
            return

        target_id = context.args[0]
        user = await permission_service.get_user(target_id)

        if not user:
            await update.message.reply_text(f"❌ 未找到用户 {target_id}")
            return

        level_name = permission_service.get_level_name(user.member_level)
        level_emoji = permission_service.get_level_emoji(user.member_level)

        expires = user.member_expires.strftime('%Y-%m-%d %H:%M') if user.member_expires else "永久"
        watched = len(user.watched_wallets or [])

        message = f"""
👤 <b>用户信息</b>

<b>ID:</b> <code>{user.chat_id}</code>
<b>用户名:</b> @{user.username or 'N/A'}
<b>等级:</b> {level_emoji} {level_name}
<b>到期:</b> {expires}
<b>关注钱包:</b> {watched} 个
<b>今日查询:</b> {user.daily_wallet_queries or 0} 次
<b>今日扫描:</b> {user.daily_scan_count or 0} 次
<b>注册时间:</b> {user.created_at.strftime('%Y-%m-%d') if user.created_at else 'N/A'}
"""
        await update.message.reply_text(message, parse_mode=ParseMode.HTML)

    # ==================== 回调处理 ====================

    async def callback_handler(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """处理按钮回调"""
        query = update.callback_query
        await query.answer()

        data = query.data
        chat_id = str(update.effective_chat.id)

        if data.startswith("refresh_"):
            address = data.replace("refresh_", "")
            await self._refresh_wallet(query, address)

        elif data.startswith("follow_"):
            address = data.replace("follow_", "")
            await self._follow_wallet(query, chat_id, address)

        elif data.startswith("set_level_"):
            level = int(data.replace("set_level_", ""))
            async with get_session() as session:
                # 使用 update 语句直接更新，确保生效
                await session.execute(
                    sql_update(UserSubscription)
                    .where(UserSubscription.chat_id == chat_id)
                    .values(
                        alert_level_min=level,
                        is_active=(level > 0)
                    )
                )
                await session.commit()  # 显式提交确保生效

            level_text = {0: "已关闭", 1: "仅一级预警", 2: "一级+二级预警", 3: "全部预警"}
            await query.edit_message_text(
                f"✅ 预警设置已更新\n\n接收范围: <b>{level_text.get(level, str(level))}</b>",
                parse_mode=ParseMode.HTML
            )

        elif data == "set_threshold_menu":
            # 显示阈值设置菜单
            keyboard = [
                [
                    InlineKeyboardButton("$0 (无限制)", callback_data="set_threshold_0"),
                    InlineKeyboardButton("$50", callback_data="set_threshold_50"),
                ],
                [
                    InlineKeyboardButton("$100", callback_data="set_threshold_100"),
                    InlineKeyboardButton("$200", callback_data="set_threshold_200"),
                ],
                [
                    InlineKeyboardButton("$500", callback_data="set_threshold_500"),
                    InlineKeyboardButton("$1000", callback_data="set_threshold_1000"),
                ],
                [
                    InlineKeyboardButton("« 返回", callback_data="back_to_settings"),
                ]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            await query.edit_message_text(
                "💰 <b>设置关注钱包交易阈值</b>\n\n"
                "当关注的钱包交易金额 ≥ 阈值时才推送通知\n\n"
                "选择阈值:",
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup
            )

        elif data.startswith("set_threshold_"):
            threshold = int(data.replace("set_threshold_", ""))
            async with get_session() as session:
                await session.execute(
                    sql_update(UserSubscription)
                    .where(UserSubscription.chat_id == chat_id)
                    .values(follow_min_amount=float(threshold))
                )
                await session.commit()  # 显式提交确保生效

            threshold_text = f"${threshold:,}" if threshold > 0 else "无限制"
            await query.edit_message_text(
                f"✅ 交易阈值已更新\n\n"
                f"当前设置: <b>{threshold_text}</b>\n\n"
                f"关注的钱包交易金额 ≥ {threshold_text} 时才会推送通知",
                parse_mode=ParseMode.HTML
            )

        elif data == "back_to_settings":
            # 返回设置主菜单
            allowed_levels = await permission_service.get_alert_levels(chat_id)
            user = await permission_service.get_user(chat_id)
            current_level = user.alert_level_min if user else 3
            current_min_amount = user.follow_min_amount if user else 0

            keyboard = []
            row = []
            if 1 in allowed_levels:
                label = "🚨 仅一级" + (" ✓" if current_level == 1 else "")
                row.append(InlineKeyboardButton(label, callback_data="set_level_1"))
            if 2 in allowed_levels:
                label = "⚠️ 一二级" + (" ✓" if current_level == 2 else "")
                row.append(InlineKeyboardButton(label, callback_data="set_level_2"))
            if 3 in allowed_levels:
                label = "📢 全部" + (" ✓" if current_level == 3 else "")
                row.append(InlineKeyboardButton(label, callback_data="set_level_3"))
            if row:
                keyboard.append(row)

            keyboard.append([
                InlineKeyboardButton("🔕 关闭预警", callback_data="set_level_0"),
            ])
            keyboard.append([
                InlineKeyboardButton("💰 设置交易阈值", callback_data="set_threshold_menu"),
            ])

            reply_markup = InlineKeyboardMarkup(keyboard)

            current_text = {0: "已关闭", 1: "仅一级", 2: "一二级", 3: "全部"}.get(current_level, "未知")
            threshold_text = f"${current_min_amount:,.0f}" if current_min_amount > 0 else "无限制"

            await query.edit_message_text(
                f"⚙️ <b>预警设置</b>\n\n"
                f"<b>预警级别:</b> {current_text}\n"
                f"<b>关注钱包交易阈值:</b> {threshold_text}\n\n"
                f"<b>预警级别说明:</b>\n"
                f"• 仅一级: 只收🚨高度可疑预警\n"
                f"• 一二级: 收🚨一级 + ⚠️二级预警\n"
                f"• 全部: 收所有级别预警\n\n"
                f"<b>交易阈值说明:</b>\n"
                f"关注的钱包交易金额≥阈值时才推送",
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup
            )

        elif data.startswith("top_page_") or data.startswith("top_tag_"):
            # TOP 钱包分页和标签筛选
            await self._handle_top_callback(query, chat_id, data)

        elif data.startswith("trades_"):
            # 钱包交易记录分页: trades_0xaddress_page
            parts = data.split("_")
            if len(parts) >= 3:
                address = parts[1]
                page = int(parts[2])

                from src.api.polymarket_client import polymarket_client
                activities = await polymarket_client.get_activity(
                    user=address,
                    limit=50,
                    sort_by="TIMESTAMP",
                    sort_direction="DESC"
                )
                trades = [a for a in activities if a.type.value == "TRADE"]

                if trades:
                    await self._send_wallet_trades_page(query.message, address, trades, page, edit=True)
                else:
                    await query.edit_message_text("📭 暂无交易记录")

        elif data.startswith("filter_"):
            # 筛选回调
            await self._handle_filter_callback(query, chat_id, data)

        elif data.startswith("market_"):
            # 市场搜索分页: market_keyword_page
            parts = data.split("_")
            if len(parts) >= 3:
                keyword = parts[1]
                page = int(parts[2])

                from src.api.polymarket_client import polymarket_client
                markets = await polymarket_client.get_markets(limit=200, active=True, order="-volume")
                matched = [m for m in markets if keyword in m.question.lower()]

                if matched:
                    await self._send_market_search_page(query.message, matched, keyword, page, edit=True)
                else:
                    await query.edit_message_text(f"📭 未找到包含 \"{keyword}\" 的市场")

        elif data.startswith("promo_"):
            # 特惠管理回调 - 仅管理员
            if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
                await query.answer("无权限", show_alert=True)
                return

            from src.services.config_service import config_service

            if data == "promo_enable":
                await config_service.set("promo_enabled", "true")
                await query.answer("✅ 特惠已开启")
                # 发送新消息显示更新后的状态
                await query.message.reply_text("✅ 特惠活动已开启\n\n使用 /promo 查看管理面板")

            elif data == "promo_disable":
                await config_service.set("promo_enabled", "false")
                await query.answer("✅ 特惠已关闭")
                await query.message.reply_text("✅ 特惠活动已关闭\n\n使用 /promo 查看管理面板")

            elif data == "promo_preview":
                # 预览特惠效果
                preview_text = await permission_service.get_upgrade_text_async()
                await query.message.reply_text(
                    f"👁️ <b>预览效果</b>\n\n{preview_text}",
                    parse_mode=ParseMode.HTML
                )

            elif data in ["promo_set_vip", "promo_set_pro", "promo_set_title", "promo_set_date"]:
                hints = {
                    "promo_set_vip": "请发送VIP价格设置:\n/promo vip [原价] [特惠价]\n\n示例: /promo vip 9.9 6.9",
                    "promo_set_pro": "请发送Pro价格设置:\n/promo pro [原价] [特惠价]\n\n示例: /promo pro 19.9 14.9",
                    "promo_set_title": "请发送活动标题:\n/promo title [标题]\n\n示例: /promo title 新年特惠",
                    "promo_set_date": "请发送截止日期:\n/promo date [YYYY-MM-DD]\n\n示例: /promo date 2025-02-01",
                }
                await query.message.reply_text(hints[data])

        elif data.startswith("cfg_"):
            # 配置管理回调 - 仅管理员
            if await permission_service.get_user_level(chat_id) < MemberLevel.ADMIN:
                await query.answer("无权限", show_alert=True)
                return

            from src.services.config_service import config_service

            if data == "cfg_close":
                await query.message.delete()

            elif data == "cfg_noop":
                await query.answer()

            elif data == "cfg_back":
                await self._send_config_panel(query.message, config_service, page=0, edit=True)

            elif data.startswith("cfg_page_"):
                page = int(data.replace("cfg_page_", ""))
                await self._send_config_panel(query.message, config_service, page=page, edit=True)

            elif data.startswith("cfg_edit_"):
                key = data.replace("cfg_edit_", "")
                await self._send_config_edit_panel(query.message, config_service, key)

            elif data.startswith("cfg_set_"):
                # cfg_set_key_value
                parts = data.replace("cfg_set_", "").rsplit("_", 1)
                if len(parts) == 2:
                    key, value = parts
                    await config_service.set(key, value)
                    await query.answer(f"✅ 已更新: {value}")
                    # 刷新编辑面板
                    await self._send_config_edit_panel(query.message, config_service, key)

    async def _handle_top_callback(self, query, chat_id: str, data: str):
        """处理 TOP 钱包的分页和标签筛选回调"""
        try:
            limit = await permission_service.get_limit(chat_id, "top_limit")
            wallets = await wallet_analyzer.get_high_score_wallets(min_score=50, limit=limit)

            if not wallets:
                await query.edit_message_text("📭 暂无高分钱包数据")
                return

            tag_filter = None
            page = 0

            if data.startswith("top_page_"):
                # 分页: top_page_1_sniper 或 top_page_1_
                parts = data.replace("top_page_", "").split("_", 1)
                page = int(parts[0])
                if len(parts) > 1 and parts[1]:
                    tag_filter = parts[1]

            elif data.startswith("top_tag_"):
                # 标签筛选
                tag = data.replace("top_tag_", "")
                if tag != "all":
                    tag_filter = tag
                page = 0

            # 按标签筛选
            if tag_filter:
                wallets = [w for w in wallets if tag_filter in [t.lower() for t in (w.tags or [])]]
                if not wallets:
                    await query.edit_message_text(f"📭 没有找到标签为 #{tag_filter} 的钱包")
                    return

            await self._send_top_page(query.message, wallets, page, 10, tag_filter, edit=True)

        except Exception as e:
            logger.error(f"处理 TOP 回调失败: {e}")
            await query.edit_message_text(f"❌ 操作失败: {str(e)}")

    async def _refresh_wallet(self, query, address: str):
        """刷新钱包（回调） - 不消耗次数"""
        await query.edit_message_text("🔍 正在刷新钱包数据...")

        try:
            profile = await wallet_analyzer.analyze_wallet(address, force_refresh=True)

            if not profile:
                await query.edit_message_text("❌ 未找到该钱包的交易记录")
                return

            message = self._format_wallet_profile(profile)

            keyboard = [
                [
                    InlineKeyboardButton("📊 刷新", callback_data=f"refresh_{address}"),
                    InlineKeyboardButton("⭐ 关注", callback_data=f"follow_{address}")
                ]
            ]
            reply_markup = InlineKeyboardMarkup(keyboard)

            await query.edit_message_text(
                message,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup
            )

        except Exception as e:
            logger.error(f"刷新钱包失败: {e}")
            await query.edit_message_text(f"❌ 刷新失败: {str(e)}")

    async def _follow_wallet(self, query, chat_id: str, address: str):
        """关注钱包（回调）"""
        can_follow, current, limit = await permission_service.check_follow_limit(chat_id)

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            sub = result.scalar_one_or_none()

            if not sub:
                await query.answer("❌ 请先使用 /start 激活账户", show_alert=True)
                return

            watched = list(sub.watched_wallets or [])

            if address in watched:
                await query.answer("ℹ️ 该钱包已在关注列表中", show_alert=True)
                return

            if not can_follow:
                await query.answer(
                    f"⚠️ 关注数量已达上限 ({current}/{limit})\n升级会员获取更多名额",
                    show_alert=True
                )
                return

            watched.append(address)
            sub.watched_wallets = watched
            flag_modified(sub, "watched_wallets")

            await query.answer(f"✅ 已关注 ({current + 1}/{limit})", show_alert=True)

    def _format_wallet_profile(self, profile) -> str:
        """格式化钱包档案"""
        tags_str = ""
        if profile.tags:
            tag_emojis = {
                "ultra_new": "🔥超新",
                "new": "✨新",
                "sniper": "🎯狙击手",
                "whale": "🐋大户",
                "mega_whale": "💎巨鲸",
                "high_win_rate": "🏆高胜率",
                "flash_trader": "⚡闪电",
                "prophet": "🔮先知"
            }
            tags = [tag_emojis.get(t, t) for t in profile.tags]
            tags_str = " ".join(tags)

        score = profile.radar_score
        if score >= 80:
            score_emoji = "🔴"
        elif score >= 60:
            score_emoji = "🟠"
        elif score >= 50:
            score_emoji = "🟡"
        else:
            score_emoji = "🟢"

        # 胜率格式化
        win_rate_text = f"{profile.win_rate*100:.1f}%" if profile.win_rate else "N/A"

        # 首次交易时间格式化（考虑是否为完整历史）
        if profile.first_trade:
            first_trade_str = profile.first_trade.strftime('%Y-%m-%d %H:%M')
            # 检查是否为部分历史
            is_full = getattr(profile, 'is_full_history', True)
            analyzed = getattr(profile, 'analyzed_trades', profile.total_trades)
            if not is_full:
                first_trade_str += f" (近{analyzed}笔)"
        else:
            first_trade_str = "N/A"

        # 分析范围说明
        analysis_note = ""
        is_full = getattr(profile, 'is_full_history', True)
        analyzed = getattr(profile, 'analyzed_trades', profile.total_trades)
        if not is_full:
            analysis_note = f"\n⚠️ <i>注: 该钱包交易量较大，以上为近 {analyzed} 笔交易的分析结果</i>"

        # PnL 格式化（基于持仓数据）
        pnl_text = ""
        if profile.current_positions > 0:
            pnl_emoji = "📈" if profile.total_pnl >= 0 else "📉"
            pnl_text = f"""
<b>持仓盈亏:</b>
• 总盈亏: {pnl_emoji} <b>${profile.total_pnl:,.2f}</b>
• 当前持仓: {profile.current_positions} 个
• 盈利/亏损: {profile.profitable_positions}/{profile.losing_positions}"""

        return f"""
📋 <b>钱包档案</b>

<b>地址:</b> <code>{profile.address}</code>

<b>Radar 评分:</b> {score_emoji} <b>{profile.radar_score:.1f}</b>/100
<b>标签:</b> {tags_str if tags_str else '无'}

<b>交易统计:</b>
• 首次交易: {first_trade_str}
• 参与市场: {profile.unique_markets}
• 总交易数: {profile.total_trades}
• 总交易量: ${profile.total_volume:,.2f}
• 平均单笔: ${profile.avg_trade_size:,.2f}
• 最大单笔: ${profile.max_trade_size:,.2f}
• 胜率: {win_rate_text}
{pnl_text}{analysis_note}

🕐 {datetime.now(tz=timezone.utc).strftime('%H:%M:%S')} UTC
"""

    # ==================== 关联钱包分析 ====================

    async def cluster(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """分析钱包关联关系 - 需要VIP"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("关联分析"),
                parse_mode=ParseMode.HTML
            )
            return

        if not context.args:
            await update.message.reply_text(
                "用法: /cluster [钱包地址]\n\n"
                "分析钱包的关联关系，发现：\n"
                "• 🔗 同步交易的钱包（5分钟内相同市场交易）\n"
                "• 📊 行为相似的钱包（交易规模、市场偏好等）\n"
                "• ⚠️ 可能的协同操作集群"
            )
            return

        address = context.args[0].lower()

        if not address.startswith("0x") or len(address) != 42:
            await update.message.reply_text("❌ 无效的钱包地址格式")
            return

        # ✅ 修改：在后台执行，不阻塞事件循环
        await update.message.reply_text(
            "🔍 正在后台分析钱包关联关系...\n"
            "⏳ 预计需要1-2分钟，完成后会自动通知你"
        )

        # 创建后台任务
        asyncio.create_task(
            self._analyze_cluster_background(update.effective_chat.id, context, address)
        )

    # 新增后台处理函数
    async def _analyze_cluster_background(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE, address: str):
        """后台执行关联分析"""
        try:
            from src.services.cluster_analyzer import cluster_analyzer

            result = await cluster_analyzer.analyze_wallet_relations(address)

            if not result["related_wallets"]:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"📊 <b>关联分析结果</b>\n\n"
                        f"<code>{address}</code>\n\n"
                        f"✅ {result['analysis']}\n\n"
                        f"该钱包未发现明显的关联钱包，可能是独立交易者。"
                    ),
                    parse_mode=ParseMode.HTML
                )
                return

            # 发送分析结果
            await self._send_cluster_result_to_chat(chat_id, context, result)

        except Exception as e:
            logger.error(f"关联分析失败: {e}")
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"❌ 分析失败: {str(e)}"
            )

    async def _send_cluster_result_to_chat(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE, result: dict):
        """发送关联分析结果到聊天"""
        address = result["address"]
        related = result["related_wallets"]
        score = result["correlation_score"]
        analysis = result["analysis"]

        # 关联度评级
        if score >= 0.7:
            level_emoji = "🔴"
            level_text = "高度关联"
        elif score >= 0.4:
            level_emoji = "🟠"
            level_text = "中度关联"
        else:
            level_emoji = "🟡"
            level_text = "低度关联"

        msg = f"🔗 <b>关联钱包分析</b>\n\n"
        msg += f"<b>目标钱包:</b>\n<code>{address}</code>\n\n"
        msg += f"<b>关联度:</b> {level_emoji} <b>{level_text}</b> ({score:.2f})\n"
        msg += f"<b>分析:</b> {analysis}\n\n"
        msg += f"<b>关联钱包 ({len(related)}个):</b>\n\n"

        for i, wallet in enumerate(related[:10], 1):
            w_score = wallet["correlation_score"]
            w_emoji = "🔴" if w_score >= 0.7 else "🟠" if w_score >= 0.5 else "🟡"
            reasons = ", ".join(wallet["reasons"][:2])

            msg += f"{i}. {w_emoji} <b>{w_score:.2f}</b>\n"
            msg += f"   <code>{wallet['address']}</code>\n"
            msg += f"   📝 {reasons}\n\n"

        msg += "💡 点击地址复制，使用 /wallet 查询详情"

        # 添加按钮
        keyboard = [[
            InlineKeyboardButton("📊 查看目标钱包", callback_data=f"refresh_{address}")
        ]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        await context.bot.send_message(
            chat_id=chat_id,
            text=msg,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup
        )

    async def _send_cluster_result(self, message, result: dict, edit: bool = False):
        """发送关联分析结果"""
        address = result["address"]
        related = result["related_wallets"]
        score = result["correlation_score"]
        analysis = result["analysis"]

        # 关联度评级
        if score >= 0.7:
            level_emoji = "🔴"
            level_text = "高度关联"
        elif score >= 0.4:
            level_emoji = "🟠"
            level_text = "中度关联"
        else:
            level_emoji = "🟡"
            level_text = "低度关联"

        msg = f"🔗 <b>关联钱包分析</b>\n\n"
        msg += f"<b>目标钱包:</b>\n<code>{address}</code>\n\n"
        msg += f"<b>关联度:</b> {level_emoji} <b>{level_text}</b> ({score:.2f})\n"
        msg += f"<b>分析:</b> {analysis}\n\n"
        msg += f"<b>关联钱包 ({len(related)}个):</b>\n\n"

        for i, wallet in enumerate(related[:10], 1):
            w_score = wallet["correlation_score"]
            w_emoji = "🔴" if w_score >= 0.7 else "🟠" if w_score >= 0.5 else "🟡"
            reasons = ", ".join(wallet["reasons"][:2])

            msg += f"{i}. {w_emoji} <b>{w_score:.2f}</b>\n"
            msg += f"   <code>{wallet['address']}</code>\n"
            msg += f"   📝 {reasons}\n\n"

        msg += "💡 点击地址复制，使用 /wallet 查询详情"

        # 添加按钮
        keyboard = [[
            InlineKeyboardButton("📊 查看目标钱包", callback_data=f"refresh_{address}")
        ]]
        reply_markup = InlineKeyboardMarkup(keyboard)

        if edit:
            await message.edit_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
        else:
            await message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=reply_markup)

    async def market_cluster(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """检测市场中的集群活动 - 需要Pro"""
        chat_id = str(update.effective_chat.id)

        if not await permission_service.check_permission(chat_id, "can_use_alerts1"):
            await update.message.reply_text(
                permission_service.get_no_permission_text("市场集群检测"),
                parse_mode=ParseMode.HTML
            )
            return

        if not context.args:
            await update.message.reply_text(
                "用法: /mcluster [condition_id]\n\n"
                "检测特定市场中的协同交易行为：\n"
                "• 🕐 时间窗口内的集中交易\n"
                "• 👥 多钱包同向操作\n"
                "• ⚠️ 风险评级（LOW/MEDIUM/HIGH）\n\n"
                "先使用 /market 搜索获取 condition_id"
            )
            return

        condition_id = context.args[0]

        await update.message.reply_text(
            "🔍 正在后台检测市场集群活动...\n"
            "⏳ 预计需要1-2分钟，完成后会自动通知你"
        )

        asyncio.create_task(
            self._detect_market_cluster_background(update.effective_chat.id, context, condition_id)
        )

    async def _detect_market_cluster_background(self, chat_id: int, context: ContextTypes.DEFAULT_TYPE,
                                                condition_id: str):
        """后台执行市场集群检测"""
        try:
            from src.services.cluster_analyzer import cluster_analyzer

            result = await cluster_analyzer.detect_cluster_activity(condition_id)

            if not result["clusters"]:
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=(
                        f"📊 <b>市场集群检测</b>\n\n"
                        f"市场: <code>{condition_id}</code>\n\n"
                        f"✅ {result['analysis']}\n\n"
                        f"未检测到明显的协同交易行为。"
                    ),
                    parse_mode=ParseMode.HTML
                )
                return

            # 发送检测结果
            await self._send_market_cluster_result_to_chat(chat_id, context, result)

        except Exception as e:
            logger.error(f"市场集群检测失败: {e}")
            await context.bot.send_message(
                chat_id=chat_id,
                text=f"❌ 检测失败: {str(e)}"
            )

    async def _send_market_cluster_result(self, message, result: dict):
        """发送市场集群检测结果"""
        market = result["market"]
        clusters = result["clusters"]
        analysis = result["analysis"]

        msg = f"👥 <b>市场集群检测</b>\n\n"
        msg += f"<b>市场:</b> <code>{market}</code>\n"
        msg += f"<b>分析:</b> {analysis}\n\n"
        msg += f"<b>检测到 {len(clusters)} 个交易集群:</b>\n\n"

        for i, cluster in enumerate(clusters[:5], 1):
            risk_emoji = "🔴" if cluster["risk_level"] == "HIGH" else "🟠" if cluster["risk_level"] == "MEDIUM" else "🟢"
            direction_emoji = "📈" if cluster["direction"] == "BUY" else "📉" if cluster["direction"] == "SELL" else "↔️"

            msg += f"<b>集群 #{i}</b> {risk_emoji} {cluster['risk_level']}\n"
            msg += f"• 钱包数: {cluster['wallet_count']} 个\n"
            msg += f"• 方向: {direction_emoji} {cluster['direction']}\n"
            msg += f"• 总交易量: ${cluster['total_volume']:,.0f}\n"
            msg += f"• 交易笔数: {cluster['trade_count']}\n"
            msg += f"• 时间窗口: {cluster['time_window_seconds']}秒\n\n"

            # 显示部分钱包地址
            if cluster["wallets"][:3]:
                msg += f"  参与钱包:\n"
                for addr in cluster["wallets"][:3]:
                    msg += f"  • <code>{addr}</code>\n"
                if len(cluster["wallets"]) > 3:
                    msg += f"  • 还有 {len(cluster['wallets']) - 3} 个钱包\n"
                msg += "\n"

        msg += "⚠️ <b>风险说明:</b>\n"
        msg += "• HIGH: ≥5个钱包同向操作\n"
        msg += "• MEDIUM: ≥3个钱包协同\n"
        msg += "• LOW: 2个钱包关联"

        await message.reply_text(msg, parse_mode=ParseMode.HTML)


# 创建全局处理器实例
bot_handlers = BotHandlers()
