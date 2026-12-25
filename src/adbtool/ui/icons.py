# -*- coding: utf-8 -*-
"""自绘矢量图标：遥控按键图标与侧栏导航图标。"""

import math

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import (
    QIcon, QPixmap, QPainter, QPen, QColor, QPolygonF,
)


def key_icon(kind: str, color: str = "#2563EB") -> QIcon:
    """为遥控器按键绘制 18×18 的线性小图标。

    不用 Unicode 符号：离屏渲染与部分系统字体缺字会导致「豆腐块」，
    自绘可以保证任何环境下都一致。
    """
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2, 2)                      # 按 18×18 设计，输出 36×36 高清
    pen = QPen(QColor(color), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if kind in ("up", "down", "left", "right"):
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        c = QPointF(9, 9)
        if kind == "up":
            tri = [QPointF(9, 3), QPointF(4, 12), QPointF(14, 12)]
        elif kind == "down":
            tri = [QPointF(9, 15), QPointF(4, 6), QPointF(14, 6)]
        elif kind == "left":
            tri = [QPointF(3, 9), QPointF(12, 4), QPointF(12, 14)]
        else:
            tri = [QPointF(15, 9), QPointF(6, 4), QPointF(6, 14)]
        p.drawPolygon(QPolygonF(tri))
    elif kind == "ok":
        p.drawEllipse(QPointF(9, 9), 6, 6)
        p.drawLine(QPointF(6.5, 9), QPointF(8.4, 11))
        p.drawLine(QPointF(8.4, 11), QPointF(11.6, 7))
    elif kind == "back":
        p.drawLine(QPointF(4, 9), QPointF(13, 9))
        p.drawLine(QPointF(4, 9), QPointF(7.5, 5.5))
        p.drawLine(QPointF(4, 9), QPointF(7.5, 12.5))
    elif kind == "home":
        p.drawLine(QPointF(3, 9), QPointF(9, 3.5))
        p.drawLine(QPointF(9, 3.5), QPointF(15, 9))
        p.drawRect(QRectF(5, 9, 8, 6))
    elif kind == "menu":
        for y in (5, 9, 13):
            p.drawLine(QPointF(4, y), QPointF(14, y))
    elif kind == "recent":
        p.drawRect(QRectF(4, 4, 8, 8))
        p.drawRect(QRectF(6.5, 6.5, 8, 8))
    elif kind == "info":
        p.drawEllipse(QPointF(9, 9), 6, 6)
        p.drawLine(QPointF(9, 8), QPointF(9, 12.5))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(9, 5.8), 0.9, 0.9)
    elif kind == "playpause":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(4, 4), QPointF(9, 9), QPointF(4, 14)]))
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        p.drawLine(QPointF(11.5, 4), QPointF(11.5, 14))
        p.drawLine(QPointF(14, 4), QPointF(14, 14))
    elif kind in ("rew", "ff"):
        s = -1 if kind == "rew" else 1
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        for x0 in ((5.5, 10.5) if s < 0 else (7.5, 12.5)):
            # 三角尖端朝运动方向，全程保持在 18×18 设计区内
            p.drawPolygon(QPolygonF([QPointF(x0, 4.5),
                                     QPointF(x0 + s * 4.5, 9),
                                     QPointF(x0, 13.5)]))
    elif kind == "volup" or kind == "voldown" or kind == "mute":
        p.setBrush(QColor(color))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(3, 7), QPointF(6, 7), QPointF(9.5, 4),
                                 QPointF(9.5, 14), QPointF(6, 11), QPointF(3, 11)]))
        p.setBrush(Qt.NoBrush)
        p.setPen(pen)
        if kind == "voldown":
            p.drawLine(QPointF(11.5, 9), QPointF(15, 9))
        elif kind == "mute":
            p.drawLine(QPointF(11.5, 6.5), QPointF(15, 12.5))
            p.drawLine(QPointF(15, 6.5), QPointF(11.5, 12.5))
        else:
            p.drawArc(QRectF(9.5, 5.5, 6, 7), -60 * 16, 120 * 16)
            p.drawArc(QRectF(11, 7, 4, 4), -60 * 16, 120 * 16)
    elif kind == "power":
        # 标准 ⏻：顶部缺口圆环 + 竖线矩形填充（细线在 16px 缩放下会消失，
        # 必须用 2.4 宽弧线 + fillRect 竖线，实测图标才完整可辨）
        c = QColor(color)
        p.setPen(QPen(c, 2.4))
        p.drawArc(QRectF(4, 5.5, 10, 10), 115 * 16, 310 * 16)
        p.setPen(Qt.NoPen)
        p.fillRect(QRectF(7.9, 1.5, 2.2, 7), c)
    elif kind == "settings":
        p.drawEllipse(QPointF(9, 9), 3, 3)
        for ang in range(0, 360, 60):
            rad = math.radians(ang)
            p.drawLine(QPointF(9 + math.cos(rad) * 5, 9 + math.sin(rad) * 5),
                       QPointF(9 + math.cos(rad) * 7, 9 + math.sin(rad) * 7))
    elif kind == "eye":
        p.drawArc(QRectF(3, 5, 12, 8), 0, 180 * 16)
        p.drawArc(QRectF(3, 5, 12, 8), 180 * 16, 180 * 16)
        p.drawEllipse(QPointF(9, 9), 1.8, 1.8)
    elif kind == "clean":
        p.drawLine(QPointF(4, 5), QPointF(14, 5))
        p.drawRect(QRectF(5, 5, 8, 10))
        p.drawLine(QPointF(7, 3), QPointF(11, 3))
    elif kind == "cache":
        for y in (5, 9, 13):
            p.drawLine(QPointF(3.5, y), QPointF(14.5, y))
    elif kind == "wake":
        p.drawEllipse(QPointF(9, 9), 3, 3)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            p.drawLine(QPointF(9 + math.cos(rad) * 5, 9 + math.sin(rad) * 5),
                       QPointF(9 + math.cos(rad) * 7, 9 + math.sin(rad) * 7))
    elif kind == "sleep":
        # zZ 睡眠符号：小 z + 大 z（16px 下清晰可辨，与电源 ⏻ 明显区分）
        def _z(x0, y0, s):
            p.drawLine(QPointF(x0, y0), QPointF(x0 + s, y0))
            p.drawLine(QPointF(x0 + s, y0), QPointF(x0, y0 + s))
            p.drawLine(QPointF(x0, y0 + s), QPointF(x0 + s, y0 + s))
        _z(3.5, 3.5, 5)
        _z(8.5, 8.5, 6.5)
    elif kind == "remote":
        # 触控：手指点按 + 底部弧线（触控板）
        p.drawLine(QPointF(9, 3), QPointF(9, 10))
        p.drawEllipse(QPointF(9, 11), 2.2, 2.2)
        p.drawArc(QRectF(3.5, 8, 11, 8), 200 * 16, 140 * 16)
    elif kind == "cast":
        # 真投屏：显示器外框 + 屏内播放三角（画面流）
        p.drawRoundedRect(QRectF(2.5, 3.5, 13, 9.5), 1.5, 1.5)
        p.drawLine(QPointF(9, 13), QPointF(9, 15.2))
        p.drawLine(QPointF(6, 15.2), QPointF(12, 15.2))
        p.setBrush(QColor(color))
        p.drawPolygon(QPolygonF([QPointF(7.2, 5.9), QPointF(7.2, 10.6), QPointF(11.2, 8.25)]))
        p.setBrush(Qt.NoBrush)
    p.end()
    return QIcon(pm)


