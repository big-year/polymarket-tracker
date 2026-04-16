# Polymarket 智能钱包追踪系统

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置环境变量

复制 `.env.example` 为 `.env` 并填写配置：

```bash
cp .env.example .env
```

需要配置的关键项：

- `DATABASE_URL` - PostgreSQL 连接字符串
- `REDIS_URL` - Redis 连接字符串
- `TELEGRAM_BOT_TOKEN` - 从 @BotFather 获取的 Bot Token

### 3. 初始化数据库

确保 PostgreSQL 已运行，然后执行：

```bash
python scripts/init_db.py
```

### 4. 测试 API 连接

在启动 Bot 前，建议先测试 API 连接：

```bash
python scripts/test_api.py
```

这个脚本不需要数据库，可以直接测试 Polymarket API 和评分算法。

### 5. 启动 Bot

```bash
python run_bot.py
```

## 项目结构

```
├── config/                 # 配置模块
│   └── settings.py        # 应用配置
├── src/
│   ├── api/               # Polymarket API 客户端
│   │   ├── models.py      # 数据模型
│   │   └── polymarket_client.py  # API 调用封装
│   ├── bot/               # Telegram Bot
│   │   ├── handlers.py    # 命令处理器
│   │   └── telegram_bot.py # Bot 主程序
│   ├── core/              # 核心算法
│   │   └── radar_scorer.py # Radar 评分算法
│   ├── db/                # 数据库
│   │   ├── models.py      # ORM 模型
│   │   ├── database.py    # 数据库连接
│   │   └── cache.py       # Redis 缓存
│   ├── services/          # 业务服务
│   │   ├── wallet_analyzer.py  # 钱包分析
│   │   ├── scanner.py     # 市场扫描器
│   │   └── alert_service.py    # 预警服务
│   └── utils/             # 工具模块
│       └── logger.py      # 日志
├── scripts/               # 脚本
│   ├── init_db.py        # 初始化数据库
│   └── test_api.py       # API 测试
├── requirements.txt       # Python 依赖
├── run_bot.py            # 启动入口
└── .env.example          # 环境变量示例
```

## Bot 命令

### 基础命令
- `/start` - 启动 Bot，注册账户
- `/help` - 显示帮助信息
- `/status` - 查看系统状态

### 监控命令
- `/alerts` - 查看最近24小时预警
- `/alerts1` - 只看一级预警
- `/alerts2` - 只看二级预警
- `/top` - 查看高分可疑钱包 TOP 20
- `/scan` - 手动触发市场扫描

### 查询命令
- `/wallet <地址>` - 查询钱包详情

### 订阅命令
- `/follow <地址>` - 关注钱包
- `/unfollow <地址>` - 取消关注
- `/following` - 查看关注列表

### 设置命令
- `/settings` - 预警设置

## Radar 评分算法

评分维度（总分100分）：

| 维度 | 权重 | 说明 |
|------|------|------|
| 钱包新鲜度 | 25% | 越新的钱包得分越高 |
| 市场专注度 | 20% | 参与市场越少得分越高 |
| 胜率 | 20% | 胜率越高得分越高 |
| 交易规模 | 15% | 大额交易得分更高 |
| wc/tx 比率 | 15% | 首次交易延迟越短得分越高 |
| 其他因素 | 5% | 综合其他特征 |

### 预警级别

- 🚨 **一级预警** (≥80分)：高度可疑，可能有内幕信息
- ⚠️ **二级预警** (60-79分)：中度可疑，值得关注
- 📢 **三级预警** (50-59分)：略有可疑，观察中

### 钱包标签

- 🔥 超新钱包 (<24小时)
- 🎯 狙击手 (参与市场≤3个)
- 🐋 大户 (单笔>$10k)
- 💎 巨鲸 (单笔>$50k)
- 🏆 高胜率 (>70%)
- ⚡ 闪电交易 (快速行动)
- 🔮 先知 (多次提前布局获利)

## 环境要求

- Python 3.10+
- PostgreSQL 13+
- Redis 6+

## 注意事项

1. 本工具仅供参考，不构成投资建议
2. 所有数据来自 Polymarket 公开 API
3. "可疑钱包" 仅表示符合特定特征，不代表确定的内幕交易
