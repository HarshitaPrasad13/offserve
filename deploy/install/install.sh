#!/usr/bin/env bash
# The offserve installer (Phase 6 step 4); install.py next to it does the work, with this
# machine's python3, isolated (-I). See docs/install.md.
#   Install, or upgrade DIR:   bash offserve-X.verify.sh --install DIR [options] offserve-X.tar
#   Undo the last upgrade:     DIR/deploy/install/install.sh rollback DIR [--admin NAME]
#   Uninstall:                 DIR/deploy/install/install.sh uninstall DIR [--purge]
set -euo pipefail
exec python3 -I "$(cd "$(dirname "$0")" && pwd)/install.py" "$@"
