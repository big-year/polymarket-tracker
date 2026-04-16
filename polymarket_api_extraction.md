# Polymarket API 核心信息提取
## 用于开发智能钱包追踪系统

---

## 一、API 架构概览

### 1.1 核心 API 服务
Polymarket 提供四个主要 API 端点:

| API 名称 | 基础 URL | 用途 | 认证需求 |
|---------|---------|------|---------|
| **Gamma API** | `https://gamma-api.polymarket.com` | 市场发现和元数据 | ❌ 无需认证(公开) |
| **CLOB API** | `https://clob.polymarket.com` | 实时价格、订单簿、交易 | ✅ 需要认证(交易) / ❌ 无需(查询) |
| **Data API** | `https://data-api.polymarket.com` | 用户持仓、交易历史、活动 | ❌ 无需认证(公开) |
| **WebSocket** | `wss://ws-subscriptions-clob.polymarket.com/ws/` | 实时更新订阅 | 部分需要认证 |

---

## 二、我们需要的核心功能

### 2.1 Gamma API - 市场信息获取

#### 获取市场列表
```bash
GET https://gamma-api.polymarket.com/markets
```

**查询参数**:
- `limit`: 返回数量(默认 20)
- `offset`: 分页偏移量
- `closed`: true/false (是否包含已关闭市场)
- `active`: true/false (只返回活跃市场)
- `archived`: true/false
- `tag_id`: 按标签筛选
- `order`: 排序方式(volume, liquidity)

**返回字段**(我们需要的):
```json
{
  "id": "市场ID",
  "condition_id": "条件ID(唯一标识)",
  "question": "市场问题",
  "slug": "URL友好标识",
  "tokens": [
    {
      "token_id": "YES token ID",
      "outcome": "Yes",
      "price": 0.52
    },
    {
      "token_id": "NO token ID", 
      "outcome": "No",
      "price": 0.48
    }
  ],
  "volume": 1234567.89,
  "liquidity": 987654.32,
  "end_date_iso": "2025-01-20T00:00:00Z",
  "enable_order_book": true,
  "active": true
}
```

#### 获取事件信息
```bash
GET https://gamma-api.polymarket.com/events
```

**用途**: 一个事件可能包含多个相关市场,用于聚合分析

---

### 2.2 Data API - 用户活动追踪(核心功能)

#### 🔥 获取用户交易活动(最重要)
```bash
GET https://data-api.polymarket.com/activity
```

**查询参数**:
- `user`: **钱包地址(必需)**
- `market`: condition_id (可选,筛选特定市场)
- `eventId`: 事件ID (可选)
- `type`: TRADE, SPLIT, MERGE, REDEEM, REWARD, CONVERSION (可选,逗号分隔)
- `side`: BUY 或 SELL (可选)
- `start`: 起始时间戳(秒)
- `end`: 结束时间戳(秒)
- `sortBy`: TIMESTAMP, TOKENS, CASH (默认 TIMESTAMP)
- `sortDirection`: ASC 或 DESC (默认 DESC)
- `limit`: 返回数量
- `offset`: 分页

**返回数据**:
```json
[
  {
    "proxyWallet": "0x742d...a3f1",
    "timestamp": 1704067200,
    "conditionId": "0xdd224...",
    "type": "TRADE",
    "size": 85000,
    "usdcSize": 44200,
    "transactionHash": "0xabc...",
    "price": 0.52,
    "asset": "token_id",
    "side": "BUY",
    "outcomeIndex": 0,
    "title": "Trump wins 2024",
    "slug": "trump-wins-2024",
    "outcome": "Yes"
  }
]
```

#### 获取用户持仓
```bash
GET https://data-api.polymarket.com/positions
```

**查询参数**:
- `user`: 钱包地址(必需)
- `market`: condition_id (可选)
- `sizeThreshold`: 最小持仓规模(可选)
- `sortBy`: TOKENS, CURRENT, INITIAL, CASHPNL, PERCENTPNL, TITLE, RESOLVING, PRICE
- `sortDirection`: ASC 或 DESC

**返回数据**:
```json
[
  {
    "proxyWallet": "0x6af7...",
    "asset": "token_id",
    "conditionId": "0xd007...",
    "size": 90548.087076,
    "avgPrice": 0.020628,
    "initialValue": 1867.83,
    "currentValue": 5840.35,
    "cashPnl": 3972.53,
    "percentPnl": 212.68,
    "totalBought": 109548.077076,
    "realizedPnl": -894.40,
    "curPrice": 0.0645,
    "redeemable": false,
    "title": "2024 presidential election",
    "outcome": "Yes",
    "outcomeIndex": 0
  }
]
```

