# -*- coding: utf-8 -*-
"""关于页。"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QLabel, QVBoxLayout, QHBoxLayout, QScrollArea, QFrame,
)

from ..core.constants import APP_AUTHOR, APP_FEEDBACK, APP_NAME, APP_REPO, APP_VERSION
from ..core.paths import asset_path
from ..ui.theme import _app_is_dark
from ..ui.widgets import BasePage, Card, add_page_header


# ---------------------------------------------------------------- 关于页

class AboutPage(BasePage):
    """关于本软件：版本、作者、开源协议、使用说明与免责声明。

    与「设置」分列：设置是操作动作，关于是静态信息，混在一起每次都要滚到底。
    """

    def __init__(self, main):
        super().__init__(main)
        outer = add_page_header(self, "关于", "About")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)
        host = QWidget()
        scroll.setWidget(host)
        root = QVBoxLayout(host)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        about = Card("关于本软件")
        logo_row = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self._logo_pixmap())
        icon.setFixedSize(56, 56)
        icon.setAlignment(Qt.AlignTop)
        logo_row.addWidget(icon)
        self._head_tpl = (
            f"<b style='font-size:16px'>{APP_NAME}</b> "
            f"<span style='color:{{muted}}'>v{APP_VERSION}</span><br>"
            f"<span style='color:{{muted}}'>开源的 ADB 截屏与设备运维工具 · 单文件免安装</span>")
        self._head_lbl = QLabel()
        self._head_lbl.setWordWrap(True)
        logo_row.addWidget(self._head_lbl, 1)
        about.add_layout(logo_row)

        self._body_tpl = f"""
<b>作者</b>：{APP_AUTHOR}<br>
<b>问题反馈</b>：<a href="{APP_FEEDBACK}" style="color:{{link}};text-decoration:none;">GitHub Issues</a><br>
<b>开源仓库</b>：<a href="{APP_REPO}" style="color:{{link}};text-decoration:none;">{APP_REPO}</a><br>
<b>开源协议</b>：MIT License（允许自由使用、修改、再分发，需保留版权声明）<br>
<b>当前版本</b>：v{APP_VERSION}<br><br>
<b>简要使用说明</b><br>
1) 顶部输入设备 IP（前两段默认 192.168，可改）→ 点【连接】，连接成功后按钮变绿；<br>
2) 进入左侧【屏幕截取】页点【立即截屏】，图片默认存到软件所在目录，
文件名形如 20261201201346.png（精确到秒）；<br>
3) 【屏幕录制】页可设置输出格式、保存路径、文件命名、定时启动与录制时长，
倒计时结束自动停止，文件自动拉回本地；<br>
4) 【应用管理】页的列表显示包名、应用名称、运行状态、用途分析与卸载建议，
点表头可排序；<br>
5) 需要找设备时进入【局域网扫描】页，填三段网段前缀点【开始扫描】；<br>
6) 【诊断采集】页可实时抓日志、加时间书签、截屏归档、一键快照与导出诊断报告；<br>
7) 设备端需开启「开发者选项 → USB 调试」；网络连接还需开启「ADB 调试（网络）」。<br><br>
<b>免责声明</b><br>
本软件按「现状」提供，不含任何明示或默示担保。使用者须自行确保其操作符合所在组织的
设备管理规范与相关法律法规。本软件作者不对因使用本软件造成的设备损坏、数据丢失、
业务中断或任何间接损失承担责任。内置 adb 来自 Android SDK Platform-Tools（Apache-2.0），
其版权归 Google 所有。<br><br>
<b>默认保存位置</b><br>
首次运行时，截图与录像的保存目录自动设为软件所在目录（程序放哪，文件就存哪，便于随 U 盘携带）；<br>
之后如手动更改保存目录，软件会记住该目录，下次启动继续使用。
"""
        self._body_lbl = QLabel()
        self._body_lbl.setObjectName("Hint")
        self._body_lbl.setWordWrap(True)
        self._body_lbl.setOpenExternalLinks(True)
        self._body_lbl.setTextInteractionFlags(Qt.TextBrowserInteraction)
        about.add(self._body_lbl)
        root.addWidget(about)
        root.addStretch(1)
        self.on_theme_changed()

    def on_theme_changed(self):
        """富文本内联色不走 QSS：链接/次要文字配色随深浅色切换。"""
        dark = _app_is_dark()
        link = "#60A5FA" if dark else "#2563EB"
        muted = "#94A3B8" if dark else "#6B7280"
        self._head_lbl.setText(self._head_tpl.format(muted=muted))
        self._body_lbl.setText(self._body_tpl.format(link=link))

    def _logo_pixmap(self):
        """加载内置 Logo；打包后从 exe 解包目录取，源码运行取项目 assets。"""
        cand = asset_path("app-logo.png")
        if cand.exists():
            pm = QPixmap(str(cand))
            if not pm.isNull():
                return pm.scaled(56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return QPixmap()
