#!/usr/bin/env bash
# 一键编排：拉小米手环数据 → 生成本地 dashboard
# 体脂秤同步交给 SmartScaleConnect（见 README）。
set -e

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# 加载 .env（如有）
if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

DATA_DIR="${DATA_DIR:-./data}"
OUT_DIR="${OUT_DIR:-./out}"
WEIGHT_CSV="${WEIGHT_CSV:-$DATA_DIR/weight_data.csv}"

mkdir -p "$DATA_DIR" "$OUT_DIR"

echo "=== Quant Self Tracker ==="
echo "  data dir: $DATA_DIR"
echo "  out dir:  $OUT_DIR"

# [1/3] 体重 CSV 检查
echo ""
echo "[1/3] 检查体重数据"
if [ -f "$WEIGHT_CSV" ]; then
  TODAY=$(date +%Y-%m-%d)
  if tail -5 "$WEIGHT_CSV" 2>/dev/null | grep -q "^$TODAY"; then
    echo "  ✅ 今日体重已写入 $WEIGHT_CSV"
  else
    echo "  ⚠️  今日体重缺失。请运行 SmartScaleConnect 同步秤数据，或手动追加一行到 $WEIGHT_CSV"
    echo "      （详见 README → 体脂秤数据章节）"
  fi
else
  echo "  ⚠️  $WEIGHT_CSV 不存在。先用 SmartScaleConnect 生成它，或拷贝一份示例"
fi

# [2/3] 拉手环数据
echo ""
echo "[2/3] 同步小米手环数据"
python3 scripts/sync_mi_fitness.py \
  --output-dir "$DATA_DIR" \
  --keys steps,sleep,heart_rate \
  --days 180

# [3/3] 生成图表 + dashboard
echo ""
echo "[3/3] 生成图表与 dashboard"
python3 scripts/generate_charts.py \
  --weight-csv "$WEIGHT_CSV" \
  --sleep-json "$DATA_DIR/mi_sleep.json" \
  --steps-json "$DATA_DIR/mi_steps.json" \
  --out-dir "$OUT_DIR"

echo ""
echo "=== Done ==="
echo "  Dashboard: file://$REPO_ROOT/$OUT_DIR/dashboard.html"
