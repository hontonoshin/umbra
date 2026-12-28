#!/usr/bin/env bash
# Open a paper in Umbra, compile it and take pictures of the screen.   mac/try.sh PROGRAM...
mkdir -p pictures; rm -rf ~/paper; cp -r templates/article ~/paper
"$@" > pictures/errors1.txt 2>&1 & p=$!
sleep 12; screencapture -x pictures/1-start.png; kill $p; sleep 1
"$@" ~/paper/main.tex > pictures/errors2.txt 2>&1 & p=$!
sleep 10; screencapture -x pictures/2-paper.png
osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $p) to true"
osascript -e 'tell application "System Events" to keystroke "s" using command down'
sleep 20; screencapture -x pictures/3-compiled.png
osascript -e 'tell application "System Events" to key code 100'
sleep 2; screencapture -x pictures/4-letters.png
kill -0 $p && echo "still running"; kill $p
ls ~/paper; head -30 pictures/errors*.txt
test -f ~/paper/main.pdf
