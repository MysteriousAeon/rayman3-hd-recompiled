#!/bin/sh
# Rayman 3 HD Recompiled, private test build for Macs with an Apple processor: finds the game's files, applies settings.txt, starts the game.
# Everything it keeps is in one folder: ~/Library/Application Support/Rayman3HD-test
here=$(cd "$(dirname "$0")" && pwd)
home="$HOME/Library/Application Support/Rayman3HD-test"
xex=@XEX@
mkdir -p "$home/logs" "$home/user" "$home/cache" || exit 1

say() {
  echo "$1" >&2
  osascript -e 'on run a' -e 'display alert "Rayman 3 HD" message (item 1 of a)' -e 'end run' -- "$1" >/dev/null 2>&1
}
is_game() {   # the translated code belongs to exactly this file
  [ -f "$1/Default.xex" ] && [ "$(shasum -a 256 "$1/Default.xex" | cut -c1-64)" = "$xex" ]
}

[ "$(uname -m)" = arm64 ] || { say "This test build needs a Mac with an Apple processor."; exit 1; }
[ -f "$home/settings.txt" ] || cp "$here/../Resources/settings.txt" "$home/settings.txt" || exit 1

game=$(head -n 1 "$home/game.txt" 2>/dev/null)
if [ -z "$game" ] || ! is_game "$game"; then
  game=$(osascript -e 'POSIX path of (choose folder with prompt "Choose the folder with your extracted game files (it holds Default.xex).")' 2>/dev/null) || exit 0
  game=${game%/}
  is_game "$game" || { say "This folder does not hold the Default.xex this build was made for: $game"; exit 1; }
  printf '%s\n' "$game" > "$home/game.txt"
fi

log="$home/logs/$(date +%Y%m%d-%H%M%S)-$$"
mkdir -p "$log" || exit 1
{ sw_vers; uname -mr; sysctl machdep.cpu.brand_string hw.memsize hw.pagesize; system_profiler -detailLevel mini SPDisplaysDataType; } > "$log/mac.txt" 2>&1

export R3HD_PLAY=1   # as tools/play.ps1: no test pictures, no line for every movement of a stick
set -- --game_data_root="$game" --user_data_root="$home/user" --cache_root="$home/cache" --log_file="$log/runtime.log" "$@"
while IFS= read -r line || [ -n "$line" ]; do
  case $line in
    --*=*) set -- "$@" "$line" ;;
    R3HD_*=*|SDL_*=*|MVK_*=*) export "$line" ;;
    ''|'#'*) ;;
    *) echo "settings.txt: not understood: $line" >> "$log/mac.txt" ;;
  esac
done < "$home/settings.txt"
printf '%s\n' "$@" > "$log/options.txt"

cd "$log" || exit 1
"$here/r3hd" "$@" > "$log/output.txt" 2>&1
code=$?
echo "exit $code" >> "$log/mac.txt"
[ $code -eq 0 ] || say "The game ended with a fault ($code). What it wrote is in: $log"
exit $code