#### 获取市场前几大持仓者
```bash
GET https://data-api.polymarket.com/holders
```

**查询参数**:
- `market`: condition_id (必需)
- `limit`: 返回数量

**用途**: 识别市场中的大户

---

### 2.3 CLOB API - 实时价格和订单簿

#### 获取订单簿
```bash
GET https://clob.polymarket.com/book
```

**查询参数**:
- `token_id`: token ID(必需)

**返回数据**:
```json
{
  "market": "0xdd224...",
  "asset_id": "token_id",
  "bids": [
    {"price": "0.52", "size": "1000"},
    {"price": "0.51", "size": "2500"}
  ],
  "asks": [
    {"price": "0.53", "size": "800"},
    {"price": "0.54", "size": "1200"}
  ]
}
```

#### 获取最新价格
```bash
GET https://clob.polymarket.com/price
```

**查询参数**:
- `token_id`: token ID
- `side`: BUY 或 SELL

#### 获取价格历史
```bash
GET https://clob.polymarket.com/prices-history
```

**查询参数**:
- `market`: token_id
- `interval`: max, 1w, 1d, 6h, 1h
- `startTs`: 起始时间戳
- `endTs`: 结束时间戳
- `fidelity`: 数据精度

---

### 2.4 WebSocket - 实时监控

#### 订阅市场更新
```
wss://ws-subscriptions-clob.polymarket.com/ws/market
```

**订阅消息**:
```json
{
  "auth": {},
  "markets": ["token_id_1", "token_id_2"]
}
```

**接收消息类型**:
- `price_change`: 价格变化
- `book`: 订单簿更新
- `last_trade_price`: 最新成交价

#### 订阅用户订单(需要认证)
```
wss://ws-subscriptions-clob.polymarket.com/ws/user
```

---

## 三、关键数据字段说明

### 3.1 钱包识别相关

| 字段 | 说明 | 如何获取 |
|------|------|---------|
| `proxyWallet` | 用户钱包地址 | Data API 所有端点 |
| `timestamp` | 交易时间戳(秒) | `/activity` |
| `transactionHash` | 链上交易哈希 | `/activity` |

### 3.2 交易特征相关

| 字段 | 说明 | 计算方法 |
|------|------|---------|
| `size` | 交易数量(token) | `/activity` 直接获取 |
| `usdcSize` | 交易金额(USDC) | `/activity` 直接获取 |
| `price` | 成交价格 | `/activity` 直接获取 |
| `side` | BUY/SELL | `/activity` 直接获取 |
| 参与市场数 | 钱包参与的不同市场 | 统计 `/activity` 中唯一 `conditionId` |
| 钱包创建时间 | 首次链上活动时间 | 取 `/activity` 最早的 `timestamp` |
| wc/tx 比率 | 创建到首次交易时间占比 | `(首次交易时间 - 创建时间) / 总活跃时长` |

### 3.3 市场信息相关

| 字段 | 说明 | API |
|------|------|-----|
| `condition_id` | 市场唯一标识 | Gamma/Data API |
| `token_id` | 具体结果 token | Gamma API |
| `question`/`title` | 市场问题 | Gamma API |
| `volume` | 交易量 | Gamma API |
| `liquidity` | 流动性 | Gamma API |
| `end_date_iso` | 结算时间 | Gamma API |

---

## 四、实现智能钱包追踪的数据流

### 4.1 核心监控流程

```
1. 订阅 WebSocket (市场更新)
   ↓
2. 检测到大额交易/价格异动
   ↓
3. 调用 Data API /holders (获取大户列表)
   ↓
4. 对每个可疑钱包:
   - 调用 /activity (获取完整交易历史)
   - 调用 /positions (获取当前持仓)
   ↓
5. 计算 Radar 评分:
   - 钱包年龄: 最早 timestamp
   - 参与市场数: 唯一 condition_id 数量
   - 交易频率: 交易次数 / 活跃天数
   - 平均交易规模: avg(usdcSize)
   - 胜率: 盈利交易 / 总交易
   - wc/tx: (首次交易 - 创建时间) / 活跃时长
   ↓
6. 高分钱包 → 触发预警
```

### 4.2 扫描策略

#### 策略 1: 新钱包大额交易扫描
```python
# 伪代码
for market in hot_markets:
    holders = get_holders(market.condition_id, limit=100)
    for holder in holders:
        activity = get_activity(holder.address)
        
        # 筛选条件
        if (
            len(activity) < 5 and  # 交易次数少
            activity[0]['timestamp'] > (now - 86400) and  # 创建<24h
            activity[0]['usdcSize'] > 10000  # 大额
        ):
            # 可疑钱包!
            calculate_radar_score(holder)
```

