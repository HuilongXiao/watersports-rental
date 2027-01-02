#!/bin/sh
# backup-from-cloud.sh —— NAS 主动从腾讯云拉取数据，做异地备份。
#
# 纯拉取：不在云端执行任何写操作，云端不新增端口，也不反向连接 NAS。
# 运行位置：家里的 NAS（通用 Linux，群晖/威联通同样适用）。
# 建议频率：每周一次（群晖用「任务计划」；Linux 用 cron）。
# 配置可用环境变量覆盖，例如：
#   CLOUD_HOST=1.2.3.4 LOCAL_BASE=/mnt/backup ./backup-from-cloud.sh

set -eu

# ---------- 配置 ----------
CLOUD_HOST="${CLOUD_HOST:-43.142.118.240}"                          # 云服务器地址
CLOUD_USER="${CLOUD_USER:-ubuntu}"                                  # SSH 用户
CLOUD_BASE="${CLOUD_BASE:-/home/ubuntu/docker/watersports-rental}"  # 云端项目根目录
LOCAL_BASE="${LOCAL_BASE:-$HOME/backup/watersports-rental}"        # NAS 落地目录，按自己 NAS 的路径改（群晖示例：/volume2/homes/<用户名>/backup/watersports-rental）
SSH_KEY="${SSH_KEY:-$LOCAL_BASE/keys/id_ed25519}"                   # NAS 上的私钥（NAS → 云端专用）
KEEP_SNAPSHOTS="${KEEP_SNAPSHOTS:-8}"                               # 保留最近多少份数据库快照（每周一次约等于 2 个月）

DATA_DIR="$LOCAL_BASE/data"
BACKUP_DIR="$LOCAL_BASE/backups"
SNAPSHOT_DIR="$LOCAL_BASE/snapshots"
DB_FILE="rental_app.db"
RSYNC_SSH="ssh -i $SSH_KEY -o BatchMode=yes"

echo "==> 源：$CLOUD_USER@$CLOUD_HOST:$CLOUD_BASE"
echo "==> 目标：$LOCAL_BASE"

# ---------- 0. 前置检查 ----------
if [ ! -r "$SSH_KEY" ]; then
  echo "[失败] 读不到私钥：$SSH_KEY"
  echo "       请确认私钥存在并已 chmod 600 $SSH_KEY。"
  exit 1
fi

mkdir -p "$DATA_DIR" "$BACKUP_DIR" "$SNAPSHOT_DIR"

echo "==> [1/5] 测试 SSH 连接..."
if ! ssh -i "$SSH_KEY" -o BatchMode=yes -o ConnectTimeout=15 "$CLOUD_USER@$CLOUD_HOST" true; then
  echo "[失败] SSH 连不上 $CLOUD_HOST"
  echo "       请检查：公钥是否已加入服务器 ~/.ssh/authorized_keys、服务器 22 端口是否可达、本机网络是否正常。"
  exit 1
fi
echo "    SSH 正常。"

# ---------- 2. 拉取数据目录（含 SQLite 数据库、secrets、logs） ----------
# 用 -rtz 而不是 -a：云端部分目录属 root，NAS 上以普通用户运行无法保留属主/权限，
# 用 -a 会因 chown 失败而整体报错。
echo "==> [2/5] 拉取 data ..."
if ! rsync -rtz --partial -e "$RSYNC_SSH" \
    "$CLOUD_USER@$CLOUD_HOST:$CLOUD_BASE/data/" "$DATA_DIR/"; then
  echo "[失败] 拉取 data 失败。已下载部分因 --partial 保留，重跑本脚本可续传。"
  exit 1
fi

# ---------- 3. 拉取备份目录 ----------
echo "==> [3/5] 拉取 backups ..."
if ! rsync -rtz --partial -e "$RSYNC_SSH" \
    "$CLOUD_USER@$CLOUD_HOST:$CLOUD_BASE/backups/" "$BACKUP_DIR/"; then
  echo "[失败] 拉取 backups 失败，可直接重跑本脚本。"
  exit 1
fi

# ---------- 4. 数据库带日期快照 ----------
TODAY="$(date +%Y%m%d)"
if [ -f "$DATA_DIR/$DB_FILE" ]; then
  cp -p "$DATA_DIR/$DB_FILE" "$SNAPSHOT_DIR/rental_app-$TODAY.db"
  echo "==> 已生成快照 snapshots/rental_app-$TODAY.db"
else
  echo "[警告] 没找到 $DATA_DIR/$DB_FILE，跳过快照；请确认 CLOUD_BASE 是否写错。"
fi

# 只保留最近 KEEP_SNAPSHOTS 份，更早的删除（目录为空时不报错）
ls -1t "$SNAPSHOT_DIR"/*.db 2>/dev/null | tail -n +"$((KEEP_SNAPSHOTS + 1))" | xargs rm -f
echo "==> 快照已保留最近 $KEEP_SNAPSHOTS 份。"

# ---------- 完成 ----------
echo "==> 拉取完成，本次备份大小："
du -sh "$LOCAL_BASE"
