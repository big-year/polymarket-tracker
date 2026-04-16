"""
Polymarket API 客户端
封装 Gamma API, Data API, CLOB API 调用
"""
import httpx
from typing import List, Optional, Dict, Any
from tenacity import retry, stop_after_attempt, wait_exponential
from datetime import datetime

from config.settings import get_settings
from src.utils.logger import get_logger
from src.api.models import (
    Market, Activity, Position, Holder, OrderBook,
    TradeType, TradeSide, UserProfile, SearchResult, Event
)

logger = get_logger(__name__)
settings = get_settings()


class PolymarketClient:
    """Polymarket API 客户端"""

    def __init__(self):
        self.gamma_url = settings.gamma_api_url
        self.data_url = settings.data_api_url
        self.clob_url = settings.clob_api_url
        self.timeout = httpx.Timeout(30.0)

    @retry(
        stop=stop_after_attempt(settings.api_retry_times),
        wait=wait_exponential(multiplier=settings.api_retry_delay, min=1, max=10)
    )
    async def _request(self, url: str, params: Dict = None) -> Any:
        """发起 HTTP 请求"""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            return response.json()

    # ==================== Gamma API ====================

    async def get_markets(
        self,
        limit: int = 20,
        offset: int = 0,
        active: bool = True,
        closed: bool = False,
        order: str = "-volume"
    ) -> List[Market]:
        """获取市场列表"""
        url = f"{self.gamma_url}/markets"
        params = {
            "limit": limit,
            "offset": offset,
            "active": str(active).lower(),
            "closed": str(closed).lower(),
        }
        # 只有指定了排序才添加 order 参数
        if order:
            params["order"] = order

        try:
            data = await self._request(url, params)
            markets = []
            for item in data:
                try:
                    # 处理 conditionId (驼峰命名，Gamma API 使用)
                    condition_id = item.get("conditionId") or item.get("condition_id", "")

                    # 跳过没有 condition_id 的市场
                    if not condition_id:
                        continue

                    market = Market(
                        id=str(item.get("id", "")),
                        condition_id=condition_id,
                        question=item.get("question", ""),
                        slug=item.get("slug"),
                        volume=float(item.get("volume", 0) or 0),
                        liquidity=float(item.get("liquidity", 0) or 0),
                        end_date_iso=item.get("endDateIso") or item.get("end_date_iso"),
                        enable_order_book=item.get("enableOrderBook", item.get("enable_order_book", True)),
                        active=item.get("active", True),
                        closed=item.get("closed", False),
                        tokens=[]
                    )

                    # 解析 tokens - Gamma API 使用 clobTokenIds (JSON 字符串) 和 outcomes
                    clob_token_ids = item.get("clobTokenIds")
                    outcomes = item.get("outcomes")
                    outcome_prices = item.get("outcomePrices")

                    if clob_token_ids and outcomes:
                        import json
                        try:
                            token_ids = json.loads(clob_token_ids) if isinstance(clob_token_ids, str) else clob_token_ids
                            outcome_list = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
                            price_list = json.loads(outcome_prices) if isinstance(outcome_prices, str) else (outcome_prices or [])

                            from src.api.models import Token
                            for i, token_id in enumerate(token_ids):
                                outcome = outcome_list[i] if i < len(outcome_list) else ""
                                price = float(price_list[i]) if i < len(price_list) else 0
                                market.tokens.append(Token(
                                    token_id=str(token_id),
                                    outcome=outcome,
                                    price=price
                                ))
                        except (json.JSONDecodeError, TypeError) as e:
                            logger.debug(f"解析 tokens 失败: {e}")

                    markets.append(market)
                except Exception as e:
                    logger.warning(f"解析市场数据失败: {e}")
                    continue
            return markets
        except Exception as e:
            logger.error(f"获取市场列表失败: {e}")
            return []

    async def get_market_by_id(self, market_id: str) -> Optional[Market]:
        """获取单个市场详情"""
        url = f"{self.gamma_url}/markets/{market_id}"
        try:
            item = await self._request(url)
            # 使用与 get_markets 相同的解析逻辑
            condition_id = item.get("conditionId") or item.get("condition_id", "")
            if not condition_id:
                return None

            market = Market(
                id=str(item.get("id", "")),
                condition_id=condition_id,
                question=item.get("question", ""),
                slug=item.get("slug"),
                volume=float(item.get("volume", 0) or 0),
                liquidity=float(item.get("liquidity", 0) or 0),
                end_date_iso=item.get("endDateIso") or item.get("end_date_iso"),
                enable_order_book=item.get("enableOrderBook", item.get("enable_order_book", True)),
                active=item.get("active", True),
                closed=item.get("closed", False),
                tokens=[]
            )

            # 解析 tokens
            clob_token_ids = item.get("clobTokenIds")
            outcomes = item.get("outcomes")
            outcome_prices = item.get("outcomePrices")

            if clob_token_ids and outcomes:
                import json
                try:
                    token_ids = json.loads(clob_token_ids) if isinstance(clob_token_ids, str) else clob_token_ids
                    outcome_list = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
                    price_list = json.loads(outcome_prices) if isinstance(outcome_prices, str) else (outcome_prices or [])

                    from src.api.models import Token
                    for i, token_id in enumerate(token_ids):
                        outcome = outcome_list[i] if i < len(outcome_list) else ""
                        price = float(price_list[i]) if i < len(price_list) else 0
                        market.tokens.append(Token(
                            token_id=str(token_id),
                            outcome=outcome,
                            price=price
                        ))
                except (json.JSONDecodeError, TypeError) as e:
                    logger.debug(f"解析 tokens 失败: {e}")

            return market
        except Exception as e:
            logger.error(f"获取市场详情失败: {e}")
            return None

    async def get_market_by_slug(self, slug: str) -> Optional[Market]:
        """通过 slug 获取市场详情"""
        url = f"{self.gamma_url}/markets/slug/{slug}"
        try:
            item = await self._request(url)
            # 使用与 get_market_by_id 相同的解析逻辑
            condition_id = item.get("conditionId") or item.get("condition_id", "")
            if not condition_id:
                return None

            market = Market(
                id=str(item.get("id", "")),
                condition_id=condition_id,
                question=item.get("question", ""),
                slug=item.get("slug"),
                volume=float(item.get("volume", 0) or 0),
                liquidity=float(item.get("liquidity", 0) or 0),
                end_date_iso=item.get("endDateIso") or item.get("end_date_iso"),
                enable_order_book=item.get("enableOrderBook", item.get("enable_order_book", True)),
                active=item.get("active", True),
                closed=item.get("closed", False),
                tokens=[]
            )

            # 解析 tokens
            clob_token_ids = item.get("clobTokenIds")
            outcomes = item.get("outcomes")
            outcome_prices = item.get("outcomePrices")

            if clob_token_ids and outcomes:
                import json
                try:
                    token_ids = json.loads(clob_token_ids) if isinstance(clob_token_ids, str) else clob_token_ids
                    outcome_list = json.loads(outcomes) if isinstance(outcomes, str) else outcomes
                    price_list = json.loads(outcome_prices) if isinstance(outcome_prices, str) else (outcome_prices or [])

                    from src.api.models import Token
                    for i, token_id in enumerate(token_ids):
                        outcome = outcome_list[i] if i < len(outcome_list) else ""
                        price = float(price_list[i]) if i < len(price_list) else 0
                        market.tokens.append(Token(
                            token_id=str(token_id),
                            outcome=outcome,
                            price=price
                        ))
                except (json.JSONDecodeError, TypeError) as e:
                    logger.debug(f"解析 tokens 失败: {e}")

            return market
        except Exception as e:
            logger.error(f"通过 slug 获取市场详情失败: {e}")
            return None

    async def search(
        self,
        query: str,
        active: bool = True,
        limit: int = 20
    ) -> SearchResult:
        """
        全局搜索 - 同时搜索事件、市场和用户
        返回包含 events, markets, profiles 的搜索结果

        注意: 如果官方搜索API不可用，会回退到本地过滤方式
        """
        # 先尝试官方搜索API
        url = f"{self.gamma_url}/search"
        params = {
            "q": query,
            "active": str(active).lower(),
            "limit": limit
        }

        try:
            data = await self._request(url, params)
            return SearchResult(
                events=data.get("events", []),
                markets=data.get("markets", []),
                profiles=data.get("profiles", [])
            )
        except Exception as e:
            logger.debug(f"官方搜索API不可用，使用本地过滤: {e}")

            # 回退：使用本地过滤方式搜索市场
            try:
                markets = await self.get_markets(
                    limit=200,
                    active=active,
                    order="-volume"
                )

                # 本地关键词过滤
                query_lower = query.lower()
                matched_markets = []
                for m in markets:
                    if query_lower in m.question.lower():
                        # 转换为字典格式以匹配SearchResult
                        matched_markets.append({
                            "id": m.id,
                            "question": m.question,
                            "conditionId": m.condition_id,
                            "slug": m.slug,
                            "volume": str(m.volume),
                            "liquidity": str(m.liquidity),
                            "outcomePrices": [str(t.price) for t in m.tokens] if m.tokens else [],
                            "active": m.active
                        })

                return SearchResult(
                    events=[],
                    markets=matched_markets[:limit],
                    profiles=[]
                )
            except Exception as e2:
                logger.error(f"搜索失败: {e2}")
                return SearchResult()

    async def get_user_profile(self, wallet_address: str) -> Optional[UserProfile]:
        """
        获取用户公开资料
        包含用户名、头像、创建时间等信息
        """
        url = f"{self.gamma_url}/profiles/{wallet_address}"

        try:
            data = await self._request(url)
            return UserProfile(
                id=data.get("id"),
                address=data.get("address", wallet_address),
                display_name=data.get("displayName"),
                handle=data.get("handle"),
                bio=data.get("bio"),
                image=data.get("image"),
                banner=data.get("banner"),
                is_verified=data.get("isVerified", False),
                is_banned=data.get("isBanned", False),
                referral_code=data.get("referralCode"),
                last_seen=data.get("lastSeen"),
                created_at=data.get("createdAt"),
                updated_at=data.get("updatedAt")
            )
        except Exception as e:
            logger.debug(f"获取用户资料失败 {wallet_address}: {e}")
            return None

    async def get_events(
        self,
        limit: int = 20,
        offset: int = 0,
        active: bool = True,
        order: str = "volume",
        ascending: bool = False,
        tag_id: int = None
    ) -> List[Event]:
        """获取事件列表"""
        url = f"{self.gamma_url}/events"
        params = {
            "limit": limit,
            "offset": offset,
            "active": str(active).lower(),
            "order": order,
            "ascending": str(ascending).lower()
        }

        if tag_id:
            params["tag_id"] = tag_id

        try:
            data = await self._request(url, params)
            events = []
            for item in data:
                try:
                    event = Event(
                        id=item.get("id", 0),
                        title=item.get("title", ""),
                        slug=item.get("slug"),
                        description=item.get("description"),
                        image=item.get("image"),
                        icon=item.get("icon"),
                        active=item.get("active", True),
                        closed=item.get("closed", False),
                        archived=item.get("archived", False),
                        volume=float(item.get("volume", 0) or 0),
                        liquidity=float(item.get("liquidity", 0) or 0),
                        category=item.get("category"),
                        tags=item.get("tags", []),
                        markets=item.get("markets", [])
                    )
                    events.append(event)
                except Exception as e:
                    logger.warning(f"解析事件数据失败: {e}")
                    continue
            return events
        except Exception as e:
            logger.error(f"获取事件列表失败: {e}")
            return []

    async def get_event_by_id(self, event_id: int) -> Optional[Event]:
        """获取单个事件详情"""
        url = f"{self.gamma_url}/events/{event_id}"
        try:
            item = await self._request(url)
            return Event(
                id=item.get("id", 0),
                title=item.get("title", ""),
                slug=item.get("slug"),
                description=item.get("description"),
                image=item.get("image"),
                icon=item.get("icon"),
                active=item.get("active", True),
                closed=item.get("closed", False),
                archived=item.get("archived", False),
                volume=float(item.get("volume", 0) or 0),
                liquidity=float(item.get("liquidity", 0) or 0),
                category=item.get("category"),
                tags=item.get("tags", []),
                markets=item.get("markets", [])
            )
        except Exception as e:
            logger.error(f"获取事件详情失败: {e}")
            return None

    async def get_tags(self, active: bool = True, limit: int = 50) -> List[dict]:
        """获取标签列表"""
        url = f"{self.gamma_url}/tags"
        params = {
            "active": str(active).lower(),
            "limit": limit
        }

        try:
            return await self._request(url, params)
        except Exception as e:
            logger.error(f"获取标签列表失败: {e}")
            return []

    # ==================== Data API ====================

    async def get_activity(
        self,
        user: str,
        market: str = None,
        trade_type: List[TradeType] = None,
        side: TradeSide = None,
        start: int = None,
        end: int = None,
        sort_by: str = "TIMESTAMP",
        sort_direction: str = "DESC",
        limit: int = 100,
        offset: int = 0
    ) -> List[Activity]:
        """获取用户交易活动"""
        url = f"{self.data_url}/activity"
        params = {
            "user": user,
            "sortBy": sort_by,
            "sortDirection": sort_direction,
            "limit": limit,
            "offset": offset
        }

        if market:
            params["market"] = market
        if trade_type:
            params["type"] = ",".join([t.value for t in trade_type])
        if side:
            params["side"] = side.value
        if start:
            params["start"] = start
        if end:
            params["end"] = end

        try:
            data = await self._request(url, params)
            activities = []
            for item in data:
                try:
                    # 处理 side 字段 - 可能为空字符串
                    side_value = item.get("side")
                    if side_value == "" or side_value is None:
                        side_value = None

                    # 处理 type 字段 - 可能有未知类型
                    type_value = item.get("type", "TRADE")
                    try:
                        TradeType(type_value)
                    except ValueError:
                        type_value = "UNKNOWN"

                    activity = Activity(
                        proxyWallet=item.get("proxyWallet", user),
                        timestamp=item.get("timestamp", 0),
                        conditionId=item.get("conditionId", ""),
                        type=type_value,
                        size=float(item.get("size", 0) or 0),
                        usdcSize=float(item.get("usdcSize", 0) or 0),
                        transactionHash=item.get("transactionHash"),
                        price=float(item.get("price", 0) or 0) if item.get("price") else None,
                        asset=item.get("asset"),
                        side=side_value,
                        outcomeIndex=item.get("outcomeIndex"),
                        title=item.get("title"),
                        slug=item.get("slug"),
                        eventSlug=item.get("eventSlug"),  # 事件级 slug
                        outcome=item.get("outcome")
                    )
                    activities.append(activity)
                except Exception as e:
                    logger.warning(f"解析活动数据失败: {e}")
                    continue
            return activities
        except Exception as e:
            logger.error(f"获取用户活动失败: {e}")
            return []

    async def get_all_activity(self, user: str, batch_size: int = 500) -> List[Activity]:
        """获取用户全部交易活动（分页获取）"""
        all_activities = []
        offset = 0

        while True:
            activities = await self.get_activity(
                user=user,
                sort_by="TIMESTAMP",
                sort_direction="ASC",
                limit=batch_size,
                offset=offset
            )

            if not activities:
                break

            all_activities.extend(activities)
            offset += batch_size

            if len(activities) < batch_size:
                break

        return all_activities

    async def get_positions(
        self,
        user: str,
        market: str = None,
        size_threshold: float = None,
        sort_by: str = "TOKENS",
        sort_direction: str = "DESC"
    ) -> List[Position]:
        """获取用户持仓"""
        url = f"{self.data_url}/positions"
        params = {
            "user": user,
            "sortBy": sort_by,
            "sortDirection": sort_direction
        }

        if market:
            params["market"] = market
        if size_threshold:
            params["sizeThreshold"] = size_threshold

        try:
            data = await self._request(url, params)
            positions = []
            for item in data:
                try:
                    position = Position(
                        proxyWallet=item.get("proxyWallet", user),
                        asset=item.get("asset", ""),
                        conditionId=item.get("conditionId", ""),
                        size=float(item.get("size", 0) or 0),
                        avgPrice=float(item.get("avgPrice", 0) or 0),
                        initialValue=float(item.get("initialValue", 0) or 0),
                        currentValue=float(item.get("currentValue", 0) or 0),
                        cashPnl=float(item.get("cashPnl", 0) or 0),
                        percentPnl=float(item.get("percentPnl", 0) or 0),
                        totalBought=float(item.get("totalBought", 0) or 0) if item.get("totalBought") else None,
                        realizedPnl=float(item.get("realizedPnl", 0) or 0) if item.get("realizedPnl") else None,
                        curPrice=float(item.get("curPrice", 0) or 0) if item.get("curPrice") else None,
                        redeemable=item.get("redeemable", False),
                        title=item.get("title"),
                        outcome=item.get("outcome"),
                        outcomeIndex=item.get("outcomeIndex")
                    )
                    positions.append(position)
                except Exception as e:
                    logger.warning(f"解析持仓数据失败: {e}")
                    continue
            return positions
        except Exception as e:
            logger.error(f"获取用户持仓失败: {e}")
            return []

    async def get_holders(
        self,
        market: str,
        limit: int = 100
    ) -> List[Holder]:
        """获取市场持有者列表"""
        url = f"{self.data_url}/holders"
        params = {
            "market": market,
            "limit": limit
        }

        try:
            data = await self._request(url, params)
            holders = []

            logger.debug(f"Holders API 返回数据类型: {type(data)}, 长度: {len(data) if isinstance(data, list) else 'N/A'}")

            # API 返回格式: [{token, holders: [{proxyWallet, amount, ...}]}]
            if isinstance(data, list):
                for token_data in data:
                    if isinstance(token_data, dict) and "holders" in token_data:
                        # 嵌套格式: [{token: "xxx", holders: [{proxyWallet, amount}]}]
                        for item in token_data.get("holders", []):
                            try:
                                holder = Holder(
                                    address=item.get("proxyWallet", ""),
                                    positionSize=float(item.get("amount", 0) or 0),
                                    value=None
                                )
                                if holder.address:
                                    holders.append(holder)
                            except Exception as e:
                                logger.debug(f"解析持有者数据失败: {e}")
                                continue
                    elif isinstance(token_data, dict) and "proxyWallet" in token_data:
                        # 直接格式: [{proxyWallet, amount, ...}]
                        try:
                            holder = Holder(
                                address=token_data.get("proxyWallet", ""),
                                positionSize=float(token_data.get("amount", 0) or 0),
                                value=None
                            )
                            if holder.address:
                                holders.append(holder)
                        except Exception as e:
                            logger.debug(f"解析持有者数据失败: {e}")
                            continue
                    elif isinstance(token_data, dict) and "address" in token_data:
                        # 另一种格式: [{address, positionSize, ...}]
                        try:
                            holder = Holder(
                                address=token_data.get("address", ""),
                                positionSize=float(token_data.get("positionSize", 0) or 0),
                                value=float(token_data.get("value", 0) or 0) if token_data.get("value") else None
                            )
                            if holder.address:
                                holders.append(holder)
                        except Exception as e:
                            logger.debug(f"解析持有者数据失败: {e}")
                            continue

            # 去重（同一个地址可能在多个 token 中出现）
            seen = set()
            unique_holders = []
            for h in holders:
                if h.address not in seen:
                    seen.add(h.address)
                    unique_holders.append(h)

            logger.debug(f"解析得到 {len(unique_holders)} 个持有者")
            return unique_holders
        except Exception as e:
            logger.error(f"获取市场持有者失败: {e}")
            return []

    # ==================== CLOB API ====================

    async def get_order_book(self, token_id: str) -> Optional[OrderBook]:
        """获取订单簿"""
        url = f"{self.clob_url}/book"
        params = {"token_id": token_id}

        try:
            data = await self._request(url, params)
            return OrderBook(
                market=data.get("market", ""),
                asset_id=data.get("asset_id", token_id),
                bids=data.get("bids", []),
                asks=data.get("asks", [])
            )
        except Exception as e:
            logger.error(f"获取订单簿失败: {e}")
            return None

    async def get_price(self, token_id: str, side: str = "BUY") -> Optional[float]:
        """获取最新价格"""
        url = f"{self.clob_url}/price"
        params = {
            "token_id": token_id,
            "side": side
        }

        try:
            data = await self._request(url, params)
            return float(data.get("price", 0))
        except Exception as e:
            logger.error(f"获取价格失败: {e}")
            return None

    async def get_prices_history(
        self,
        token_id: str,
        interval: str = "1d",
        start_ts: int = None,
        end_ts: int = None
    ) -> List[Dict]:
        """获取价格历史"""
        url = f"{self.clob_url}/prices-history"
        params = {
            "market": token_id,
            "interval": interval
        }

        if start_ts:
            params["startTs"] = start_ts
        if end_ts:
            params["endTs"] = end_ts

        try:
            data = await self._request(url, params)
            return data.get("history", [])
        except Exception as e:
            logger.error(f"获取价格历史失败: {e}")
            return []


# 创建全局客户端实例
polymarket_client = PolymarketClient()
