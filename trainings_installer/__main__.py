import sys

from .trust import use_windows_store

use_windows_store()   # vor allem anderen: HTTPS-Zertifikate über Windows prüfen

if len(sys.argv) > 1:
    from .cli import main
    sys.exit(main(sys.argv[1:]))
else:
    from .gui import main
    sys.exit(main())
