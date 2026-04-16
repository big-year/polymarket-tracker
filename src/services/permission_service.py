"""
权限服务
处理会员等级、权限检查、使用次数限制

权限体系说明：
- FREE: 免费用户，基础功能 + 每日3次钱包查询
- VIP: VIP会员 $9.9/月，大部分功能，二三级预警
- PRO: Pro会员 $19.9/月，全部功能，一二三级预警
- ADMIN: 管理员，无限制
"""
from datetime import datetime, date, timedelta, timezone
from typing import Optional, Tuple, List, Dict, Any
from enum import IntEnum
from sqlalchemy import select, update as sql_update
from sqlalchemy.orm.attributes import flag_modified

from src.db.database import get_session
from src.db.models import UserSubscription
from config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)
settings = get_settings()


class MemberLevel(IntEnum):
    """会员等级"""
    FREE = 0      # 免费用户
    VIP = 1       # VIP会员 $9.9/月
    PRO = 2       # Pro会员 $19.9/月
    ADMIN = 99    # 管理员


# ============== 完整权限配置 ==============
# 每个权限都按会员等级配置，便于维护和扩展

PERMISSIONS = {
    # ==================== 数量限制 ====================

    # 关注钱包数量上限
    "follow_limit": {
        MemberLevel.FREE: 1,
        MemberLevel.VIP: 5,
        MemberLevel.PRO: 30,
        MemberLevel.ADMIN: 9999,
    },
    # 每日 /wallet 查询次数
    "wallet_daily_limit": {
        MemberLevel.FREE: 3,
        MemberLevel.VIP: 20,
        MemberLevel.PRO: 9999,
        MemberLevel.ADMIN: 9999,
    },
    # 每日 /scan 次数
    "scan_daily_limit": {
        MemberLevel.FREE: 0,
        MemberLevel.VIP: 1,
        MemberLevel.PRO: 5,
        MemberLevel.ADMIN: 9999,
    },
    # /top 显示数量
    "top_limit": {
        MemberLevel.FREE: 0,
        MemberLevel.VIP: 10,
        MemberLevel.PRO: 30,
        MemberLevel.ADMIN: 100,
    },
    # /smart 显示数量
    "smart_limit": {
        MemberLevel.FREE: 5,
        MemberLevel.VIP: 10,
        MemberLevel.PRO: 50,
        MemberLevel.ADMIN: 100,
    },
    # /alerts 显示数量
    "alerts_limit": {
        MemberLevel.FREE: 0,
        MemberLevel.VIP: 20,
        MemberLevel.PRO: 100,
        MemberLevel.ADMIN: 100,
    },
    # 可接收的预警级别 (列表)
    "alert_levels": {
        MemberLevel.FREE: [],           # 无预警推送
        MemberLevel.VIP: [2, 3],        # 2级、3级预警
        MemberLevel.PRO: [1, 2, 3],     # 全部预警
        MemberLevel.ADMIN: [1, 2, 3],
    },

    # ==================== 基础功能开关 ====================

    # /start, /help, /upgrade - 所有人可用，无需配置

    # ==================== 查询功能开关 ====================

    # /wallet - 钱包查询（有次数限制，见 wallet_daily_limit）
    "can_use_wallet": {
        MemberLevel.FREE: True,   # 免费用户可用，但有次数限制
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /smart - 钱包交易记录查询
    "can_use_smart": {
        MemberLevel.FREE: False,  # 免费用户不能用
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /market - 市场搜索
    "can_use_market": {
        MemberLevel.FREE: False,  # 免费用户不能用
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /holders - 市场持仓者查询
    "can_use_holders": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },

    # ==================== 预警功能开关 ====================

    # /status - 系统状态
    "can_use_status": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /settings - 预警设置
    "can_use_settings": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /alerts - 预警列表（二三级）
    "can_use_alerts": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /alerts1 - 一级预警（仅Pro+）
    "can_use_alerts1": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,  # VIP 不能看1级预警
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /alerts2 - 二级预警
    "can_use_alerts2": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },

    # ==================== 高级功能开关 ====================

    # /top - 高分钱包排行
    "can_use_top": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /new - 新钱包大额交易
    "can_use_new": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /filter - 高级筛选
    "can_use_filter": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /cluster - 关联钱包分析
    "can_use_cluster": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /mcluster - 市场集群检测（仅Pro+）
    "can_use_mcluster": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,  # VIP 不能用，Pro独家
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },
    # /scan - 手动扫描
    "can_use_scan": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },

    # ==================== 关注功能开关 ====================

    # /follow - 关注钱包（有数量限制，见 follow_limit）
    "can_use_follow": {
        MemberLevel.FREE: True,   # 免费用户可关注1个
        MemberLevel.VIP: True,
        MemberLevel.PRO: True,
        MemberLevel.ADMIN: True,
    },

    # ==================== 管理员功能开关 ====================

    # /admin - 管理员面板
    "can_use_admin": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,
        MemberLevel.PRO: False,
        MemberLevel.ADMIN: True,
    },
    # /setlevel - 设置用户等级
    "can_use_setlevel": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,
        MemberLevel.PRO: False,
        MemberLevel.ADMIN: True,
    },
    # /getuser - 查看用户信息
    "can_use_getuser": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,
        MemberLevel.PRO: False,
        MemberLevel.ADMIN: True,
    },
    # /config - 系统配置
    "can_use_config": {
        MemberLevel.FREE: False,
        MemberLevel.VIP: False,
        MemberLevel.PRO: False,
        MemberLevel.ADMIN: True,
    },
}

