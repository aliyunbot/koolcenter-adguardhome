#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
case "${1:-start}" in
    start|restart|"") AGH_LIVE=1 "$HERE/../scripts/adguardhome_config.sh" boot ;;
    stop) AGH_LIVE=1 "$HERE/../scripts/adguardhome_config.sh" shutdown ;;
    status) AGH_LIVE=1 "$HERE/../scripts/adguardhome_config.sh" status ;;
    *) printf '%s\n' "usage: $0 start|stop|restart|status" >&2; exit 2 ;;
esac
