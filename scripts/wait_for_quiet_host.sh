#!/usr/bin/env bash
# 所有覆蓋率實驗的共用前置：等主機安靜下來再開跑。
#
# 為什麼需要：gadael（以及其他 DOM 較肥的 AUT）在 VSCode 同時開著時會撞上
# memory guard 或直接被 OOM 殺掉 —— 實測 15GB 機器上 VSCode 開著只剩 2-3GB
# available，而 MEMORY_GUARD_TREE_RSS_MB 預設 7000。跑到一半被殺會浪費整輪，
# 而且結果不可用。
#
#   source scripts/wait_for_quiet_host.sh   # 取得函式
#   wait_for_quiet_host                     # 阻塞直到可以開跑
#
# 環境變數：
#   SKIP_HOST_QUIET_WAIT=1   跳過等待（前景手動跑時用）
#   MIN_FREE_GB=4            要求的最低 available 記憶體（GB）
#   QUIET_CONFIRM_ROUNDS=3   連續幾輪偵測不到 VSCode 才算真的關了

vscode_running() {
    local p
    for p in $(pgrep -u "$USER" code 2>/dev/null); do
        readlink -f "/proc/$p/exe" 2>/dev/null | grep -qE "^/(snap/code|usr/share/code|opt/visual-studio-code)" && return 0
    done
    return 1
}

agent_running() {
    pgrep -u "$USER" -f "agent_launcher.py" >/dev/null 2>&1
}

free_gb() {
    free -g | awk '/^Mem:/ {print $NF}'
}

wait_for_quiet_host() {
    if [ "${SKIP_HOST_QUIET_WAIT:-0}" = "1" ]; then
        echo "[QuietHost] SKIP_HOST_QUIET_WAIT=1 — 不等待"
        return 0
    fi
    local min_free="${MIN_FREE_GB:-4}"
    local need="${QUIET_CONFIRM_ROUNDS:-3}"
    local gone=0

    echo "[QuietHost] 等待 VSCode 關閉（需連續 ${need} 次確認）… $(date -Is)"
    while [ "$gone" -lt "$need" ]; do
        if vscode_running; then gone=0; else gone=$((gone + 1)); fi
        sleep 15
    done
    echo "[QuietHost] VSCode 已關閉 $(date -Is)"

    # 別和另一輪實驗互踩
    while agent_running; do
        echo "[QuietHost] 另一個 agent_launcher 仍在跑，等待…"
        sleep 30
    done

    # 記憶體回收需要一點時間
    local waited=0
    while [ "$(free_gb)" -lt "$min_free" ] && [ "$waited" -lt 300 ]; do
        echo "[QuietHost] available=$(free_gb)GB < ${min_free}GB，等待回收…"
        sleep 15
        waited=$((waited + 15))
    done
    echo "[QuietHost] 開跑：available=$(free_gb)GB $(date -Is)"
}
