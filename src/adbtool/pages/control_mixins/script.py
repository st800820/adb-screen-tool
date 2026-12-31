# -*- coding: utf-8 -*-
"""ControlPage 的自动化脚本 / 按键宏逻辑 Mixin（v1.20.0 从 control.py 拆出）。"""
from tool_log import log_warn
import re
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QTableWidgetItem, QVBoxLayout,
)

from ...core.paths import app_dir
from ..control_dialogs import ScriptStepDialog, _ScriptLog


class ControlScriptMixin:
    """只含脚本录制/回放/导入导出与旧按键宏迁移，依赖 ControlPage 的 UI 属性。"""

    # ---------- 自动化脚本（v1.19：步骤编排 / 录制 / 条件等待 / 导入导出） ----------
    def _scripts(self):
        data = self.main.cfg["scripts"] or []
        return [s for s in data if isinstance(s, dict) and isinstance(s.get("steps"), list)]

    def _save_scripts(self, scripts):
        self.main.cfg["scripts"] = scripts

    def _current_script(self):
        scripts = self._scripts()
        idx = self.cmb_script.currentIndex()
        if 0 <= idx < len(scripts):
            return scripts[idx], idx
        return None, -1

    def _selected_script_row(self):
        items = self.script_table.selectedItems()
        return -1 if not items else items[0].row()

    def refresh_scripts(self, select=None):
        """刷新脚本下拉框与步骤表；首次升级时把旧版按键宏迁移为脚本。"""
        from macro_script import scripts_from_legacy_macros
        scripts = self._scripts()
        if not scripts and (self.main.cfg["key_macros"] or []):
            conv = scripts_from_legacy_macros(self.main.cfg["key_macros"])
            if conv:
                self._save_scripts(conv)
                scripts = self._scripts()
        cur = select if select is not None else self.cmb_script.currentText()
        self.cmb_script.blockSignals(True)
        self.cmb_script.clear()
        for s in scripts:
            self.cmb_script.addItem(s.get("name") or "未命名脚本")
        idx = self.cmb_script.findText(cur) if cur else -1
        if idx >= 0:
            self.cmb_script.setCurrentIndex(idx)
        self.cmb_script.blockSignals(False)
        self.refresh_script_steps()

    def _render_script_rows(self, steps):
        from macro_script import describe_step, step_type_label
        table = self.script_table
        table.setRowCount(len(steps))
        for i, st in enumerate(steps):
            try:
                label = step_type_label(st)
                desc = describe_step(st)
            except Exception as exc:
                log_warn("control_mixins.script", exc)
                label, desc = "?", str(st)
            it0 = QTableWidgetItem(str(i + 1))
            it0.setTextAlignment(Qt.AlignCenter)
            table.setItem(i, 0, it0)
            table.setItem(i, 1, QTableWidgetItem(label))
            it2 = QTableWidgetItem(desc)
            it2.setToolTip(desc)
            table.setItem(i, 2, it2)

    def refresh_script_steps(self):
        if getattr(self, "_script_rec", False):
            self._render_script_rows(self._script_buf)
            return
        script, _idx = self._current_script()
        steps = list(script.get("steps") or []) if script else []
        self._render_script_rows(steps)
        if self._script_running:
            return
        if script:
            self.script_status.setText(
                f"当前脚本「{script.get('name')}」共 {len(steps)} 步；双击步骤可编辑，"
                "「回放」在后台线程执行，可随时「停止回放」。")
        else:
            self.script_status.setText(
                "尚无脚本：点「开始录制」后操作遥控器 / 真投屏，或点「新建」再「插入步骤…」。")

    # ----- 录制 -----
    def start_script_rec(self):
        if not self.require_device():
            return
        if self._script_running:
            self.script_status.setText("脚本正在回放中，请先停止回放再录制。")
            return
        self._script_rec = True
        self._script_buf = []
        self._script_last = time.time()
        self.btn_script_rec.setEnabled(False)
        self.btn_script_save.setEnabled(True)
        self._render_script_rows([])
        self.script_status.setText(
            "录制中：在遥控器按键、文本推送，或在「真投屏 / 触控镜像」里点击、滑动，"
            "都会记入脚本（点「停止并保存」结束）…")

    def _record_step(self, step):
        """录制脚本：追加一步；与上一步间隔 ≥ 700 ms 时自动补一条 wait 步骤。"""
        if not getattr(self, "_script_rec", False):
            return
        now = time.time()
        gap = int((now - getattr(self, "_script_last", now)) * 1000)
        self._script_last = now
        buf = self._script_buf
        if buf and gap >= 700 and buf[-1].get("op") != "wait":
            buf.append({"op": "wait", "ms": max(100, min(gap, 30000) // 50 * 50)})
        if step.get("op") == "key":
            step = dict(step)
            step["gap"] = max(120, min(gap, 10000))
        buf.append(step)
        self._render_script_rows(buf)
        self.script_status.setText(
            f"录制中：已记录 {len(buf)} 步（点「停止并保存」结束；真投屏里的点击/滑动也会记入）")

    def record_pointer(self, op, *args):
        """触控镜像 / 真投屏鼠标操作回调：录制脚本时记入 tap / swipe 步骤。"""
        if not getattr(self, "_script_rec", False):
            return
        try:
            if op == "tap":
                self._record_step({"op": "tap", "x": int(args[0]), "y": int(args[1])})
            elif op == "swipe":
                self._record_step({"op": "swipe", "x1": int(args[0]), "y1": int(args[1]),
                                   "x2": int(args[2]), "y2": int(args[3]),
                                   "ms": int(args[4])})
        except Exception as exc:
            log_warn("control_mixins.script", exc)

    def stop_script_rec(self):
        self._script_rec = False
        self.btn_script_rec.setEnabled(True)
        self.btn_script_save.setEnabled(False)
        buf = list(self._script_buf)
        if not buf:
            self.refresh_script_steps()
            self.script_status.setText("本次没有记录到步骤")
            return
        name, ok = QInputDialog.getText(
            self, "保存自动化脚本", f"已记录 {len(buf)} 步，命名为：",
            text=f"脚本 {len(self._scripts()) + 1}")
        if not ok or not name.strip():
            self.refresh_script_steps()
            self.script_status.setText("已取消保存")
            return
        name = name.strip()
        scripts = self._scripts()
        scripts.append({"name": name, "steps": buf})
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已保存脚本「{name}」，共 {len(buf)} 步；点「回放」执行。")
        self.main.banner.show_msg(f"已保存脚本：{name}（{len(buf)} 步）", "ok", 4000)

    # ----- 回放 -----
    def play_script(self):
        from macro_script import ScriptError, normalize_script, run_script
        if self._script_running:
            self.script_status.setText("已有脚本在回放中，请先「停止回放」。")
            return
        script, _idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "请先选择或新建一个脚本。")
            return
        try:
            script = normalize_script(script)
        except ScriptError as exc:
            QMessageBox.warning(self, "脚本不合法", str(exc))
            return
        if not self.require_device():
            return
        adb = self.adb
        serial = self.main.serial
        shot_dir = self.main.save_dir() / "script_shots"
        stop_ev = threading.Event()
        self._script_stop = stop_ev
        self._script_running = True
        relay = _ScriptLog()
        relay.event.connect(self._on_script_event)
        self._script_relay = relay
        self.script_status.setText(f"回放中：{script['name']}（{len(script['steps'])} 步）…")
        self.main.banner.show_msg(f"开始回放脚本：{script['name']}", "info", 3000)

        def job():
            return run_script(adb, script, serial, stop_event=stop_ev,
                              screenshot_dir=shot_dir, log=relay.event.emit)

        self._script_worker = self.worker(
            job, on_done=self._on_script_played,
            on_fail=lambda e: self._finish_script_play(False, str(e)))

    def _on_script_event(self, ev):
        """回放线程的进度事件（经信号排队回到 UI 线程）。"""
        t = ev.get("type")
        if t == "step_start":
            i = ev.get("index", 0)
            self.script_status.setText(
                f"回放中 {i + 1}/{ev.get('total', 0)}：{ev.get('detail', '')}")
            if not self._script_rec and 0 <= i < self.script_table.rowCount():
                self.script_table.selectRow(i)
        elif t == "info":
            self.script_status.setText(f"回放中：{ev.get('detail', '')}")
        elif t == "step_fail":
            self.script_status.setText(
                f"第 {ev.get('index', 0) + 1} 步失败：{ev.get('detail', '')}")

    def _finish_script_play(self, ok, err=""):
        self._script_running = False
        self._script_stop = None
        msg = f"回放失败：{err}"
        self.script_status.setText(msg)
        if not ok:
            self.main.banner.show_msg(msg, "err", 6000)

    def _on_script_played(self, res):
        self._script_running = False
        self._script_stop = None
        if not isinstance(res, dict):
            self._finish_script_play(False, "未知结果")
            return
        script, _idx = self._current_script()
        name = (script or {}).get("name") or ""
        if res.get("ok"):
            shots = res.get("screenshots") or []
            tail = f"，截屏 {len(shots)} 张 → {Path(shots[0]).parent}" if shots else ""
            msg = f"回放完成：{name}，共 {res.get('executed', 0)} 步{tail}"
            self.script_status.setText(msg)
            self.main.banner.show_msg(msg, "ok", 5000)
        elif res.get("stopped"):
            self.script_status.setText(
                f"回放已停止（已执行 {res.get('executed', 0)}/{res.get('total', 0)} 步）")
        else:
            msg = f"回放失败（第 {res.get('executed', 0) + 1} 步）：{res.get('error', '')}"
            self.script_status.setText(msg)
            self.main.banner.show_msg(msg, "err", 6000)
        if not self._script_rec and self.script_table.rowCount():
            self.script_table.clearSelection()

    def stop_script_play(self):
        if self._script_running and self._script_stop is not None:
            self._script_stop.set()
            self.script_status.setText("正在停止回放…")
        else:
            self.script_status.setText("当前没有在回放。")

    # ----- 步骤编辑 -----
    def insert_script_step(self):
        from macro_script import describe_step
        script, idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "请先点「新建」创建一个脚本，再插入步骤。")
            return
        dlg = ScriptStepDialog(self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_step:
            return
        scripts = self._scripts()
        steps = list(scripts[idx].get("steps") or [])
        row = self._selected_script_row()
        pos = len(steps) if row < 0 else min(row + 1, len(steps))
        steps.insert(pos, dlg.result_step)
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(pos)
        self.script_status.setText(
            f"已插入第 {pos + 1} 步：{describe_step(dlg.result_step)}（共 {len(steps)} 步）")

    def edit_script_step(self):
        from macro_script import describe_step
        script, idx = self._current_script()
        row = self._selected_script_row()
        if not script or row < 0:
            QMessageBox.information(self, "提示", "请先在步骤列表里选中一行（双击也可编辑）。")
            return
        steps = list(script.get("steps") or [])
        if row >= len(steps):
            return
        dlg = ScriptStepDialog(self, step=steps[row])
        if dlg.exec() != QDialog.Accepted or not dlg.result_step:
            return
        steps[row] = dlg.result_step
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(row)
        self.script_status.setText(
            f"已更新第 {row + 1} 步：{describe_step(steps[row])}")

    def delete_script_step(self):
        script, idx = self._current_script()
        rows = sorted({it.row() for it in self.script_table.selectedItems()}, reverse=True)
        if not script or not rows:
            QMessageBox.information(self, "提示", "请先选中要删除的步骤。")
            return
        steps = list(script.get("steps") or [])
        for r in rows:
            if 0 <= r < len(steps):
                steps.pop(r)
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已删除 {len(rows)} 步，剩余 {len(steps)} 步")

    def move_script_step(self, delta):
        script, idx = self._current_script()
        row = self._selected_script_row()
        if not script or row < 0:
            QMessageBox.information(self, "提示", "请先选中要移动的步骤。")
            return
        steps = list(script.get("steps") or [])
        new = row + delta
        if new < 0 or new >= len(steps):
            return
        steps[row], steps[new] = steps[new], steps[row]
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        scripts[idx] = {"name": name, "steps": steps}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_table.selectRow(new)
        self.script_status.setText(f"已移动第 {row + 1} 步 → 第 {new + 1} 步")

    # ----- 脚本管理 / 导入导出 -----
    def new_script(self):
        name, ok = QInputDialog.getText(
            self, "新建脚本", "脚本名称：", text=f"脚本 {len(self._scripts()) + 1}")
        if not ok or not name.strip():
            return
        name = name.strip()
        scripts = self._scripts()
        scripts.append({"name": name, "steps": []})
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已新建脚本「{name}」：点「插入步骤…」添加步骤，或「开始录制」。")

    def rename_script(self):
        script, idx = self._current_script()
        if not script:
            return
        old = script.get("name") or ""
        name, ok = QInputDialog.getText(self, "重命名脚本", "新名称：", text=old)
        if not ok or not name.strip() or name.strip() == old:
            return
        name = name.strip()
        scripts = self._scripts()
        scripts[idx] = {"name": name, "steps": list(script.get("steps") or [])}
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已重命名为「{name}」")

    def delete_script(self):
        script, idx = self._current_script()
        if not script:
            return
        name = script.get("name") or ""
        n = len(script.get("steps") or [])
        if QMessageBox.question(self, "删除脚本", f"删除脚本「{name}」（{n} 步）？") != QMessageBox.Yes:
            return
        scripts = self._scripts()
        scripts.pop(idx)
        self._save_scripts(scripts)
        self.refresh_scripts()
        self.script_status.setText(f"已删除脚本「{name}」")

    def import_scripts(self):
        from macro_script import ScriptError, loads_scripts
        p, _ = QFileDialog.getOpenFileName(
            self, "导入自动化脚本", str(app_dir()), "脚本 JSON (*.json);;所有文件 (*.*)")
        if not p:
            return
        try:
            incoming = loads_scripts(Path(p).read_text(encoding="utf-8"))
        except ScriptError as exc:
            QMessageBox.warning(self, "导入失败", str(exc))
            return
        except Exception as exc:                      # noqa: BLE001
            QMessageBox.warning(self, "导入失败", f"读取文件失败：{exc}")
            return
        scripts = self._scripts()
        existing = {s.get("name") for s in scripts}
        first = ""
        for s in incoming:
            name = s.get("name") or "导入脚本"
            base, k = name, 2
            while name in existing:
                name = f"{base} ({k})"
                k += 1
            existing.add(name)
            scripts.append({"name": name, "steps": s["steps"]})
            first = first or name
        self._save_scripts(scripts)
        self.refresh_scripts(select=first)
        self.script_status.setText(f"已导入 {len(incoming)} 个脚本：{first}")

    def export_script(self):
        from macro_script import ScriptError, dumps_script
        script, _idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "没有可导出的脚本。")
            return
        try:
            text = dumps_script(script)
        except ScriptError as exc:
            QMessageBox.warning(self, "无法导出", str(exc))
            return
        safe = re.sub(r'[\\/:*?"<>|\s]+', "_", script.get("name") or "script")[:40] or "script"
        p, _ = QFileDialog.getSaveFileName(
            self, "导出自动化脚本", str(app_dir() / f"{safe}.json"), "脚本 JSON (*.json)")
        if not p:
            return
        try:
            Path(p).write_text(text, encoding="utf-8")
        except Exception as exc:                      # noqa: BLE001
            QMessageBox.warning(self, "导出失败", f"写入文件失败：{exc}")
            return
        self.script_status.setText(f"已导出脚本「{script.get('name')}」→ {p}")

    # ----- 脚本变量（v1.25） -----
    def edit_script_vars(self):
        """编辑当前脚本的 `${var}` 变量表（每行 name=value，# 开头为注释）。"""
        from macro_script import ScriptError, normalize_vars
        script, idx = self._current_script()
        if not script:
            QMessageBox.information(self, "提示", "请先选择或新建一个脚本。")
            return
        cur = script.get("vars") or {}
        dlg = QDialog(self)
        dlg.setWindowTitle(f"脚本变量 — {script.get('name') or '未命名脚本'}")
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(
            "每行一条 name=value，步骤中可用 ${name} 引用；也可用「设置变量」步骤在运行时改写。"))
        edit = QPlainTextEdit()
        edit.setPlainText("\n".join(f"{k}={v}" for k, v in cur.items()))
        edit.setMaximumHeight(220)
        lay.addWidget(edit)
        row = QHBoxLayout()
        ok = QPushButton("保存变量")
        ok.setObjectName("PrimaryButton")
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        row.addStretch(1)
        row.addWidget(ok)
        row.addWidget(cancel)
        lay.addLayout(row)
        ok.clicked.connect(dlg.accept)
        cancel.clicked.connect(dlg.reject)
        if dlg.exec() != QDialog.Accepted:
            return
        raw = {}
        for line in edit.toPlainText().splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            raw[k.strip()] = v.strip()
        try:
            variables = normalize_vars(raw)
        except ScriptError as exc:
            QMessageBox.warning(self, "变量不合法", str(exc))
            return
        scripts = self._scripts()
        name = scripts[idx].get("name") or "未命名脚本"
        new_script = dict(scripts[idx])
        if variables:
            new_script["vars"] = variables
        else:
            new_script.pop("vars", None)
        scripts[idx] = new_script
        self._save_scripts(scripts)
        self.refresh_scripts(select=name)
        self.script_status.setText(f"已保存 {len(variables)} 个脚本变量：{', '.join(variables) or '（空）'}")