#### 策略 2: 实时交易流监控
```python
# WebSocket 订阅所有热门市场
ws.subscribe(hot_market_tokens)

@ws.on_message
def handle_trade(trade):
    if trade['usdcSize'] > 10000:
        # 立即查询钱包历史
        activity = get_activity(trade['address'])
        analyze_wallet(activity)
```

#### 策略 3: 定期全局扫描
```python
# 每小时运行
def scan_new_wallets():
    # 获取所有活跃市场
    markets = get_markets(active=True, order='volume')
    
    for market in markets[:50]:  # 扫描前50热门市场
        holders = get_holders(market.condition_id, limit=20)
        
        for holder in holders:
            # 检查是否是新钱包
            if not in_database(holder.address):
                activity = get_activity(holder.address)
                score = calculate_radar_score(activity)
                
                if score > 50:
                    add_to_watchlist(holder, score)
```

---

## 五、API 速率限制

### 5.1 官方限制
- **Gamma API**: 无严格限制,建议每秒 < 10 请求
- **CLOB API**: 
  - 公开端点: ~100 请求/分钟
  - 认证端点: ~1000 请求/小时
- **Data API**: ~100 请求/分钟
- **WebSocket**: 连接数无限制,建议合理使用

### 5.2 优化建议
1. **批量查询**: 使用逗号分隔的参数一次查询多个
2. **缓存**: 市场信息缓存 5-10 分钟
3. **增量更新**: 使用 `start`/`end` 时间戳只获取新数据
4. **WebSocket 优先**: 实时数据用 WS,历史数据用 REST

---

## 六、SDK 和工具库

### 6.1 官方客户端

#### Python
```bash
pip install py-clob-client
```

```python
from py_clob_client.client import ClobClient

# 只读客户端(无需认证)
client = ClobClient("https://clob.polymarket.com")

# 获取市场
markets = client.get_simplified_markets()

# 获取订单簿
book = client.get_order_book(token_id)

# 获取价格
price = client.get_price(token_id, side="BUY")
```

#### TypeScript
```bash
npm install @polymarket/clob-client
```

```typescript
import { ClobClient } from "@polymarket/clob-client";

const client = new ClobClient(
  "https://clob.polymarket.com",
  137  // Polygon chain ID
);

// 获取市场
const markets = await client.getMarkets();

// 获取订单簿
const book = await client.getOrderBook(tokenId);
```

### 6.2 社区工具

- **polymarket-apis** (Python): 统一的 Pydantic 封装,包含所有 API
  ```bash
  pip install polymarket-apis
  ```

---

## 七、完整实现示例

### 7.1 获取钱包完整档案

```python
import requests
from datetime import datetime

def get_wallet_profile(address):
    """获取钱包完整信息"""
    
    # 1. 获取所有交易活动
    activity_url = "https://data-api.polymarket.com/activity"
    params = {
        "user": address,
        "sortBy": "TIMESTAMP",
        "sortDirection": "ASC",  # 从最早开始
        "limit": 1000
    }
    activity = requests.get(activity_url, params=params).json()
    
    if not activity:
        return None
    
    # 2. 计算特征
    trades = [a for a in activity if a['type'] == 'TRADE']
    
    wallet_age_hours = (
        datetime.now().timestamp() - trades[0]['timestamp']
    ) / 3600
    
    first_trade_delay_hours = (
        trades[0]['timestamp'] - trades[0]['timestamp']  # 需要链上数据获取真实创建时间
    ) / 3600
    
    unique_markets = len(set(t['conditionId'] for t in trades))
    
    total_volume = sum(t['usdcSize'] for t in trades)
    avg_trade_size = total_volume / len(trades)
    max_trade_size = max(t['usdcSize'] for t in trades)
    
    buy_trades = [t for t in trades if t['side'] == 'BUY']
    sell_trades = [t for t in trades if t['side'] == 'SELL']
    
    # 3. 获取当前持仓
    positions_url = "https://data-api.polymarket.com/positions"
    positions = requests.get(
        positions_url, 
        params={"user": address}
    ).json()
    
    winning_positions = [p for p in positions if p['percentPnl'] > 0]
    win_rate = len(winning_positions) / len(positions) if positions else 0
    
    # 4. 计算 Radar 评分
    score = calculate_radar_score({
        'wallet_age_hours': wallet_age_hours,
        'first_trade_delay_hours': first_trade_delay_hours,
        'unique_markets': unique_markets,
        'avg_trade_size': avg_trade_size,
        'max_trade_size': max_trade_size,
        'win_rate': win_rate,
        'total_trades': len(trades)
    })
    
    return {
        'address': address,
        'wallet_age_hours': wallet_age_hours,
        'unique_markets': unique_markets,
        'total_trades': len(trades),
        'total_volume': total_volume,
        'avg_trade_size': avg_trade_size,
        'max_trade_size': max_trade_size,
        'win_rate': win_rate,
        'radar_score': score,
        'current_positions': positions,
        'recent_trades': trades[-10:]  # 最近10笔
    }

def calculate_radar_score(features):
    """计算 Radar 评分 (0-100)"""
    score = 0
    
    # 钱包新鲜度 (25%)
    if features['wallet_age_hours'] < 24:
        score += 25
    elif features['wallet_age_hours'] < 168:  # 1周
        score += 15
    else:
        score += 5
    
    # 市场专注度 (20%)
    if features['unique_markets'] <= 3:
        score += 20
    elif features['unique_markets'] <= 5:
        score += 10
    
    # 交易规模 (15%)
    if features['max_trade_size'] > 50000:
        score += 15
    elif features['max_trade_size'] > 10000:
        score += 10
    elif features['max_trade_size'] > 5000:
        score += 5
    
    # 胜率 (20%)
    if features['win_rate'] > 0.8:
        score += 20
    elif features['win_rate'] > 0.6:
        score += 10
    
    # wc/tx (15%)
    if features['first_trade_delay_hours'] < 1:
        score += 15
    elif features['first_trade_delay_hours'] < 12:
        score += 8
    
    # 其他 (5%)
    if features['total_trades'] < 10:
        score += 5
    
    return min(score, 100)
```

