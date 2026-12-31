"""ok-script 侧栏的战斗方案编辑页。"""
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QObject, QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)

from battle_plan import (DEFAULT_PAIRS, Library, NO_PLAN, PLAN_DIR, default_skill, display_name,
                         read_jpg, skill_key, skill_name)


AXLE_URL = "https://hbr-axletool.pages.dev/"


def label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    return widget


def button(text, callback):
    widget = QPushButton(text)
    widget.clicked.connect(lambda: callback())
    return widget


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.verticalHeader().hide()
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    widget.setSelectionBehavior(QAbstractItemView.SelectRows)
    widget.setEditTriggers(QAbstractItemView.NoEditTriggers)
    widget.setAlternatingRowColors(True)
    widget.setShowGrid(False)
    return widget


def portrait_centers(pixels):
    """在 640 像素宽的预览中查找等距的六人行，光效可能连通相邻头像。"""
    import cv2
    import numpy as np

    stats = cv2.connectedComponentsWithStats((pixels > 40).astype(np.uint8))[2][1:]
    bands = sorted((int(y+h/2), int(x), int(w)) for x, y, w, h, area in stats
                   if 40 <= h <= 90 and w >= 38 and area > 800)
    for cy, _, _ in bands:
        row = sorted((x, w) for y, x, w in bands if abs(y-cy) <= 7)
        if 1 <= len(row) <= 6:
            # 按整行宽度估算列距，拆分因光效粘连的连续头像。
            pitch = (row[-1][0] + row[-1][1] - row[0][0]) / 6
            if pitch < 60:
                continue
            centers = []
            for x, w in row:
                count = max(1, round(w / pitch))
                centers.extend(x + (i+.5)*w/count for i in range(count))
            if len(centers) != 6:
                continue
            gaps = np.diff(centers)
            if gaps.min() >= 65 and np.ptp(gaps) <= 10:
                return centers
    return [136 + 89*i for i in range(6)]


def portraits(raw):
    """从单队导图顶部定位六个头像的共同亮区，兼容有无轴标题。"""
    import numpy as np
    image = QImage.fromData(raw, "JPG")
    if image.width() < 300 or image.height() < image.width() * .14:
        return []
    top = image.copy(0, 0, image.width(), min(image.height(), round(image.width()*.32)))
    sample = top.scaledToWidth(640).convertToFormat(QImage.Format_Grayscale8)
    pixels = np.frombuffer(sample.constBits(), dtype=np.uint8).reshape(-1, 640)
    centers = [round(x) for x in portrait_centers(pixels)]
    bright = np.stack([pixels[:, x-15:x+15].mean(1) for x in centers])
    score = np.median(bright, axis=0)
    if score.max() < 65:
        return []
    y = int(np.convolve(np.minimum(score, 90), np.ones(60), mode="valid").argmax()) + 30
    scale = image.width()/640
    result = []
    for x in centers:
        size = round(62*scale)
        face = top.copy(round((x-31)*scale), round((y-31)*scale), size, size)
        icon = QPixmap(112, 112)
        icon.fill(Qt.transparent)
        with QPainter(icon) as painter:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
            mask = QPainterPath()
            mask.addEllipse(0, 0, 112, 112)
            painter.setClipPath(mask)
            painter.drawImage(icon.rect(), face)
        icon.setDevicePixelRatio(2)
        result.append(icon)
    return result


def skill_table(callback):
    grid = table(["角色", "排轴原名", "默认国服名", "手动纠正"])
    grid.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    grid.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                         | QAbstractItemView.SelectedClicked)
    grid.itemChanged.connect(callback)
    return grid


