# -*- coding: utf-8 -*-
"""ADB Screen Tool 实现包。

v1.18.3 起由单文件 src/adbtool.py 拆分而来：
  core/    纯逻辑（ADB 客户端、配置、探测、解析、媒体校验），不依赖页面；
  ui/      主题令牌、通用控件、自绘图标；
  pages/   各页面，一页一模块；
  app.py   主窗口 MainWindow；cli.py 命令行入口 main()。

`from adbtool import X` 仍然可用：本文件把各模块的顶层名字聚合导出，
保持拆分前 `import adbtool; adbtool.X` 的写法不变。
"""
import sys
from .core.constants import *  # noqa: F401,F403,E402
from .core.paths import *  # noqa: F401,F403,E402
from .core.config import *  # noqa: F401,F403,E402
from .core.adb import *  # noqa: F401,F403,E402
from .core.compat import *  # noqa: F401,F403,E402
from .core.utils import *  # noqa: F401,F403,E402
from .core.sysparse import *  # noqa: F401,F403,E402
from .core.appinfo import *  # noqa: F401,F403,E402
from .core.probe import *  # noqa: F401,F403,E402
from .core.media import *  # noqa: F401,F403,E402
from .core.metrics import *  # noqa: F401,F403,E402
from .core.emmc import *  # noqa: F401,F403,E402
from .ui.theme import *  # noqa: F401,F403,E402
from .ui.icons import *  # noqa: F401,F403,E402
from .ui.widgets import *  # noqa: F401,F403,E402
from .pages.screenshot import *  # noqa: F401,F403,E402
from .pages.record import *  # noqa: F401,F403,E402
from .pages.app import *  # noqa: F401,F403,E402
from .pages.info import *  # noqa: F401,F403,E402
from .pages.scan import *  # noqa: F401,F403,E402
from .pages.perf import *  # noqa: F401,F403,E402
from .pages.control import *  # noqa: F401,F403,E402
from .pages.diagnostics import *  # noqa: F401,F403,E402
from .pages.settings import *  # noqa: F401,F403,E402
from .pages.about import *  # noqa: F401,F403,E402
from .pages.devices import *  # noqa: F401,F403,E402
from .pages.files import *  # noqa: F401,F403,E402
from .pages.storage import *  # noqa: F401,F403,E402
from .pages.home import *  # noqa: F401,F403,E402
from .pages.batch import *  # noqa: F401,F403,E402
from .app import *  # noqa: F401,F403,E402
from .cli import *  # noqa: F401,F403,E402

from .core.paths import _ascii_stage_path  # noqa: F401
from .core.adb import _Signals, _keep  # noqa: F401
from .core.utils import _logcat_line_ts, _ls_dir_listing, _parse_ls_line  # noqa: F401
from .core.appinfo import _parse_pkg_signatures, _shared_user_runtime_perms  # noqa: F401
from .core.metrics import _dev_cpu_percent2, _dev_mem_percent, _dev_net_totals, _dev_temp, _stat_total  # noqa: F401
from .core.emmc import _EMMC_BASE, _is_root, _root_cmd, _root_sh  # noqa: F401
from .ui.theme import _CHIP_DARK, _DARK_MAP, _DARK_RE, _app_is_dark, _bootstrap_fonts  # noqa: F401
from .cli import _check_record, _check_scrcpy, _cli_check  # noqa: F401


def patch_attr(name, value):
    """测试/调试用：把同名全局同时替换到包与所有已加载子模块。

    拆分前 `adbtool.X = v` 能影响全部代码；拆分后各模块持有自己的引用，
    测试脚本用本函数做等价替换（如 QFileDialog / QMessageBox / app_subdir）。
    """
    for m in list(sys.modules.values()):
        if m is not None and getattr(m, "__name__", "").startswith(__name__ + ".") \
                and name in vars(m):
            setattr(m, name, value)
    globals()[name] = value
