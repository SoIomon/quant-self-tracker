---
name: quant-self-tracker
description: 自动同步小米手环 + 体脂秤数据，清洗、统计、生成本地 dashboard（PNG + HTML）。Use when 用户想做个人健康量化、减肥跟踪、量化自我，或者想把分散在各种 App 里的健康数据落到本地。
---

# Quant Self Tracker Skill

把小米手环 + 体脂秤的数据自动拉下来、清洗掉异常值、画成趋势图。所有数据本地，无云依赖。

## 使用前提

仓库根目录下有：
- `scripts/sync_mi_fitness.py` — 拉小米手环 API
- `scripts/generate_charts.py` — 清洗 + 出图
- `scripts/update_dashboard.sh` — 一键编排
- `.env`（从 `.env.example` 复制）— 包含 `MI_USERNAME` / `MI_PASSWORD`

## 触发场景

- "帮我同步今天的健康数据"
- "更新 dashboard"
- "看看最近 30 天体重趋势"
- "我想做个减肥日报"
- "拉一下手环数据"

## 操作流程

1. 确认仓库已 clone、依赖已装：`pip install -r requirements.txt`
2. 检查 `.env` 是否存在；缺则提示用户从 `.env.example` 复制并填账号密码
3. 执行 `bash scripts/update_dashboard.sh`
4. 用浏览器打开 `out/dashboard.html`，或把 `out/images/*.png` 给用户看

## 常见问题处理

- **API code 87001 / 验证码拦截**：让用户按 `scripts/sync_mi_fitness.py` 顶部注释手动注入 token 一次
- **体脂秤 CSV 缺失**：先让用户跑 [SmartScaleConnect](https://github.com/AlexxIT/SmartScaleConnect)，或手动在 `data/weight_data.csv` 加一行
- **图里中文是方框**：系统缺中文字体，建议安装 FandolHei 或 PingFang，或忽略（数字仍正确）

## 配置项（环境变量）

| 变量 | 说明 | 默认 |
|------|------|------|
| `MI_USERNAME` | 小米账号 | 必填 |
| `MI_PASSWORD` | 小米密码 | 必填 |
| `MI_TOKEN_PATH` | token 缓存路径 | `~/.mi_fitness_token.json` |
| `DATA_DIR` | 原始数据目录 | `./data` |
| `OUT_DIR` | dashboard 输出目录 | `./out` |
| `WEIGHT_CSV` | 体脂秤 CSV | `$DATA_DIR/weight_data.csv` |

## 注意

- token 文件含 cookie，权限自动设为 600，不要 commit
- `data/`、`out/`、`.env` 已在 `.gitignore` 中
- 默认拉 180 天数据，要全量改 `--days 0`