# 功能名称映射（用于权限不足提示）
FEATURE_NAMES = {
    "can_use_wallet": "钱包查询",
    "can_use_smart": "交易记录查询",
    "can_use_market": "市场搜索",
    "can_use_holders": "持仓者查询",
    "can_use_status": "系统状态",
    "can_use_settings": "预警设置",
    "can_use_alerts": "预警查看",
    "can_use_alerts1": "一级预警",
    "can_use_alerts2": "二级预警",
    "can_use_top": "高分钱包",
    "can_use_new": "新钱包扫描",
    "can_use_filter": "高级筛选",
    "can_use_cluster": "关联分析",
    "can_use_mcluster": "市场集群检测",
    "can_use_scan": "手动扫描",
    "can_use_follow": "钱包关注",
}


class PermissionService:
    """权限服务"""

    def get_level_name(self, level: int) -> str:
        """获取等级名称"""
        names = {
            MemberLevel.FREE: "免费用户",
            MemberLevel.VIP: "VIP会员",
            MemberLevel.PRO: "Pro会员",
            MemberLevel.ADMIN: "管理员",
        }
        return names.get(level, "未知")

    def get_level_emoji(self, level: int) -> str:
        """获取等级emoji"""
        emojis = {
            MemberLevel.FREE: "👤",
            MemberLevel.VIP: "⭐",
            MemberLevel.PRO: "💎",
            MemberLevel.ADMIN: "👑",
        }
        return emojis.get(level, "👤")

    async def get_user(self, chat_id: str) -> Optional[UserSubscription]:
        """获取用户信息"""
        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            return result.scalar_one_or_none()

    async def get_user_level(self, chat_id: str) -> int:
        """获取用户会员等级（考虑过期）"""
        # Admin 用户特殊处理
        if chat_id == settings.telegram_admin_chat_id:
            return MemberLevel.ADMIN

        user = await self.get_user(chat_id)
        if not user:
            return MemberLevel.FREE

        # 检查会员是否过期
        if user.member_level > 0 and user.member_expires:
            if datetime.utcnow() > user.member_expires:
                # 会员已过期，降级为免费用户
                await self._downgrade_user(chat_id)
                return MemberLevel.FREE

        return user.member_level

    async def _downgrade_user(self, chat_id: str):
        """将过期用户降级为免费"""
        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            user = result.scalar_one_or_none()
            if user:
                user.member_level = MemberLevel.FREE
                logger.info(f"用户 {chat_id} 会员已过期，降级为免费用户")

    async def check_permission(self, chat_id: str, permission: str) -> bool:
        """检查用户是否有某项权限"""
        level = await self.get_user_level(chat_id)
        perm_config = PERMISSIONS.get(permission, {})
        return perm_config.get(level, False)

    async def get_limit(self, chat_id: str, limit_type: str) -> int:
        """获取用户某项限制的数值"""
        level = await self.get_user_level(chat_id)
        limit_config = PERMISSIONS.get(limit_type, {})
        return limit_config.get(level, 0)

    async def get_alert_levels(self, chat_id: str) -> list:
        """获取用户可接收的预警级别"""
        level = await self.get_user_level(chat_id)
        return PERMISSIONS["alert_levels"].get(level, [])

    async def check_and_increment_usage(
        self,
        chat_id: str,
        usage_type: str
    ) -> Tuple[bool, int, int]:
        """
        检查并增加使用次数
        返回: (是否允许, 已使用次数, 每日上限)
        """
        level = await self.get_user_level(chat_id)

        # 获取限制配置
        limit_key = f"{usage_type}_daily_limit"
        daily_limit = PERMISSIONS.get(limit_key, {}).get(level, 0)

        # 无限制
        if daily_limit >= 9999:
            return True, 0, daily_limit

        # 不允许使用
        if daily_limit == 0:
            return False, 0, 0

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            user = result.scalar_one_or_none()

            if not user:
                return False, 0, 0

            today = date.today().isoformat()

            # 如果是新的一天，重置计数
            if user.last_usage_date != today:
                user.daily_wallet_queries = 0
                user.daily_scan_count = 0
                user.last_usage_date = today

            # 获取当前使用次数
            if usage_type == "wallet":
                current_count = user.daily_wallet_queries or 0
                if current_count >= daily_limit:
                    return False, current_count, daily_limit
                user.daily_wallet_queries = current_count + 1
            elif usage_type == "scan":
                current_count = user.daily_scan_count or 0
                if current_count >= daily_limit:
                    return False, current_count, daily_limit
                user.daily_scan_count = current_count + 1
            else:
                return True, 0, daily_limit

            return True, current_count + 1, daily_limit

    async def check_follow_limit(self, chat_id: str) -> Tuple[bool, int, int]:
        """
        检查关注数量限制
        返回: (是否可以继续关注, 当前数量, 上限)
        """
        level = await self.get_user_level(chat_id)
        limit = PERMISSIONS["follow_limit"].get(level, 0)

        user = await self.get_user(chat_id)
        if not user:
            return False, 0, limit

        current_count = len(user.watched_wallets or [])
        can_follow = current_count < limit

        return can_follow, current_count, limit

    async def set_user_level(
        self,
        chat_id: str,
        level: int,
        days: int = 30
    ) -> bool:
        """
        设置用户会员等级
        Args:
            chat_id: 用户ID
            level: 会员等级
            days: 有效天数，0表示永久
        """
        from datetime import timedelta

        async with get_session() as session:
            result = await session.execute(
                select(UserSubscription).where(UserSubscription.chat_id == chat_id)
            )
            user = result.scalar_one_or_none()

            if not user:
                # 创建新用户
                user = UserSubscription(
                    chat_id=chat_id,
                    member_level=level,
                    member_expires=datetime.utcnow() + timedelta(days=days) if days > 0 else None
                )
                session.add(user)
            else:
                user.member_level = level
                if days > 0:
                    # 如果已有会员且未过期，则续期
                    if user.member_expires and user.member_expires > datetime.utcnow():
                        user.member_expires = user.member_expires + timedelta(days=days)
                    else:
                        user.member_expires = datetime.utcnow() + timedelta(days=days)
                else:
                    user.member_expires = None  # 永久

            level_name = self.get_level_name(level)
            logger.info(f"设置用户 {chat_id} 等级为 {level_name}，有效期 {days} 天")
            return True

    def get_upgrade_text(self) -> str:
        """获取升级提示文本（同步版本，使用默认价格）"""
        return """
📦 <b>会员套餐</b>

⭐ <b>VIP会员</b> - $9.9/月
• 实时预警推送（二三级）
• 关注5个钱包动态追踪
• 每日20次深度查询
• TOP10聪明钱排行
• 市场持仓者分析
• 关联钱包分析
• 高级筛选工具

💎 <b>Pro会员</b> - $19.9/月
• 全部VIP功能
• 一级预警（最高优先级）
• 关注30个钱包
• 无限次查询
• TOP30聪明钱排行
• 市场集群检测（独家）
• 每日5次手动扫描

━━━━━━━━━━━━━━━━
💬 开通请联系: @isdanianx
"""

    async def get_upgrade_text_async(self) -> str:
        """获取升级提示文本（异步版本，支持特惠）"""
        from src.services.config_service import config_service

        # 获取特惠配置
        promo_enabled = await config_service.get_bool("promo_enabled", False)

        if promo_enabled:
            # 特惠模式
            promo_title = await config_service.get("promo_title", "限时特惠")
            vip_price = await config_service.get_float("promo_vip_price", 9.9)
            pro_price = await config_service.get_float("promo_pro_price", 19.9)
            vip_original = await config_service.get_float("promo_vip_original", 9.9)
            pro_original = await config_service.get_float("promo_pro_original", 19.9)
            end_date = await config_service.get("promo_end_date", "")

            # 计算折扣
            vip_discount = int((1 - vip_price / vip_original) * 100) if vip_original > 0 else 0
            pro_discount = int((1 - pro_price / pro_original) * 100) if pro_original > 0 else 0

            end_text = f"\n⏰ 活动截止: {end_date}" if end_date else ""

            return f"""
🔥 <b>{promo_title}</b> 🔥{end_text}

⭐ <b>VIP会员</b>
<s>${vip_original}</s> → <b>${vip_price}/月</b> 省{vip_discount}%
┌─────────────────
│ ✅ 实时预警推送（二三级）
│ ✅ 关注5个钱包动态追踪
│ ✅ 每日20次深度查询
│ ✅ TOP10聪明钱排行
│ ✅ 市场持仓者分析
│ ✅ 关联钱包分析
│ ✅ 高级筛选工具
└─────────────────

💎 <b>Pro会员</b> ⭐推荐
<s>${pro_original}</s> → <b>${pro_price}/月</b> 省{pro_discount}%
┌─────────────────
│ ✅ 全部VIP功能
│ 🔴 一级预警（最高优先级）
│ ✅ 关注30个钱包
│ ✅ 无限次查询
│ ✅ TOP30聪明钱排行
│ 🔒 市场集群检测（独家）
│ ✅ 每日5次手动扫描
└─────────────────

━━━━━━━━━━━━━━━━
💬 立即开通: @isdanianx
"""
        else:
            # 正常模式
            return """
📦 <b>会员套餐</b>

⭐ <b>VIP会员</b> - <b>$9.9/月</b>
┌─────────────────
│ ✅ 实时预警推送（二三级）
│ ✅ 关注5个钱包动态追踪
│ ✅ 每日20次深度查询
│ ✅ TOP10聪明钱排行
│ ✅ 市场持仓者分析
│ ✅ 关联钱包分析
│ ✅ 高级筛选工具
└─────────────────

💎 <b>Pro会员</b> - <b>$19.9/月</b> ⭐推荐
┌─────────────────
│ ✅ 全部VIP功能
│ 🔴 一级预警（最高优先级）
│ ✅ 关注30个钱包
│ ✅ 无限次查询
│ ✅ TOP30聪明钱排行
│ 🔒 市场集群检测（独家）
│ ✅ 每日5次手动扫描
└─────────────────

━━━━━━━━━━━━━━━━
💬 开通请联系: @isdanianx
"""

    def get_no_permission_text(self, feature: str = "") -> str:
        """获取无权限提示文本"""
        feature_text = f"「{feature}」" if feature else "此功能"
        return f"""
🔒 {feature_text}为会员功能

升级会员解锁更多功能！
使用 /upgrade 查看套餐详情

💬 联系管理员开通: @isdanianx
"""

    def get_limit_reached_text(self, feature: str, used: int, limit: int) -> str:
        """获取达到限制的提示文本"""
        return f"""
⚠️ 今日{feature}次数已用完

已使用: {used}/{limit} 次

升级会员获取更多次数！
使用 /upgrade 查看套餐详情
"""

    def get_required_level_text(self, permission: str) -> str:
        """获取某个权限所需的最低等级"""
        perm_config = PERMISSIONS.get(permission, {})
        for level in [MemberLevel.FREE, MemberLevel.VIP, MemberLevel.PRO]:
            if perm_config.get(level, False):
                return self.get_level_name(level)
        return "Pro会员"

    async def get_user_permissions_summary(self, chat_id: str) -> Dict[str, Any]:
        """获取用户权限摘要"""
        level = await self.get_user_level(chat_id)
        user = await self.get_user(chat_id)

        return {
            "level": level,
            "level_name": self.get_level_name(level),
            "level_emoji": self.get_level_emoji(level),
            "expires": user.member_expires if user else None,
            "follow_limit": PERMISSIONS["follow_limit"].get(level, 0),
            "wallet_daily_limit": PERMISSIONS["wallet_daily_limit"].get(level, 0),
            "scan_daily_limit": PERMISSIONS["scan_daily_limit"].get(level, 0),
            "alert_levels": PERMISSIONS["alert_levels"].get(level, []),
            "can_use_smart": PERMISSIONS["can_use_smart"].get(level, False),
            "can_use_market": PERMISSIONS["can_use_market"].get(level, False),
            "can_use_mcluster": PERMISSIONS["can_use_mcluster"].get(level, False),
        }


