#!/bin/bash
# boot_arm64.sh GAME_DIR LIB_DIR GAMEDATA OUT SECONDS [GAME ARGUMENTS] : start the ARM64 game under qemu-user in the cross image, without
# a screen, sound or controller: container-local Xvfb, Mesa's software Vulkan (ARM64 as well), a null sound device.
# The profile is Vanilla unless the caller sets the HD+ variables (R3HD_SKY_CLEAR=background and the others).
# It shows whether the game starts and how far it gets. It says nothing about speed or about a real ARM device.
set -u
game=$1 lib=$2 data=$3 out=$4 seconds=$5 every=${EVERY:-30}; shift 5
mkdir -p "$out" /tmp/home/user /tmp/home/cache; rm -f "$out"/boot.log "$out"/stdout.log "$out"/screen*.xwd
export HOME=/tmp/home XDG_CONFIG_HOME=/tmp/home/.config XDG_DATA_HOME=/tmp/home/.local/share LD_LIBRARY_PATH=$lib
printf 'pcm.!default { type null }\nctl.!default { type null }\n' > /tmp/home/.asoundrc
export VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json SDL_VIDEODRIVER=x11 SDL_VIDEO_DRIVER=x11 SDL_AUDIO_DRIVER=alsa
# The window may show itself: the only screen is Xvfb's, whose picture is kept every EVERY (30) seconds
# as OUT/screen-SECONDS.xwd (xwd2png.py).
unset R3HD_NONINTRUSIVE; export R3HD_M23_HAPTICS=suppressed  # any value of the first one, 0 too, hides the window
mkdir -p /tmp/fb
Xvfb :99 -screen 0 640x360x24 -nolisten tcp -fbdir /tmp/fb > /tmp/xvfb.log 2>&1 & xvfb=$!
trap 'kill $xvfb 2>/dev/null' EXIT
sleep 1; export DISPLAY=:99
(t=0; while [ $((t + every)) -lt "$seconds" ]; do sleep $every; t=$((t + every)); cp /tmp/fb/Xvfb_screen0 "$out/screen-$t.xwd"; done) &
timeout -s TERM -k 10 "$seconds" ${QEMU-/opt/qemu/qemu-aarch64} ${PRELOAD:+-E LD_PRELOAD=$PRELOAD} "$game/r3hd" --game_data_root="$data" --user_data_root=/tmp/home/user \
  --cache_root=/tmp/home/cache --gpu_plugin=xenos --license_mask=1 --resolution_scale=1 --window_width=640 --window_height=360 \
  --log_level=info --log_flush_interval=1 --log_file="$out/boot.log" "$@" > "$out/stdout.log" 2>&1
echo "BOOT rc=$? log lines=$(wc -l < "$out/boot.log" 2>/dev/null)"
