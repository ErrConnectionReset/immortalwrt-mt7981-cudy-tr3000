#!/bin/sh

INIT='/etc/init.d/watchcat'

die() {
    echo "ERROR: $*" >&2
    exit 1
}

available() {
    [ -x "$INIT" ]
}

show_status() {
    if ! available; then
        echo 'Available: no'
        echo 'Boot: unavailable'
        echo 'Runtime: unavailable'
        return 0
    fi

    echo 'Available: yes'

    if "$INIT" enabled >/dev/null 2>&1; then
        echo 'Boot: enabled'
    else
        echo 'Boot: disabled'
    fi

    if "$INIT" running >/dev/null 2>&1; then
        echo 'Runtime: running'
    else
        echo 'Runtime: stopped'
    fi
}

require_available() {
    available ||
        die "watchcat init script is not available"
}

case "$1" in
    status)
        show_status
        ;;

    enable)
        require_available
        "$INIT" enable ||
            die "failed to enable watchcat at boot"
        show_status
        ;;

    disable)
        require_available
        "$INIT" disable ||
            die "failed to disable watchcat at boot"
        show_status
        ;;

    start)
        require_available
        "$INIT" start ||
            die "failed to start watchcat"
        show_status
        ;;

    stop)
        require_available
        "$INIT" stop ||
            die "failed to stop watchcat"
        show_status
        ;;

    restart)
        require_available
        "$INIT" restart ||
            die "failed to restart watchcat"
        show_status
        ;;

    *)
        echo "Usage: $0 {status|enable|disable|start|stop|restart}" >&2
        exit 2
        ;;
esac

exit 0
