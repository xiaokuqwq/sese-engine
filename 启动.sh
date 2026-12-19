#!/usr/bin/env bash

#export http_proxy=http://127.0.0.1:3128
#export https_proxy=http://127.0.0.1:3128
export no_proxy=localhost,127.0.0.1,::1

TMUX_SESSION_NAME=sese_engine
PYTHON_BIN=${PYTHON_BIN:-python3}

if command -v tmux >/dev/null 2>&1; then
    echo "找到了 tmux，可以把屏幕分成四块！"
    tmux new -s "$TMUX_SESSION_NAME" -d
    tmux split-window -t "$TMUX_SESSION_NAME" -h
    tmux split-window -t "$TMUX_SESSION_NAME" -v
    tmux select-pane -t "$TMUX_SESSION_NAME" -L
    tmux split-window -t "$TMUX_SESSION_NAME" -v
    tmux select-pane -U -t "$TMUX_SESSION_NAME"
    tmux send-keys -t "$TMUX_SESSION_NAME.0" "$PYTHON_BIN 人服务器.py" Enter
    tmux send-keys -t "$TMUX_SESSION_NAME.1" "while true; do $PYTHON_BIN 上网.py; sleep 1; done" Enter
    tmux send-keys -t "$TMUX_SESSION_NAME.2" "$PYTHON_BIN 回.py" Enter
    tmux send-keys -t "$TMUX_SESSION_NAME.3" "while true; do $PYTHON_BIN 收获服务器.py; sleep 1; done" Enter
    tmux attach -t "$TMUX_SESSION_NAME"
    exit 0
fi

echo "找不到 tmux 啦，我们用丑一点的界面吧！"
$PYTHON_BIN 人服务器.py &
while true; do $PYTHON_BIN 上网.py; sleep 1; done &
$PYTHON_BIN 回.py &
while true; do $PYTHON_BIN 收获服务器.py; sleep 1; done