def fill_skills(grid, keys, library):
    with QSignalBlocker(grid):
        grid.setRowCount(len(keys))
        for row, (role, skill) in enumerate(keys):
            default = default_skill(role, skill)
            manual = library.overrides.get(role, {}).get(skill, "")
            for col, text in enumerate((display_name(role), skill, default or "待核对", manual)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if col < 3:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                else:
                    item.setData(Qt.UserRole, (role, skill))
                grid.setItem(row, col, item)


def store_correction(grid, item, library):
    role, skill = item.data(Qt.UserRole)
    try:
        library.set_translation(role, skill, item.text())
    except (OSError, ValueError) as exc:
        QMessageBox.warning(grid, "自动保存失败", str(exc))
    value = library.overrides.get(role, {}).get(skill, "")
    with QSignalBlocker(grid):
        item.setText(value)
        item.setToolTip(value)


class PairDialog(QDialog):
    def __init__(self, library, keys, parent=None):
        super().__init__(parent)
        self.library = library
        self.options = {}
        for role, key in keys:
            self.options.setdefault(role, []).append(key)
        self.setWindowTitle("共槽技能管理")
        self.resize(820, 500)
        layout = QVBoxLayout(self)
        layout.addWidget(label("选择同一角色的两个技能，也可直接输入技能名。保存后对所有方案生效。"))
        self.grid = table(["角色", "技能 A", "技能 B", "操作"])
        self.grid.verticalHeader().setDefaultSectionSize(40)
        self.grid.horizontalHeader().setSectionResizeMode(0, QHeaderView.Fixed)
        self.grid.setColumnWidth(0, 160)
        self.grid.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.grid.setColumnWidth(3, 72)
        layout.addWidget(self.grid)
        bar = QHBoxLayout()
        bar.addWidget(button("新增一组", self.add_pair))
        bar.addWidget(button("恢复默认", lambda: self.populate(DEFAULT_PAIRS)))
        bar.addStretch()
        bar.addWidget(button("取消", self.reject))
        bar.addWidget(button("保存", self.save))
        layout.addLayout(bar)
        self.populate(library.pairs)

    def populate(self, pairs):
        self.grid.setRowCount(0)
        for pair in pairs:
            self.add_pair(*pair)
        self.grid.scrollToTop()

    def add_pair(self, role=None, left="", right=""):
        row = self.grid.rowCount()
        self.grid.insertRow(row)
        character = QComboBox()
        for key in self.options:
            character.addItem(display_name(key), key)
        if role and role not in self.options:
            character.addItem(display_name(role), role)
        if role:
            character.setCurrentIndex(character.findData(role))
        self.grid.setCellWidget(row, 0, character)
        def remove():
            self.grid.removeRow(self.grid.indexAt(character.pos()).row())

        self.grid.setCellWidget(row, 3, button("删除", remove))
        fields = [QComboBox(), QComboBox()]
        for col, field in enumerate(fields, 1):
            field.setEditable(True)
            field.setInsertPolicy(QComboBox.NoInsert)
            self.grid.setCellWidget(row, col, field)

        def refresh(values=("", "")):
            role = character.currentData()
            for field, value in zip(fields, values):
                field.clear()
                for key in self.options.get(role, []):
                    field.addItem(skill_name(role, key, self.library.overrides), key)
                field.setCurrentIndex(field.findData(value))
                if value and field.currentIndex() < 0:
                    field.setEditText(value)

        character.currentIndexChanged.connect(lambda _: refresh())
        refresh((left, right))
        self.grid.selectRow(row)
        self.grid.scrollToBottom()

    def save(self):
        pairs = []
        for row in range(self.grid.rowCount()):
            role, *fields = (self.grid.cellWidget(row, col) for col in range(3))
            pair = [role.currentData()]
            for field in fields:
                text = field.currentText().strip()
                index = field.currentIndex()
                if index < 0 or field.itemText(index) != text:
                    index = field.findText(text)
                pair.append(field.itemData(index) if index >= 0 else text)
            pairs.append(pair)
        try:
            self.library.set_pairs(pairs)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "无法保存共槽技能", str(exc))
            return
        self.accept()


