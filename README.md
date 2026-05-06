# Quant Self Tracker — 用 AI 给自己做每日健康日报

> 把小米手环 + 体脂秤的数据自动同步、清洗、可视化，生成本地 dashboard。一条 cron 每天自动跑。

![weight trend](images/weight_trend.png)

## 这是什么

3 年前我 90 kg，2025 年初冲到峰值 98.8 kg，再过 14 个月（442 天）回落到 85.8 kg。

我用这套工具每天看清楚自己的体重 / 体脂 / 步数 / 睡眠。它做这几件事：

- 反向工程小米健康 API，无 SDK 直拉**步数 / 睡眠 / 心率 / 血氧**
- 从小米体脂秤拉**体重 / BMI / 体脂率 / 肌肉量 / 内脏脂肪**等 14 项
- 清洗异常值（睡眠 0 心率、夜间小睡片段等）
- 生成 3 张 PNG 趋势图 + 一份 HTML dashboard
- `cron` 一条命令每天自动跑

数据全在本地，没有任何云端依赖。

## 示例输出

| 体重趋势 | 睡眠结构 | 步数热力图 |
| :---: | :---: | :---: |
| ![](images/weight_trend.png) | ![](images/sleep_pattern.png) | ![](images/steps_calendar.png) |

`stats.example.json` 里有一份脱敏后的示例统计数据。

## 架构

```mermaid
flowchart LR
    A[小米体脂秤] -- BLE --> B[SmartScaleConnect]
    B -- CSV --> D[data/weight_data.csv]
    C[小米手环] -- 同步 --> X[小米健康 App]
    X -- HTTPS --> S[hlth.io.mi.com API]
    S -- RC4+SHA1 解密 --> E[sync_mi_fitness.py]
    E -- JSON --> D2[data/mi_*.json]
    D --> F[generate_charts.py]
    D2 --> F
    F --> G1[images/*.png]
    F --> G2[dashboard.html]
    F --> G3[stats.json]
```

## Quick Start

```bash
# 1. clone & install
git clone https://github.com/SoIomon/quant-self-tracker
cd quant-self-tracker
pip install -r requirements.txt

# 2. 配置凭据
cp .env.example .env
# 编辑 .env，填入你的小米账号密码

# 3. 跑！
bash scripts/update_dashboard.sh
open out/dashboard.html
```

第一次跑会触发小米账号登录，token 缓存到 `~/.mi_fitness_token.json`，30 天有效。

## 数据来源

### 小米手环（步数 / 睡眠 / 心率）

`scripts/sync_mi_fitness.py` 直接走小米健康 App 的私有 API（`hlth.io.mi.com`）：

1. `serviceLogin` → `serviceLoginAuth2` → 跟随重定向收 cookie
2. 每次请求生成 nonce → SHA256(ssecurity + nonce) 派生 RC4 密钥
3. RC4 加密 payload，SHA1 + Base64 签名
4. 服务端返回也是 RC4 密文，解开就是 JSON

**为什么不用 SDK？** 小米官方没开放 API，第三方 Zepp Life 接入也已经下线。这是目前能拿到原始分钟级数据的唯一办法。

如果遇到验证码（API code 87001），脚本里有手动注入 token 的说明。

### 体脂秤（体重 / 体脂 / BMI / 肌肉量）

体脂秤数据走蓝牙 BLE，依赖上游开源项目 [@AlexxIT/SmartScaleConnect](https://github.com/AlexxIT/SmartScaleConnect) 抓秤的广播包并落到 CSV。

CSV 格式（`data/weight_data.csv`）：

```csv
Date,Weight,BMI,BodyFat,BodyWater,BoneMass,MetabolicAge,MuscleMass,...
2025-02-18 08:33:30,98.80,33.80,31.80,49.10,3.70,26,63.70,...
```

只要有同名 CSV，本仓库的 `generate_charts.py` 就能直接画图。如果你不想用蓝牙秤，可以**手动维护这个 CSV**（甚至每天在手机上读完体脂秤，用 Apple 快捷指令追加一行也行）。

## 自动化

加一条 cron，每天早上 9 点跑：

```cron
0 9 * * * cd ~/quant-self-tracker && bash scripts/update_dashboard.sh >> cron.log 2>&1
```

## 文件说明

```
quant-self-tracker/
├── README.md                 # 本文
├── .env.example              # 配置模板
├── requirements.txt          # 依赖
├── scripts/
│   ├── sync_mi_fitness.py    # 小米健康 API 拉数据
│   ├── generate_charts.py    # 清洗 + 出图 + dashboard
│   └── update_dashboard.sh   # 一键编排
├── images/                   # 示例图（来自 stats.example.json）
├── stats.example.json        # 脱敏示例数据
└── SKILL.md                  # 给 Claude Code 用户的 skill 描述
```

## FAQ

**Q：登录提示验证码 / API code 87001？**
小米对异地登录会拦截。打开 https://account.xiaomi.com 在浏览器登录一次（选 miothealth 服务），然后从 DevTools Network 抓 `Cookie` 和 `ssecurity`，按 `sync_mi_fitness.py` 顶部注释手动写一份 token 文件。一次以后 30 天有效。

**Q：能不能不用蓝牙秤？**
能。`generate_charts.py` 只读 CSV，自己每天加一行数字也行。

**Q：数据会上传到哪里？**
不上传任何地方。脚本只在你机器本地把数据从小米 API 拉下来落盘。你不 push，没人看得到。

**Q：会不会被封号？**
本工具用的是小米自己的健康 App 走的接口，频率也很低（默认每天一次拉 180 天），目前没遇到风控。但仍属灰色地带，你自己评估。

## 致谢

- 体脂秤蓝牙同步：[@AlexxIT/SmartScaleConnect](https://github.com/AlexxIT/SmartScaleConnect)
- 小米健康 API 反向工程参考了社区多份逆向笔记，签名算法与 RC4 实现已重新独立实现

## License

MIT