def nav_icon(name: str, color: str = "#64748B") -> QIcon:
    """为左侧导航绘制简洁线性图标（不依赖字体或外部图片）。"""
    pm = QPixmap(36, 36)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    pen = QPen(QColor(color), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    if name == "屏幕截取":
        p.drawRoundedRect(QRectF(7, 10, 22, 16), 2, 2)
        p.drawEllipse(QPointF(18, 18), 4, 4)
        p.drawLine(QPointF(12, 10), QPointF(14, 7))
        p.drawLine(QPointF(24, 10), QPointF(22, 7))
        p.drawLine(QPointF(14, 7), QPointF(22, 7))
    elif name == "屏幕录制":
        p.drawEllipse(QPointF(18, 18), 10, 10)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 18), 4, 4)
    elif name == "应用管理":
        for x, y in ((8, 8), (19, 8), (8, 19), (19, 19)):
            p.drawRoundedRect(QRectF(x, y, 9, 9), 2, 2)
    elif name == "设备列表":
        p.drawRoundedRect(QRectF(5, 7, 17, 11), 2, 2)
        p.drawRoundedRect(QRectF(14, 18, 17, 11), 2, 2)
        p.drawEllipse(QPointF(13.5, 12.5), 1.4, 1.4)
        p.drawEllipse(QPointF(22.5, 23.5), 1.4, 1.4)
    elif name in ("文件传输", "文件管理"):
        p.drawRoundedRect(QRectF(6, 12, 24, 16), 2, 2)
        p.drawLine(QPointF(6, 12), QPointF(12, 8))
        p.drawLine(QPointF(12, 8), QPointF(17, 8))
        p.drawLine(QPointF(17, 8), QPointF(19, 12))
        p.drawLine(QPointF(12, 24), QPointF(24, 24))
        p.drawLine(QPointF(21, 21), QPointF(24, 24))
        p.drawLine(QPointF(21, 27), QPointF(24, 24))
    elif name == "设备信息":
        p.drawRoundedRect(QRectF(10, 6, 16, 24), 3, 3)
        p.drawLine(QPointF(15, 10), QPointF(21, 10))
        p.drawEllipse(QPointF(18, 25), 1.2, 1.2)
    elif name == "性能监控":
        p.drawLine(QPointF(6, 26), QPointF(12, 18))
        p.drawLine(QPointF(12, 18), QPointF(17, 22))
        p.drawLine(QPointF(17, 22), QPointF(24, 10))
        p.drawLine(QPointF(24, 10), QPointF(29, 14))
    elif name == "远程控制":
        p.drawRoundedRect(QRectF(8, 12, 20, 14), 4, 4)
        p.drawEllipse(QPointF(18, 19), 3, 3)
        p.drawLine(QPointF(11, 19), QPointF(13, 19))
        p.drawLine(QPointF(23, 19), QPointF(25, 19))
    elif name == "诊断采集":
        p.drawLine(QPointF(6, 20), QPointF(11, 20))
        p.drawLine(QPointF(11, 20), QPointF(14, 12))
        p.drawLine(QPointF(14, 12), QPointF(17, 26))
        p.drawLine(QPointF(17, 26), QPointF(21, 17))
        p.drawLine(QPointF(21, 17), QPointF(25, 20))
        p.drawLine(QPointF(25, 20), QPointF(30, 20))
    elif name == "局域网扫描":
        p.drawArc(QRectF(8, 10, 20, 20), 45 * 16, 90 * 16)
        p.drawArc(QRectF(12, 14, 12, 12), 45 * 16, 90 * 16)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 25), 1.8, 1.8)
    elif name == "存储备份":
        p.drawRoundedRect(QRectF(5, 10, 26, 16), 3, 3)
        p.drawLine(QPointF(9, 20), QPointF(13, 20))
        p.drawEllipse(QPointF(26, 20), 1.6, 1.6)
        p.drawLine(QPointF(18, 10), QPointF(18, 6))
    elif name == "设置":
        p.drawEllipse(QPointF(18, 18), 5, 5)
        for ang in range(0, 360, 45):
            rad = math.radians(ang)
            p.drawLine(QPointF(18 + math.cos(rad) * 8, 18 + math.sin(rad) * 8),
                       QPointF(18 + math.cos(rad) * 11, 18 + math.sin(rad) * 11))
        p.drawEllipse(QPointF(18, 18), 11, 11)
    else:  # 关于
        p.drawEllipse(QPointF(18, 18), 11, 11)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(18, 14.5), 1.4, 1.4)
        p.drawLine(QPointF(18, 18), QPointF(18, 24))
    p.end()
    return QIcon(pm)
