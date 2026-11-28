#!/bin/sh
set -e

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if ! getent group "$PGID" >/dev/null 2>&1; then
    groupadd -g "$PGID" sweeparr
fi
GROUP_NAME="$(getent group "$PGID" | cut -d: -f1)"

if ! getent passwd "$PUID" >/dev/null 2>&1; then
    useradd -u "$PUID" -g "$PGID" -M -d /config -s /usr/sbin/nologin sweeparr
fi
USER_NAME="$(getent passwd "$PUID" | cut -d: -f1)"

mkdir -p /config
chown "$PUID:$PGID" /config || echo "warning: could not chown /config"
# fix ownership of existing files without walking a huge tree needlessly
find /config -xdev \( ! -user "$PUID" -o ! -group "$PGID" \) -exec chown "$PUID:$PGID" {} + 2>/dev/null || true

echo "Sweeparr starting as ${USER_NAME}(${PUID}):${GROUP_NAME}(${PGID}), TZ=${TZ:-UTC}"
exec gosu "$PUID:$PGID" "$@"
