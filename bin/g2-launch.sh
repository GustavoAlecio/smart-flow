#!/usr/bin/env bash
# Verify step 4: starts a Flutter app detached and waits for its Dart Tooling Daemon, so the QA agent only connects.
#   g2-launch.sh start <cwd> <pid-file> <log-file> <timeout-s> <flutter> <run-args...>
#       -> prints {"status":"up","dtd_uri":...} (exit 0), {"status":"build_failed","file":...,"line":N,"log_tail":...}
#          when the Dart compiler rejected the code (exit 1), or {"status":"env_failed","log_tail":...} (exit 1)
#   g2-launch.sh stop <pid-file>
# <flutter> is the binary with its prefix, e.g. "fvm flutter"; <run-args> are what follows `run` (-d, --flavor, -t), or
# --launch-config=<name> for the arguments of a .vscode/launch.json configuration (launch-config.py).
set -uo pipefail

json_tail() { tail -c 3000 "$1" 2>/dev/null | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))'; }

case "${1:-}" in
    start)
        CWD="$2"; PID_FILE="$3"; LOG="$4"; TIMEOUT="$5"; FLUTTER="$6"; shift 6
        rm -f "$PID_FILE" "$PID_FILE.launcher"
        mkdir -p "$(dirname "$LOG")"
        # Expanded only here, so dart-define secrets never sit in the cached command or the runner's logs. Bash drops the
        # exit code of a process substitution: the trailing "ok" tells a complete list from a failed one.
        case " $* " in *" --launch-config="*)
            ARGS=()
            while IFS= read -r -d '' x; do ARGS+=("$x"); done < <(python3 "$(dirname "$0")/launch-config.py" "$CWD" "$@" 2>"$LOG" && printf 'ok\0')
            if [ "${#ARGS[@]}" -eq 0 ]; then
                printf '{"status":"env_failed","log":"%s","log_tail":%s}\n' "$LOG" "$(json_tail "$LOG")"
                exit 1
            fi
            set -- "${ARGS[@]:0:${#ARGS[@]}-1}" ;;
        esac
        # stdio off the caller's pipes, or the runner waits on the app forever.
        (cd "$CWD" && { nohup $FLUTTER --print-dtd run "$@" --pid-file "$PID_FILE" </dev/null >"$LOG" 2>&1 & echo $! > "$PID_FILE.launcher"; })
        deadline=$(( $(date +%s) + TIMEOUT ))
        while [ "$(date +%s)" -lt "$deadline" ]; do
            uri=$(grep -Eo 'Dart Tooling Daemon[^w]*ws://[^ ]+' "$LOG" 2>/dev/null | grep -Eo 'ws://[^ ]+' | head -1)
            if [ -n "$uri" ]; then
                printf '{"status":"up","dtd_uri":"%s","pid_file":"%s","log":"%s"}\n' "$uri" "$PID_FILE" "$LOG"
                exit 0
            fi
            # flutter writes its pid file only once it gets going; a launcher that exits first (bad args) is dead too.
            if [ -f "$PID_FILE" ] && ! kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then break; fi
            if ! kill -0 "$(cat "$PID_FILE.launcher" 2>/dev/null)" 2>/dev/null; then break; fi
            if grep -qE '^(Error|Exception|Unhandled exception)|Error launching application|No supported devices|Could not build' "$LOG" 2>/dev/null; then break; fi
            sleep 3
        done
        "$0" stop "$PID_FILE" >/dev/null 2>&1
        # A compile error is the code's fault, not the device's: the caller reenters the ladder with it.
        loc=$(grep -Eo '^[^:]+\.dart:[0-9]+:[0-9]+: Error' "$LOG" 2>/dev/null | head -1)
        if [ -n "$loc" ]; then
            f=${loc%%:*}; rest=${loc#*:}; ln=${rest%%:*}
            case "$f" in /*) ;; *) f="$CWD/$f" ;; esac
            printf '{"status":"build_failed","file":%s,"line":%s,"log":"%s","log_tail":%s}\n' \
                "$(printf '%s' "$f" | python3 -c 'import json,sys; print(json.dumps(sys.stdin.read()))')" "$ln" "$LOG" "$(json_tail "$LOG")"
            exit 1
        fi
        printf '{"status":"env_failed","log":"%s","log_tail":%s}\n' "$LOG" "$(json_tail "$LOG")"
        exit 1
        ;;
    stop)
        PID_FILE="$2"
        for f in "$PID_FILE" "$PID_FILE.launcher"; do
            [ -f "$f" ] || continue
            pid=$(cat "$f")
            kill "$pid" 2>/dev/null
            for _ in 1 2 3 4 5; do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
            kill -9 "$pid" 2>/dev/null
            rm -f "$f"
        done
        ;;
    *) echo "usage: g2-launch.sh start|stop ..." >&2; exit 2 ;;
esac
