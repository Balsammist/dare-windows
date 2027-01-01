from win_install import dispatch
if dispatch():
    raise SystemExit(0)
from quick_app import main
raise SystemExit(main())
