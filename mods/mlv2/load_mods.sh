#!/bin/sh
BB=/bin/busybox
$BB mkdir -p /tmp_bt/mlv2 /tmp_bt/mods /tmp_bt/sd

{
    echo "=== mlv2 gui_launch ==="
    if [ -f /log/mlv2/core.bin ]; then
        $BB cp -f /log/mlv2/core.bin /tmp_bt/mlv2/core.bin
    fi

    # 1. Try existing mounted SD paths first (if already mounted by Linux)
    COPIED=0
    for d in /mnt/mmca1/mods /media/mmca1/mods /mnt/sd/mods; do
        if [ -d "$d" ]; then
            for m in "$d"/*.mod; do
                if [ -e "$m" ]; then
                    $BB cp -f "$m" /tmp_bt/mods/
                    COPIED=$((COPIED + 1))
                fi
            done
        fi
    done

    # 2. Otherwise transiently mount SD card read-only via mmca1 / mmca10p1 / 250:11
    if [ "$COPIED" -eq 0 ]; then
        BLK=""
        CLEAN_BLK=0
        if [ -b /dev/mmca1 ]; then
            BLK=/dev/mmca1
        elif [ -b /dev/mmca10p1 ]; then
            BLK=/dev/mmca10p1
        else
            MAJ=250
            MIN=11
            if [ -r /sys/block/mmca10p1/dev ]; then
                IFS=: read -r M_READ N_READ < /sys/block/mmca10p1/dev || true
                if [ -n "$M_READ" ] && [ -n "$N_READ" ]; then
                    MAJ=$M_READ
                    MIN=$N_READ
                fi
            fi
            $BB rm -f /tmp_bt/sd_blk
            if $BB mknod /tmp_bt/sd_blk b "$MAJ" "$MIN" 2>/dev/null; then
                BLK=/tmp_bt/sd_blk
                CLEAN_BLK=1
            fi
        fi

        if [ -n "$BLK" ]; then
            MOUNTED=0
            if $BB mount -t vfat -o ro "$BLK" /tmp_bt/sd 2>/dev/null || $BB mount -o ro "$BLK" /tmp_bt/sd 2>/dev/null; then
                MOUNTED=1
                echo "sd_mount=ok blk=$BLK"
            else
                echo "sd_mount=fail blk=$BLK"
            fi

            if [ "$MOUNTED" -eq 1 ]; then
                SD_DIR=""
                if [ -d /tmp_bt/sd/mods ]; then
                    SD_DIR=/tmp_bt/sd/mods
                elif [ -d /tmp_bt/sd/MODS ]; then
                    SD_DIR=/tmp_bt/sd/MODS
                fi
                if [ -n "$SD_DIR" ]; then
                    for m in "$SD_DIR"/*.mod "$SD_DIR"/*.MOD; do
                        if [ -e "$m" ]; then
                            b=$($BB basename "$m")
                            if [ ! -e "/tmp_bt/mods/$b" ]; then
                                $BB cp -f "$m" /tmp_bt/mods/
                                COPIED=$((COPIED + 1))
                            fi
                        fi
                    done
                fi
                $BB umount /tmp_bt/sd 2>/dev/null || true
            fi
        else
            echo "sd_mount=no_blk"
        fi

        if [ "$CLEAN_BLK" -eq 1 ]; then
            $BB rm -f /tmp_bt/sd_blk
        fi
    fi
    echo "sd_copied=$COPIED"

    # 3. Fallback: symlink any /log/mlv2/mods/*.mod not already staged from SD
    for m in /log/mlv2/mods/*.mod; do
        if [ -e "$m" ]; then
            b=$($BB basename "$m")
            if [ ! -e "/tmp_bt/mods/$b" ]; then
                $BB ln -s "$m" "/tmp_bt/mods/$b"
            fi
        fi
    done

    $BB sleep 1
    OUT=$(/log/mlv2/mlv2_guard check /log/mlv2/mlv2.req 2>&1 || true)
    echo "$OUT"
    case "$OUT" in
        *"STATE hooks=stock"*"shim=zero"*)
            /log/mlv2/mlv2_guard install /log/mlv2/mlv2.req 2>&1 || true
            /log/mlv2/mlv2_guard check /log/mlv2/mlv2.req 2>&1 || true
            ;;
    esac
    $BB ls -la /tmp_bt/mods 2>&1 || true
} > /tmp_bt/mlv2/gui_launch.log 2>&1