# ============== 定时任务函数 ==============

async def reset_daily_limits():
    """
    每日重置所有用户的使用次数
    建议在每天 UTC 00:00 执行
    """
    async with get_session() as session:
        today = date.today().isoformat()
        await session.execute(
            sql_update(UserSubscription)
            .where(UserSubscription.last_usage_date != today)
            .values(
                daily_wallet_queries=0,
                daily_scan_count=0,
                last_usage_date=today
            )
        )
        await session.commit()

    logger.info("每日使用次数已重置")


async def check_expired_members(bot=None):
    """
    检查并降级过期会员
    建议每小时执行一次

    Args:
        bot: Telegram Bot 实例，用于发送通知（可选）
    """
    # 使用不带时区的 UTC 时间，与数据库字段匹配
    now = datetime.utcnow()

    async with get_session() as session:
        result = await session.execute(
            select(UserSubscription)
            .where(UserSubscription.member_expires.isnot(None))
            .where(UserSubscription.member_expires <= now)
            .where(UserSubscription.member_level > MemberLevel.FREE)
        )
        expired_users = result.scalars().all()

        expired_count = 0
        for user in expired_users:
            old_level = user.member_level
            user.member_level = MemberLevel.FREE

            logger.info(f"用户 {user.chat_id} 会员已过期，从 {old_level} 降级为免费用户")
            expired_count += 1

            # 可选：发送过期通知
            if bot:
                try:
                    await bot.send_message(
                        chat_id=user.chat_id,
                        text=(
                            "📢 <b>会员到期提醒</b>\n\n"
                            "您的会员已到期，已降级为免费用户。\n\n"
                            "续费或升级请联系管理员: @isdanianx\n"
                            "或使用 /upgrade 查看套餐详情"
                        ),
                        parse_mode="HTML"
                    )
                except Exception as e:
                    logger.warning(f"发送过期通知失败 {user.chat_id}: {e}")

        if expired_count > 0:
            await session.commit()
            logger.info(f"已处理 {expired_count} 个过期会员")

    return expired_count


async def get_expiring_members(days: int = 3) -> List[UserSubscription]:
    """
    获取即将过期的会员（用于提前通知）

    Args:
        days: 几天内过期
    """
    # 使用不带时区的 UTC 时间，与数据库字段匹配
    now = datetime.utcnow()
    expiry_threshold = now + timedelta(days=days)

    async with get_session() as session:
        result = await session.execute(
            select(UserSubscription)
            .where(UserSubscription.member_expires.isnot(None))
            .where(UserSubscription.member_expires > now)
            .where(UserSubscription.member_expires <= expiry_threshold)
            .where(UserSubscription.member_level > MemberLevel.FREE)
        )
        return list(result.scalars().all())


# 创建全局服务实例
permission_service = PermissionService()