class MappingDialog(QDialog):
    def __init__(self, library, parent=None):
        super().__init__(parent)
        self.library = library
        self.setWindowTitle("技能映射管理")
        self.resize(860, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索角色、排轴原名或国服技能名")
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.search, 1)
        self.role = QComboBox()
        self.role.addItem("全部角色", None)
        self.keys, self.used, failed = library.mapping_keys()
        for role in dict.fromkeys(r for r, _ in self.keys):
            self.role.addItem(display_name(role), role)
        filters.addWidget(self.role)
        self.status = QComboBox()
        self.status.addItems(["全部映射", "已手动纠正", "待核对", "已导入方案使用"])
        filters.addWidget(self.status)
        filters.addWidget(button("共槽技能管理", lambda: PairDialog(library, self.keys, self).exec()))
        layout.addLayout(filters)
        if failed:
            warning = label("无法读取以下方案，使用情况可能不完整：" + "、".join(failed))
            warning.setWordWrap(True)
            layout.addWidget(warning)
        self.grid = skill_table(self.correct)
        self.grid.verticalHeader().setSectionResizeMode(QHeaderView.Fixed)
        self.grid.verticalHeader().setDefaultSectionSize(36)
        fill_skills(self.grid, self.keys, library)
        layout.addWidget(self.grid)
        footer = QHBoxLayout()
        self.count = label()
        footer.addWidget(self.count, 1)
        footer.addWidget(label("双击最后一列修改，清空恢复默认。同一角色的纠正自动保存并跨方案生效。"))
        layout.addLayout(footer)
        self.search.textChanged.connect(self.filter_rows)
        self.status.currentIndexChanged.connect(self.filter_rows)
        self.role.currentIndexChanged.connect(self.filter_rows)
        self.filter_rows()

    def correct(self, item):
        store_correction(self.grid, item, self.library)
        self.filter_rows()

    def filter_rows(self):
        query = "".join(self.search.text().casefold().split())
        selected = self.role.currentData()
        status = self.status.currentText()
        count = 0
        self.grid.setUpdatesEnabled(False)
        try:
            for row, (role, skill) in enumerate(self.keys):
                manual = self.library.overrides.get(role, {}).get(skill)
                default = default_skill(role, skill)
                visible = ((not selected or selected == role)
                           and (status != "已手动纠正" or bool(manual))
                           and (status != "待核对" or not (manual or default))
                           and (status != "已导入方案使用" or (role, skill) in self.used))
                if visible and query:
                    terms = (role, display_name(role), skill, default or "", manual or "")
                    visible = any(query in "".join(t.casefold().split()) for t in terms)
                self.grid.setRowHidden(row, not visible)
                count += int(visible)
        finally:
            self.grid.setUpdatesEnabled(True)
        self.count.setText(f"匹配 {count} 项" if count else "无匹配项")


class SpiralTeamSummary(QWidget):
    """两段战斗共用一支队伍，仅无方案时允许在这里选队。"""
    def __init__(self, form, library):
        super().__init__(form)
        self.config = form.config
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 14)
        self.heading = label()
        self.heading.setStyleSheet("font-size: 16px; font-weight: 600")
        header = QHBoxLayout()
        header.addWidget(self.heading, 1)
        from daily_stamina import TEAM_OPTIONS
        self.team = QComboBox()
        self.team.setAccessibleName("出击队伍")
        self.team.setMinimumWidth(150)
        for team in TEAM_OPTIONS:
            self.team.addItem(f"第 {team} 队" if team.isdigit() else team, team)
        self.team.currentIndexChanged.connect(self.choose_team)
        header.addWidget(self.team)
        layout.addLayout(header)
        from spiral_reminder import SETTING_HINT
        hint = QLabel(SETTING_HINT)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        stages = QHBoxLayout()
        self.stages = {}
        for mode, key in (("道中战斗", "道中战斗方案"), ("Boss 战斗", "战斗方案")):
            stage = self.stages[mode] = label()
            stage.setWordWrap(True)
            stages.addWidget(stage, 1)
            for field in (mode, key):
                form.config_widget_by_key[field].value_changed.connect(self.refresh)
        layout.addLayout(stages)
        self.detail = label()
        self.detail.setWordWrap(True)
        layout.addWidget(self.detail)
        form.layout().insertWidget(0, self)

    def choose_team(self, index):
        if index >= 0 and not self.team.isHidden():
            self.config["_无方案队伍"] = self.team.itemData(index)
            self.refresh()

    def refresh(self):
        from dream_spiral import resolve_plans
        manual = all(self.config.get(mode) != "战斗方案" for mode in self.stages)
        self.team.setVisible(manual)
        if manual:
            with QSignalBlocker(self.team):
                self.team.setCurrentIndex(self.team.findData(self.config.get("_无方案队伍", "当前队伍")))
        for mode, key in (("道中战斗", "道中战斗方案"), ("Boss 战斗", "战斗方案")):
            value = self.config.get(mode)
            if value == "战斗方案":
                value = self.config.get(key, NO_PLAN)
            self.stages[mode].setText(f"{mode[:-2]} · {value}")
        try:
            team, members, _ = resolve_plans(self.config, self.library)
        except (OSError, ValueError) as exc:
            self.heading.setText("出击队伍 · 需要检查")
            self.detail.setText(str(exc))
            return
        choice = f"第 {team} 队" if team.isdigit() else team
        self.heading.setText("出击队伍" if manual else f"出击队伍 · {choice}")
        self.detail.setText("  /  ".join(members) if members else "启用任一战斗方案后，按方案选择队伍。")