### 7.2 实时监控 WebSocket

```python
import websockets
import json
import asyncio

async def monitor_markets():
    """监控热门市场实时交易"""
    
    uri = "wss://ws-subscriptions-clob.polymarket.com/ws/market"
    
    # 获取热门市场的 token IDs
    markets = get_hot_markets()  # 你的函数
    token_ids = [m['tokens'][0]['token_id'] for m in markets]
    
    async with websockets.connect(uri) as ws:
        # 订阅市场
        subscribe_msg = {
            "auth": {},
            "markets": token_ids
        }
        await ws.send(json.dumps(subscribe_msg))
        
        print("开始监控...")
        
        async for message in ws:
            data = json.loads(message)
            
            if data.get('event_type') == 'last_trade_price':
                # 检测大额交易
                if data.get('size', 0) > 10000:
                    print(f"发现大额交易: {data}")
                    
                    # 获取交易者地址(需要从 CLOB API 获取)
                    # 然后分析钱包
                    asyncio.create_task(
                        analyze_wallet_async(data['address'])
                    )

asyncio.run(monitor_markets())
```

---

## 八、开发建议

### 8.1 MVP 实现优先级

**第一阶段** (核心功能):
1. ✅ 使用 Data API 追踪钱包活动
2. ✅ 实现 Radar 评分算法
3. ✅ 建立数据库存储钱包档案
4. ✅ 基础 Telegram Bot 推送

**第二阶段** (增强):
1. WebSocket 实时监控
2. 批量扫描热门市场
3. 历史数据回测
4. Web Dashboard

**第三阶段** (高级):
1. 机器学习优化评分
2. 集群检测
3. 预测模型

### 8.2 技术栈推荐

- **后端**: Python (FastAPI) + PostgreSQL + Redis
- **任务队列**: Celery + Redis
- **监控**: WebSocket 客户端
- **前端**: React + TailwindCSS
- **部署**: Docker + AWS/GCP

### 8.3 成本估算

- **API 调用**: 免费(公开端点)
- **服务器**: $50-100/月(VPS)
- **数据库**: $20-50/月
- **域名**: $10/年
- **总计**: ~$100/月 (MVP阶段)

---

## 九、法律和合规

### 9.1 注意事项
- ⚠️ 所有数据来自公开 API,完全合法
- ⚠️ 不要称为"内幕交易",使用"疑似聪明钱"
- ⚠️ 添加免责声明
- ⚠️ 不提供投资建议

### 9.2 Polymarket 使用条款
- ✅ 允许使用公开 API
- ✅ 允许构建第三方工具
- ❌ 不得滥用或 DDoS
- ❌ 遵守速率限制

---

## 十、资源链接

- **官方文档**: https://docs.polymarket.com
- **API 状态**: https://status.polymarket.com
- **Discord 社区**: https://discord.gg/polymarket
- **GitHub 示例**: https://github.com/Polymarket
- **Gamma API Explorer**: https://gamma-api.polymarket.com

---

**总结**: Polymarket 的 API 非常完善且开放,完全支持我们构建智能钱包追踪系统。核心是利用 Data API 的 `/activity` 端点获取钱包交易历史,然后通过多维度分析计算 Radar 评分。MVP 版本可以纯依赖 REST API,后续再加入 WebSocket 实时监控。