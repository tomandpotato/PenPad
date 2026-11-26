#!/bin/bash
cd "H:/编程区/tablet-pad" || exit 1
for i in 1 2 3; do
  adb exec-out screencap -p > "_tab_$i.png" 2>/dev/null &
  sleep 0.35
  powershell -NoProfile -ExecutionPolicy Bypass -File "H:/编程区/tablet-pad/_grab2.ps1" | sed "s/^/round$i /"
  wait
  cp "_tab_$i.png" "$TEMP/_tab_$i.png" 2>/dev/null
  sleep 0.4
done
ls -l "_tab_1.png" "_tab_2.png" "_tab_3.png"