class SpiralFormFilter(QObject):
    # ok-script 按需创建任务表单，切换回任务时重新读取方案页的绑定。
    def eventFilter(self, form, event):
        if event.type() == QEvent.Type.Show and form.objectName() == "scrollContents":
            from ok.ui.qt.tasks.config_form import ConfigForm
            if isinstance(form, ConfigForm) and "道中战斗方案" in form.config_widget_by_key:
                summary = form.findChild(SpiralTeamSummary)
                if summary is None:
                    summary = SpiralTeamSummary(form, self.parent().library)
                summary.refresh()
        return False


class BattlePlanTab(QWidget):
    name = "战斗方案"
    icon = "gamepad"
    add_after_default_tabs = True

    def __init__(self, directory=PLAN_DIR):
        super().__init__()
        self.setObjectName("battlePlan")
        self.setStyleSheet("""
            #battlePlan QPushButton, #battlePlan QComboBox, #battlePlan QLineEdit {
                min-height: 27px; padding: 1px 8px; border-radius: 5px;
                border: 1px solid rgba(128,138,152,95);
            }
            #battlePlan QPushButton:hover {background: rgba(68,146,202,35)}
            #battlePlan QPushButton#importAxis {background: #126ca2; color: white; font-weight: 600}
            #battlePlan QTableWidget {border: none}
            #battlePlan QTableWidget::item {padding: 3px}
            #battlePlan QTabBar::tab {min-width: 105px; padding: 7px}
            #battlePlan QTabBar::tab:selected {border-bottom: 2px solid #388cc2}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(9)
        title = label("战斗方案")
        title.setStyleSheet("font-size: 20px; font-weight: 600")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(button("技能映射管理", self.manage_skills))
        self.website = button("打开排轴网站", self.open_website)
        self.website.setToolTip(f"使用默认浏览器打开 {AXLE_URL}")
        header.addWidget(self.website)
        root.addLayout(header)
        try:
            self.library = Library(directory)
            self.form_filter = SpiralFormFilter(self)
            QApplication.instance().installEventFilter(self.form_filter)
        except (OSError, ValueError) as exc:
            root.addWidget(label(f"方案索引读取失败，请检查 {directory} 下的 plans.json。\n{exc}"))
            root.addStretch()
            return

        top = QHBoxLayout()
        self.picker = QComboBox()
        self.picker.activated.connect(lambda i: self.open_plan(self.picker.itemText(i)))
        top.addWidget(self.picker, 1)
        add = button("导入 JPG", lambda: self.browse(False))
        add.setObjectName("importAxis")
        top.addWidget(add)
        self.replace = button("替换 JPG", lambda: self.browse(True))
        top.addWidget(self.replace)
        self.copy = button("复制", self.duplicate)
        self.remove = button("删除", self.delete)
        top.addWidget(self.copy)
        top.addWidget(self.remove)
        root.addLayout(top)

        fields = QHBoxLayout()
        self.title = QLineEdit()
        self.title.setMaxLength(60)
        self.title.setPlaceholderText("输入方案名称，或导入 JPG 自动填写")
        self.title.editingFinished.connect(self.rename)
        self.team = QComboBox()
        self.team.addItems(["当前队伍", *(f"第 {i} 队" for i in range(1, 21))])
        self.team.activated.connect(lambda: self.persist(self.current))
        fields.addWidget(label("方案名称"))
        fields.addWidget(self.title, 1)
        fields.addWidget(label("游戏队伍"))
        fields.addWidget(self.team)
        root.addLayout(fields)

        self.help_text = label("请导入 HBR Axle Tool 导出的 JPG 原图，截图和压缩图可能丢失排轴数据。")
        self.help_text.setWordWrap(True)
        root.addWidget(self.help_text)
        self.roster = QWidget()
        lineup = QHBoxLayout(self.roster)
        lineup.setContentsMargins(0, 4, 0, 4)
        self.members = []
        for i in range(6):
            column = QVBoxLayout()
            icon, member = label(), label()
            icon.setFixedHeight(56)
            for widget in (icon, member):
                widget.setAlignment(Qt.AlignCenter)
                column.addWidget(widget)
            lineup.addLayout(column)
            self.members.append((icon, member))
        root.addWidget(self.roster)

        self.tabs = QTabWidget()
        self.steps = table(["回合", "前排 · 左", "前排 · 中", "前排 · 右", "确认"])
        self.steps.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.steps.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.steps.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.steps.horizontalHeader().sectionResized.connect(self.steps.resizeRowsToContents)
        self.tabs.addTab(self.steps, "行动预览")
        panel = QWidget()
        body = QVBoxLayout(panel)
        hint = label("编辑最后一列可纠正译名，清空可恢复默认。自动保存，对所有方案的同一角色和技能生效。")
        hint.setWordWrap(True)
        body.addWidget(hint)
        self.skills = skill_table(self.correct)
        body.addWidget(self.skills)
        self.tabs.addTab(panel, "国服技能名")
        root.addWidget(self.tabs, 1)
        self.open_plan(next(iter(self.library.plans), None))

    def open_website(self):
        if not QDesktopServices.openUrl(QUrl(AXLE_URL)):
            QMessageBox.warning(self, "无法打开浏览器", f"请在浏览器中打开 {AXLE_URL}")

    def open_plan(self, name):
        self.current = name
        self.picker.clear()
        self.picker.addItems(list(self.library.plans))
        self.picker.setCurrentText(name or "")
        self.title.setText(name or "")
        self.team.setCurrentIndex(self.library.plans[name]["team"] if name else 0)
        self.axis = self.raw = None
        self.help_text.setText("导入 HBR Axle Tool 的 JPG 原图即可新建方案。修改会自动保存。")
        if name:
            try:
                self.raw = self.library.load(name)
                self.axis = read_jpg(self.raw)
            except (ValueError, OSError) as exc:
                self.help_text.setText(f"读取失败，请替换 JPG。{exc}")
        for w in (self.title, self.team, self.copy):
            w.setEnabled(bool(self.axis))
        for w in (self.remove, self.replace):
            w.setEnabled(bool(name))
        self.tabs.setCurrentIndex(0)
        self.roster.setVisible(bool(self.axis))
        self.help_text.setVisible(not self.axis)
        self.tabs.setVisible(bool(self.axis))
        if not self.axis:
            return
        icons = portraits(self.raw)
        for i, (role, style, _) in enumerate(self.axis.team):
            icon, member = self.members[i]
            if icons:
                icon.setPixmap(icons[i])
            else:
                icon.setText(str(i+1))
            member.setText(display_name(role))
            for w in (member, icon):
                w.setToolTip(f"{role} · {style}")
        keys = dict.fromkeys((role, skill_key(skill)) for role, skill in self.axis.skills)
        fill_skills(self.skills, keys, self.library)
        self.skill_count()
        self.preview()

    def unique(self, base):
        name = base
        i = 2
        while name in self.library.plans or name == NO_PLAN:
            name = f"{base} ({i})"
            i += 1
        return name

    def browse(self, replace):
        path, _ = QFileDialog.getOpenFileName(self, "导入 HBR Axle Tool 原图", "", "JPG 排轴 (*.jpg *.jpeg)")
        if path:
            try:
                self.assign(Path(path).read_bytes(), replace)
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "无法导入", str(exc))

    def assign(self, raw, replace=False):
        axis = read_jpg(raw)
        name = self.current if replace else self.unique(axis.title[:50] or "新方案")
        self.persist(name, raw, create=not replace, team=self.team.currentIndex() if replace else 0)

    def duplicate(self):
        self.persist(self.unique(self.current[:50] + " 副本"), self.raw, create=True)

    def rename(self):
        if self.current and self.title.text() != self.current:
            self.persist(self.title.text().strip())

    def persist(self, name, raw=None, create=False, team=None):
        previous = None if create else self.current
        team = self.team.currentIndex() if team is None else team
        try:
            self.library.save(previous, name, team, raw if raw is not None else self.raw, self.library.overrides)
        except (ValueError, OSError) as exc:
            self.title.setText(self.current or "")
            self.team.setCurrentIndex(self.library.plans[self.current]["team"] if self.current else 0)
            QMessageBox.warning(self, "自动保存失败", str(exc))
            return False
        if previous != name:
            self.update_tasks(previous, name)
        if previous != name or raw is not None:
            self.open_plan(name)
        else:
            self.title.setText(name)
        return True

    def manage_skills(self):
        dialog = MappingDialog(self.library, self)
        dialog.exec()
        dialog.deleteLater()
        if self.axis:
            keys = dict.fromkeys((r, skill_key(s)) for r, s in self.axis.skills)
            fill_skills(self.skills, keys, self.library)
            self.preview()
            self.skill_count()

    def correct(self, item):
        store_correction(self.skills, item, self.library)
        self.preview()
        self.skill_count()

    def skill_count(self):
        missing = sum(self.skills.item(i, 2).text() == "待核对" and not self.skills.item(i, 3).text().strip()
                      for i in range(self.skills.rowCount()))
        self.tabs.setTabText(1, f"国服技能名 · {missing} 待核对" if missing else f"国服技能名 · {self.skills.rowCount()}")

    def preview(self):
        axis = self.axis
        self.tabs.setTabText(0, f"行动预览   {len(axis.steps)} 行 · {sum(s.enter for s in axis.steps)} 次确认")
        self.steps.clearSpans()
        self.steps.setRowCount(len(axis.steps))
        for i, s in enumerate(axis.steps):
            cells = []
            for m in s.moves:
                text = "—"
                if m.skill:
                    text = display_name(m.role) + "\n" + skill_name(m.role, m.skill, self.library.overrides)
                    if m.target:
                        text += " → " + display_name(m.target)
                cells.append(text)
            confirm = "Enter" if s.enter else "—"
            if s.start_od and not s.enter:
                cells[0] = f"前置超频 · O → {s.start_od}"
            elif s.start_od:
                confirm = f"Enter → O\n后置 OD{s.start_od}"
            for j, text in enumerate(("\n".join(filter(None, (s.turn, s.od_label))) or "特殊行动",
                                      *cells, confirm)):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                item.setTextAlignment(Qt.AlignCenter)
                self.steps.setItem(i, j, item)
            if s.start_od and not s.enter:
                self.steps.setSpan(i, 1, 1, 3)
        self.steps.resizeRowsToContents()

    def delete(self):
        if QMessageBox.question(self, "删除方案", f"删除「{self.current}」？原始下载文件和全局纠错将保留。") != QMessageBox.Yes:
            return
        try:
            self.library.delete(self.current)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "无法删除", str(exc))
            return
        self.update_tasks(self.current, NO_PLAN)
        self.open_plan(next(iter(self.library.plans), None))

    def update_tasks(self, previous, name):
        # 框架的下拉控件会复制 options，已打开的任务表单也要刷新。
        from ok.ui.qt.tasks.config_editors import DropDownEditor
        options = [NO_PLAN, *self.library.plans]
        keys = ("战斗方案", "道中战斗方案")
        for task in getattr(getattr(self, "executor", None), "onetime_tasks", []):
            for key in keys:
                if key in (getattr(task, "config_type", None) or {}):
                    task.config_type[key]["options"] = options
                    if previous and task.config and task.config.get(key) == previous:
                        task.config[key] = name
        for editor in self.window().findChildren(DropDownEditor):
            if editor.key in keys:
                editor.options = options
                with QSignalBlocker(editor.combo_box):
                    editor.combo_box.clear()
                    editor.combo_box.addItems(options)
                editor.update_value()
