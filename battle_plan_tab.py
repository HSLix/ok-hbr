"""ok-script 侧栏的战斗方案编辑页。"""
from pathlib import Path

from PySide6.QtCore import Qt, QEvent, QObject, QSignalBlocker, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QImage, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QInputDialog, QListWidget, QListWidgetItem, QMenu, QStyle, QStyledItemDelegate, QTabWidget, QToolButton,
    QVBoxLayout, QWidget, QWidgetAction,
)

from battle_plan import (AxisImportError, DEFAULT_PAIRS, Library, NO_PLAN, PLAN_DIR, default_skill, display_name, phase_preview,
                         read_jpg, skill_key, skill_name)


from battle_editor import AXLE_URL, BattleEditor, runtime, save_jpg
from battle_controls import BattleControls


TEAM_ORDER = "按游戏队伍圆点从左往右数，最左边是第 1 队。"
BOSS_HINT = "强烈建议配置一套既能应对单体 BOSS，也能应对群体 BOSS 的战斗方案。"
TEAM_NAMES = ["当前队伍（不切换）", *(f"第 {i} 队" for i in range(1, 21))]
TARGET_HINT = ("双敌选左、右，三敌选左、中、右。队友按换位后的头像选择。"
               "指定目标仍在试用，索敌可能不稳定。建议优先使用群体技能或无需选目标的增益、减益技能。")


def compatibility(axis):
    targets = sum(bool(m.target) for s in axis.steps for m in s.moves)
    forms = [str(i) for i, s in enumerate(axis.steps, 1) if any(m.form for m in s.moves)]
    lines = []
    if forms:
        lines.append(f"第 {'、'.join(forms)} 行包含切换形态，方案无法执行。")
    if targets:
        lines.append(f"共 {targets} 处指定目标。{TARGET_HINT}")
    return "\n".join(lines)


def label(text=""):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    return widget


def button(text, callback):
    widget = QPushButton(text)
    widget.clicked.connect(lambda: callback())
    return widget


def split_button(title, primary, alternative, secondary):
    widget = QToolButton()
    widget.setText(title)
    widget.setPopupMode(QToolButton.MenuButtonPopup)
    widget.clicked.connect(lambda: primary())
    menu = QMenu(widget)
    menu.addAction(alternative, secondary)
    widget.setMenu(menu)
    widget.setMinimumHeight(31)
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


class ImportErrorDialog(QDialog):
    def __init__(self, parent, path, error):
        super().__init__(parent)
        self.setObjectName("importError")
        self.setWindowTitle("无法导入排轴")
        dark = self.palette().window().color().lightness() < 128
        red = "#ffaaaa" if dark else "#b42331"
        self.error_fill = QColor("#432e32" if dark else "#fff1f1")
        self.focus_fill = QColor("#613438" if dark else "#ffdcdc")
        surface = "#292929" if dark else "#ffffff"
        self.setStyleSheet(f"""
            #importError {{ background: {'#202020' if dark else '#f5f6f8'} }}
            #importError QLabel#heading {{font-size: 21px; font-weight: 600}}
            #importError QLabel#count {{color: {red}; background: rgba(220,50,60,24);
                padding: 4px 10px; border-radius: 10px; font-weight: 600}}
            #importError QTableWidget {{background: {surface}; border: 1px solid rgba(128,138,152,60);
                border-radius: 8px; outline: none; font-size: 13px}}
            #importError QTableWidget::item {{padding: 6px 3px}}
            #importError QHeaderView::section {{background: {surface}; border: none;
                border-bottom: 1px solid rgba(128,138,152,65); padding: 10px 2px; font-weight: 600}}
            #importError QTableWidget::item:selected {{background: {self.focus_fill.name()}; color: {red}}}
            #importError QTableWidget#issues::item {{padding: 10px; border-bottom: 1px solid rgba(128,138,152,35); border-left: 3px solid transparent}}
            #importError QTableWidget#issues::item:selected {{border-left: 3px solid {red}}}
            #importError QPushButton {{padding: 5px 18px; border-radius: 5px; background: {surface};
                border: 1px solid rgba(128,138,152,85)}}
            #importError QPushButton:hover {{background: rgba(128,138,152,35)}}
            #importError QPushButton#closeError {{background: #0067b8; color: white; min-width: 72px}}
            #importError QPushButton#closeError:hover {{background: #1676c4}}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(14)
        header = QHBoxLayout()
        title = label("无法导入排轴")
        title.setObjectName("heading")
        header.addWidget(title)
        header.addStretch()
        layout.addLayout(header)
        info = label(Path(path).name)
        info.setWordWrap(True)
        layout.addWidget(info)
        if isinstance(error, AxisImportError):
            count = label(f"{len(error.errors)} 处问题")
            count.setObjectName("count")
            header.addWidget(count)
            info.setText(f"{Path(path).name}  ·  点击问题定位红色行，在排轴网站修改后重新导出。")
            panels = QHBoxLayout()
            panels.setSpacing(16)
            layout.addLayout(panels, 1)
            self.rows = table(["原图位置", "阶段", "左", "中", "右"])
            self.issues = table(["问题与修改建议"])
            self.issues.setObjectName("issues")
            for grid, stretch in ((self.rows, 2), (self.issues, 1)):
                grid.setAlternatingRowColors(False)
                grid.setSelectionMode(QAbstractItemView.SingleSelection)
                grid.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
                grid.verticalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
                grid.horizontalHeader().sectionResized.connect(grid.resizeRowsToContents)
                panels.addWidget(grid, stretch)
            self.rows.setSelectionMode(QAbstractItemView.NoSelection)
            self.rows.setRowCount(len(error.rows))
            self.issues.setRowCount(len(error.errors))
            self.locations = []
            for row, (where, phase) in enumerate(error.rows.items()):
                reason = error.errors.get(where)
                location = where.replace(" 第 ", "\n第 ")
                for col, text in enumerate([location, *phase_preview(phase)]):
                    item = QTableWidgetItem(text)
                    item.setTextAlignment(Qt.AlignCenter)
                    item.setToolTip(reason or text)
                    if reason:
                        item.setForeground(QColor(red))
                        item.setBackground(self.error_fill)
                    self.rows.setItem(row, col, item)
                if reason:
                    issue = QTableWidgetItem(f"{where}\n{reason}")
                    issue.setToolTip(reason)
                    self.issues.setItem(len(self.locations), 0, issue)
                    self.locations.append(row)
            self.issues.currentCellChanged.connect(self.locate)
            self.issues.cellClicked.connect(self.locate)
            self.rows.cellClicked.connect(self.show_issue)
            self.issues.selectRow(0)
            area = self.screen().availableGeometry()
            self.resize(min(1120, int(area.width()*.93)), min(710, int(area.height()*.87)))
        else:
            message = label(str(error))
            message.setWordWrap(True)
            layout.addWidget(message)
            self.setMinimumWidth(420)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(button("打开排轴网站", lambda: QDesktopServices.openUrl(QUrl(AXLE_URL))))
        close = button("关闭", self.reject)
        close.setObjectName("closeError")
        close.setDefault(True)
        footer.addWidget(close)
        layout.addLayout(footer)

    def locate(self, index):
        if index >= 0:
            row = self.locations[index]
            self.rows.setCurrentCell(row, 0)
            for r in self.locations:
                for col in range(self.rows.columnCount()):
                    self.rows.item(r, col).setBackground(self.focus_fill if r == row else self.error_fill)
            self.rows.scrollToItem(self.rows.item(row, 0), QAbstractItemView.PositionAtCenter)

    def show_issue(self, row, col):
        if row in self.locations:
            index = self.locations.index(row)
            self.issues.selectRow(index)
            self.issues.scrollToItem(self.issues.item(index, 0))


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
        layout.addWidget(label("同名双属性技能请保留属性后缀，例如「最高潮！青春登台-冰」和「最高潮！青春登台-雷」。"))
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
        layout.addWidget(label(TEAM_ORDER))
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


OD_COLORS = {
    "OD1": ("#ffe6f1", "#a82261", "#ed569f"),
    "OD2": ("#d6f8f0", "#07695c", "#19bd9b"),
    "OD3": ("#fff2ba", "#805600", "#f1bb17"),
}


def short_name(name):
    return name.replace("・", "·").split("·")[0].strip() if len(name) > 7 else name


def turn_badge(step):
    turn = step.turn.split()[-1] if step.turn else ""
    od, _, bonus = step.od.partition("/Bonus")
    if od:
        detail = f"B{bonus}" if bonus else ("后置" if step.enter else "前置")
        return od, " · ".join(filter(None, (turn, detail)))
    if step.od_boundary:
        return "普通回合", turn + " · 分界"
    return turn or "特殊行动", ""


WARNING_ROLE = Qt.UserRole + 1


class ActionDelegate(QStyledItemDelegate):
    """Keep full text in the model for tooltips and accessibility."""

    def paint(self, painter, option, index):
        painter.save()
        painter.setClipRect(option.rect)
        painter.setRenderHint(QPainter.Antialiasing)
        palette = option.palette
        rect = option.rect
        selected = option.state & QStyle.State_Selected
        painter.fillRect(rect, palette.base())
        table = self.parent()
        active = getattr(table, "active", None)
        start = index.row() == getattr(table.verticalHeader(), "start_row", -1)
        if index.row() == getattr(table, "failed", None):
            painter.fillRect(rect, QColor(210, 64, 44, 48))
        elif active and active[0] == index.row():
            painter.fillRect(rect, QColor(36, 146, 227, 85 if index.column() == active[1] else 35))
        elif start:
            painter.fillRect(rect, QColor(255, 175, 32, 48))
        elif index.row() in getattr(table, "completed", ()):
            painter.fillRect(rect, QColor(22, 169, 109, 18))
        if start:
            accent = QColor("#d88313")
            painter.fillRect(rect.left(), rect.top(), rect.width(), 2, accent)
            painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, accent)
        elif selected:
            painter.fillRect(rect, QColor(40, 150, 235, 38))
            if index.column() == 0:
                painter.fillRect(rect.left(), rect.top(), 3, rect.height(), QColor("#218cdf"))
        painter.fillRect(rect.left(), rect.bottom(), rect.width(), 1, QColor(128, 144, 160, 37))
        if index.data(WARNING_ROLE) and option.state & QStyle.State_MouseOver:
            painter.fillRect(rect.adjusted(1, 2, -1, -2), QColor(255, 165, 0, 65))
        area = rect.adjusted(10, 0, -6, 0)
        font = option.font
        font.setPixelSize(13)
        painter.setFont(font)
        muted = palette.text().color()
        muted.setAlpha(170)
        text = index.data()
        if index.column() == 0:
            badge, text = index.data(Qt.UserRole)
            colors = OD_COLORS.get(badge)
            bg, fg, dot = colors or (("#efeaff", "#7152af", None) if badge == "特殊行动"
                                     else ("#edf3fa", "#496789", None))
            width = painter.fontMetrics().horizontalAdvance(badge) + (32 if dot else 18)
            pill = area.adjusted(0, 11, width - area.width(), -11)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(bg))
            painter.drawRoundedRect(pill, 12 if dot else 6, 12 if dot else 6)
            if dot:
                painter.setBrush(QColor(dot))
                painter.drawEllipse(pill.left()+9, pill.top()+8, 8, 8)
                pill.adjust(13, 0, 0, 0)
            painter.setPen(QColor(fg))
            painter.drawText(pill, Qt.AlignCenter, badge)
            area.setLeft(pill.right()+9)
        elif index.column() == 4:
            level = index.data(Qt.UserRole)
            if level:
                bg, fg, _ = OD_COLORS[f"OD{level}"]
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(bg))
                painter.drawRoundedRect(rect.adjusted(4, 3, -4, -3), 6, 6)
                painter.setPen(QColor(fg))
            else:
                painter.setPen(muted)
            painter.drawText(rect, Qt.AlignCenter, "↵" if text == "Enter" else text)
            painter.restore()
            return
        elif "\n" in text:
            role, text, *_ = text.split("\n")
            role = short_name(role)
            if index.data(WARNING_ROLE):
                text = "⚠ " + text
            painter.setPen(muted)
            if area.width() < 175:
                # Narrow windows keep the full column width for the skill.
                painter.drawText(area.adjusted(0, 1, 0, -23), Qt.AlignVCenter,
                                 painter.fontMetrics().elidedText(role, Qt.ElideRight, area.width()))
                area.adjust(0, 19, 0, 0)
            else:
                painter.drawText(area, Qt.AlignVCenter, painter.fontMetrics().elidedText(role, Qt.ElideRight, 64))
                area.adjust(70, 0, 0, 0)
        font.setPixelSize(14)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(muted if text == "—" else palette.text().color())
        painter.drawText(area, Qt.AlignVCenter, painter.fontMetrics().elidedText(text, Qt.ElideRight, area.width()))
        painter.restore()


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
            #battlePlan QToolButton#importAxis {border-radius:5px;background: #126ca2; color: white; font-weight: 600}
            #battlePlan QToolButton#importAxis::menu-button {width:24px; border-left:1px solid #579bc3}
            #battlePlan QToolButton#importAxis:hover {background:#187fb9}
            #battlePlan QTableWidget {border: none}
            #battlePlan QTableWidget::item {padding: 3px}
            #battlePlan #details, #battlePlan QListWidget {
                background: palette(base); border: 1px solid rgba(128,144,160,40); border-radius: 9px;
            }
            #battlePlan #planName {font-size: 18px; font-weight: 600; border-color: transparent; background: transparent}
            #battlePlan #planName:focus {border-color: #388cc2}
            #battlePlan QTabWidget::pane {border: none}
            #battlePlan QTabBar::tab {background: transparent; border: none;min-width: 105px; padding: 7px}
            #battlePlan QTabBar::tab:selected {border-bottom: 2px solid #388cc2}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 14, 20, 14)
        root.setSpacing(9)
        title = label("战斗方案")
        title.setStyleSheet("font-size: 20px; font-weight: 600")
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(button("使用教程", self.guide))
        advanced = QPushButton("高级设置")
        menu = QMenu(advanced)
        menu.addAction("技能映射管理", self.manage_skills)
        menu.addAction("共槽技能管理", self.manage_pairs)
        menu.addSeparator()
        self.website = menu.addAction("在浏览器打开排轴网站", self.open_website)
        advanced.setMenu(menu)
        header.addWidget(advanced)
        root.addLayout(header)
        try:
            self.library = Library(directory)
            self.drafts = Library(Path(directory) / "drafts")
            self.browser = None
            self.form_filter = SpiralFormFilter(self)
            QApplication.instance().installEventFilter(self.form_filter)
        except (OSError, ValueError) as exc:
            root.addWidget(label(f"方案索引读取失败，请检查 {directory} 下的 plans.json。\n{exc}"))
            root.addStretch()
            return

        self.setAcceptDrops(True)
        self.welcome = QWidget()
        intro = QVBoxLayout(self.welcome)
        intro.setSpacing(16)
        intro.addStretch()
        heading = label("创建你的第一个战斗方案")
        heading.setStyleSheet("font-size: 19px; font-weight: 600")
        intro.addWidget(heading)
        intro.addWidget(label("在编辑器中安排站位和技能，再点击「同步至方案」生成草稿。"))
        first = button("＋ 新建方案", lambda: self.web_edit(None))
        first.setStyleSheet("background:#126ca2;color:white;font-weight:600")
        first.setMinimumHeight(42)
        intro.addWidget(first)
        intro.addWidget(button("从 JPG 导入", lambda: self.browse(False)))
        intro.addWidget(label("也可以将排轴网站导出的 JPG 原图拖到这里。"))
        hint = label(TARGET_HINT)
        hint.setWordWrap(True)
        intro.addWidget(hint)
        intro.addStretch()
        root.addWidget(self.welcome, 1)

        self.editor = QWidget()
        root.addWidget(self.editor, 1)
        columns = QHBoxLayout(self.editor)
        columns.setContentsMargins(0, 0, 0, 0)
        sidebar = QVBoxLayout()
        columns.addLayout(sidebar)
        add = split_button("＋ 新建方案", lambda: self.web_edit(None), "从 JPG 导入", lambda: self.browse(False))
        add.setObjectName("importAxis")
        add.setFixedWidth(174)
        add.setToolTip("打开排轴编辑器，或点右侧箭头从 JPG 导入")
        sidebar.addWidget(add)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索方案")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(174)
        self.search.textChanged.connect(self.filter_plans)
        sidebar.addWidget(self.search)
        self.picker = QListWidget()
        self.plan_items = {}
        self.picker.setAccessibleName("我的方案")
        self.picker.setFixedWidth(174)
        self.picker.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.picker.setStyleSheet("""
            QListWidget::item {padding: 10px 8px; margin: 4px; border-left: 3px solid transparent}
            QListWidget::item:selected {background: rgba(45,145,215,35); color: palette(text); border-left-color: #218cdf}
        """)
        self.picker.currentItemChanged.connect(self.select_plan)
        sidebar.addWidget(self.picker)
        details = QWidget()
        details.setObjectName("details")
        details.setAttribute(Qt.WA_StyledBackground)
        columns.addWidget(details, 1)
        root = QVBoxLayout(details)
        root.setContentsMargins(10, 10, 10, 6)
        fields = QHBoxLayout()
        self.title = QLineEdit()
        self.title.setMaxLength(60)
        self.title.editingFinished.connect(self.rename)
        self.title.setObjectName("planName")
        self.title.setAccessibleName("方案名称")
        self.title.setToolTip("点击编辑方案名称")
        self.title.textChanged.connect(lambda text: self.title.setMaximumWidth(
            min(300, max(115, self.title.fontMetrics().horizontalAdvance(text) + 30))))
        fields.addWidget(self.title, 2)
        edit = button("\ue70f", self.title.setFocus)
        edit.setStyleSheet("font-family: 'Segoe MDL2 Assets'; font-size: 14px")
        edit.setAccessibleName("编辑方案名称")
        edit.setToolTip("编辑方案名称")
        edit.clicked.connect(self.title.selectAll)
        fields.addWidget(edit)
        fields.addSpacing(8)
        fields.addWidget(label("游戏队伍"))
        self.team = QComboBox()
        self.team.setAccessibleName("游戏队伍绑定")
        self.team.addItems(TEAM_NAMES)
        self.team.activated.connect(lambda: self.persist(self.current))
        fields.addWidget(self.team)
        self.team_hint = QToolButton()
        self.team_hint.setText("ⓘ")
        self.team_hint.setAccessibleName("游戏队伍绑定说明")
        self.team_hint.setCursor(Qt.PointingHandCursor)
        self.team_hint.setFixedSize(28, 28)
        self.team_hint.setStyleSheet("""
            QToolButton {font-size: 17px; background: transparent; border: none; border-radius: 14px}
            QToolButton:hover, QToolButton:focus, QToolButton:pressed {
                color: #218cdf; background: rgba(33,140,223,25);
            }
            QToolButton::menu-indicator {image: none; width: 0px}
        """)
        popup = QMenu(self.team_hint)
        popup.setStyleSheet("QMenu {background: palette(base); border: 1px solid rgba(128,144,160,85); border-radius: 8px}")
        content = QWidgetAction(popup)
        self.binding_info = label()
        self.binding_info.setStyleSheet("padding: 12px; color: palette(text)")
        content.setDefaultWidget(self.binding_info)
        popup.addAction(content)
        self.team_hint.setMenu(popup)
        self.team_hint.setPopupMode(QToolButton.InstantPopup)
        fields.addWidget(self.team_hint)
        fields.addStretch(1)
        self.draft_tools = QWidget()
        tools = QHBoxLayout(self.draft_tools)
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(3)
        self.undo, self.redo = QToolButton(), QToolButton()
        for widget, icon, title, shortcut in (
            (self.undo, "\ue7a7", "撤销", "Ctrl+Z"), (self.redo, "\ue7a6", "重做", "Ctrl+Y")
        ):
            widget.setText(icon)
            widget.setAccessibleName(title)
            widget.setToolTip(f"{title} ({shortcut})")
            key = QShortcut(shortcut, self)
            key.activated.connect(widget.click)
            widget.setFixedSize(30, 30)
            widget.setStyleSheet("""
                QToolButton {font-family: 'Segoe MDL2 Assets'; font-size: 16px; border: none; border-radius: 5px}
                QToolButton:hover {background: rgba(68,146,202,35)}
                QToolButton:disabled {color: rgba(128,144,160,100)}
            """)
            tools.addWidget(widget)
        self.undo.clicked.connect(lambda: self.move_history(False))
        self.redo.clicked.connect(lambda: self.move_history(True))
        tools.addSpacing(6)
        self.save = split_button("保存", lambda: self.save_draft(False), "另存为新方案", lambda: self.save_draft(True))
        self.save.setMinimumWidth(78)
        self.save.setToolTip("保存为正式方案，供其他任务使用")
        self.save.setStyleSheet("""
            QToolButton {border-radius: 5px; background: #126ca2; color: white; font-weight: 600}
            QToolButton:hover {background: #187fb9}
            QToolButton:disabled {background: rgba(128,144,160,50); color: palette(mid)}
            QToolButton::menu-button {width: 22px; border-left: 1px solid rgba(128,144,160,90)}
        """)
        tools.addWidget(self.save)
        fields.addWidget(self.draft_tools)
        web = button("编辑", lambda: self.web_edit(self.current))
        fields.addWidget(web)
        more = QPushButton("更多")
        actions = QMenu(more)
        self.replace = actions.addAction("从 JPG 更新", lambda: self.browse(True))
        self.export_original = actions.addAction("导出原始 JPG", self.export_jpg)
        self.copy = actions.addAction("创建副本", self.duplicate)
        actions.addSeparator()
        self.discard_action = actions.addAction("删除草稿", self.discard)
        self.remove = actions.addAction("删除方案", self.delete)
        more.setMenu(actions)
        fields.addWidget(more)
        root.addLayout(fields)

        self.draft_status = QLabel()
        self.draft_status.setWordWrap(True)
        root.addWidget(self.draft_status)
        self.help_text = label()
        self.help_text.setWordWrap(True)
        root.addWidget(self.help_text)
        self.roster = QWidget()
        lineup = QHBoxLayout(self.roster)
        lineup.setContentsMargins(8, 9, 8, 6)
        self.roster.setObjectName("roster")
        self.roster.setAttribute(Qt.WA_StyledBackground)
        self.roster.setStyleSheet("#roster {border-top: 1px solid rgba(128,144,160,42); border-bottom: 1px solid rgba(128,144,160,42)}")
        self.members = []
        for i in range(6):
            if i == 3:
                divider = QWidget()
                divider.setFixedWidth(1)
                divider.setStyleSheet("background: rgba(128,144,160,60)")
                lineup.addWidget(divider)
            if i in (0, 3):
                position = label("前排" if i == 0 else "后排")
                position.setStyleSheet("font-weight: 600")
                lineup.addWidget(position)
            column = QVBoxLayout()
            column.setSpacing(4)
            icon, member = label(), label()
            icon.setFixedHeight(60)
            member.setStyleSheet("font-weight: 600; font-size: 14px")
            for widget in (icon, member):
                widget.setAlignment(Qt.AlignCenter)
                column.addWidget(widget)
            lineup.addLayout(column, 1)
            self.members.append((icon, member))
        root.addWidget(self.roster)

        self.tabs = QTabWidget()
        self.steps = table(["回合", "前排 · 左", "前排 · 中", "前排 · 右", "确认"])
        self.steps.setItemDelegate(ActionDelegate(self.steps))
        self.steps.setMouseTracking(True)
        self.steps.entered.connect(self.hover_step)
        self.steps.viewportEntered.connect(self.steps.viewport().unsetCursor)
        self.steps.clicked.connect(self.show_step_warning)
        self.steps.setAlternatingRowColors(False)
        self.steps.setStyleSheet("QHeaderView::section {background: rgba(128,144,160,22); border: none; padding: 7px}")
        header = self.steps.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.steps.horizontalHeaderItem(4).setTextAlignment(Qt.AlignCenter)
        for col, width in ((0, 170), (4, 60)):
            header.setSectionResizeMode(col, QHeaderView.Fixed)
            header.resizeSection(col, width)
        self.steps.verticalHeader().setDefaultSectionSize(46)
        self.summary = QToolButton()
        self.summary.setStyleSheet("""
            QToolButton { border: none; border-radius: 5px; padding: 4px 8px; color: palette(text) }
            QToolButton:enabled:hover { background: rgba(255,165,0,65) }
        """)
        self.summary.clicked.connect(lambda: QMessageBox.information(self, "方案警告", self.summary.toolTip()))
        self.tabs.setCornerWidget(self.summary)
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
        self.edit_widgets = (edit, add, web, more, self.picker, self.search, self.skills, self.draft_tools, advanced)
        self.controls = BattleControls(self)
        root.addWidget(self.controls)
        self.open_plan(next(iter(self.all_plans()), None))

    def guide(self):
        from ok.ui.qt.kit.dialogs import Dialog

        message = (
            f"<b>{BOSS_HINT}</b>"
            "<p><b>网页编辑</b><br>点击「编辑」打开当前方案。同步后可试跑草稿，保存后其他任务才会使用新版本。</p>"
            "<p><b>① 制作排轴</b><br>打开排轴网站，选择单队阵容和战斗服，逐回合设置技能和换位。</p>"
            "<p><b>② 导出 JPG 原图</b><br>在 HBR Axle Tool 导出单队原图，请勿截图或压缩。已有原图可直接进入下一步。</p>"
            "<p><b>③ 导入方案</b><br>拖入原图或点击「新建方案 → 从 JPG 导入」。更新请点「更多 → 从 JPG 更新」。</p>"
            f"<p><b>④ 绑定游戏队伍</b><br>{TEAM_ORDER}<br>"
            "○　○　●　○　…　从左数第 3 个圆点代表第 3 队。<br>"
            "请核对游戏内的角色和站位，助手不会自动配队。</p>"
            "<p><b>⑤ 在梦幻螺旋中使用</b><br>道中或 Boss 战斗选择「战斗方案」，再选方案名称。两段战斗共用一支队伍。</p>"
            "<p><b>后台排轴</b><br>需要 WGC，仅接管当前战斗。关闭 AUTO，停在「开始行动」界面再启动。请勿最小化或操作鼠标。"
            "在网页行动中勾选「魔界骑兵启动」，助手会单独点击右侧 Alt 图标，支持后台释放。"
            "请保持图标和剩余次数可见，无法确认释放时不会重复点击。"
            "鬼神化和魔界骑兵启动均在本步普通行动前执行，每次确认成功后等待 3 秒。</p>"
            f"<p>{TARGET_HINT}</p>"
        )
        dialog = Dialog(self, "从排轴到出击", message, ok_text="知道了", width=580, scroll_message=True)
        dialog.message_label.setTextFormat(Qt.RichText)
        dialog.set_cancel_visible(False)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def manage_pairs(self):
        PairDialog(self.library, self.library.mapping_keys()[0], self).exec()

    def select_plan(self, item, previous):
        if item:
            self.open_plan(item.data(Qt.UserRole))

    def refresh_binding(self):
        index = self.team.currentIndex()
        action = f"出击时切换到第 {index} 队" if index else "使用当前队伍，不切换"
        hint = TEAM_ORDER + "\n" + action + "。请在游戏内按方案阵容和站位配队。"
        self.team_hint.setToolTip(hint)
        self.binding_info.setText(hint)
        self.team.setToolTip(hint)
        with QSignalBlocker(self.picker):
            if self.plan_items.keys() != self.all_plans().keys():
                self.picker.clear()
                self.plan_items.clear()
                for name, plan in self.all_plans().items():
                    item = QListWidgetItem(f"{name}\n{TEAM_NAMES[plan['team']]}", self.picker)
                    item.setData(Qt.UserRole, name)
                    item.setToolTip(name)
                    self.plan_items[name] = item
            for name, plan in self.all_plans().items():
                prefix = "● " if name in self.drafts.plans else ""
                self.plan_items[name].setText(f"{prefix}{name}\n{TEAM_NAMES[plan['team']]}")
            self.filter_plans()
            if self.current:
                item = self.plan_items[self.current]
                self.picker.setCurrentItem(item)

    def all_plans(self):
        return self.library.plans | self.drafts.plans

    def filter_plans(self):
        query = self.search.text().strip().casefold()
        for name, item in self.plan_items.items():
            item.setHidden(query not in name.casefold())

    def web_edit(self, name):
        if self.browser:
            if self.browser.name == name:
                self.browser.showNormal()
                self.browser.raise_()
                self.browser.activateWindow()
                return
            if QMessageBox.question(self, "切换编辑方案", "未同步的网页修改将丢失。确定切换吗？") != QMessageBox.Yes:
                return
            self.browser.close()
        environment = runtime(self)
        if environment:
            self.browser = BattleEditor(self, environment, name, self.raw if name else None)
            self.browser.show()

    def sync_draft(self, editor, raw):
        if self.controls.task:
            QMessageBox.warning(editor, "无法同步", "请在本次战斗执行结束后同步。")
            return False
        try:
            axis = read_jpg(raw)
            name = editor.name or self.unique(axis.title[:50] or "新方案")
            team = self.all_plans().get(name, {}).get("team", 0)
            self.drafts.save_draft(name, team, raw, self.library)
        except (ValueError, OSError) as exc:
            ImportErrorDialog(editor, "网页同步", exc).exec()
            return False
        editor.name = name
        self.search.clear()
        self.open_plan(name)
        return True

    def export_jpg(self):
        try:
            source = self.library if self.current in self.library.plans else self.drafts
            save_jpg(self, source.load(self.current))
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def move_history(self, redo):
        name = self.current
        editor = self.browser if self.browser and self.browser.name == name else None
        if editor:
            message = "切换版本将关闭当前编辑器，未同步的网页修改会丢失。继续吗？"
            if QMessageBox.question(self, "切换草稿版本", message, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) != QMessageBox.Yes:
                return
        try:
            self.drafts.move_draft(name, redo)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "切换版本失败", str(exc))
            return
        if editor:
            editor.close()
        self.open_plan(name)

    def discard(self):
        title = self.discard_action.text()
        message = f"删除「{self.current}」的草稿和撤销历史"
        if self.current in self.library.plans:
            message += "并恢复正式版本"
        if self.browser and self.browser.name == self.current:
            message += "。当前编辑器也会关闭，未同步的修改将丢失。继续吗"
        if QMessageBox.question(self, title, message + "？", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            self.drafts.delete(self.current)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "删除草稿失败", str(exc))
            return
        if self.browser and self.browser.name == self.current:
            self.browser.close()
        self.open_plan(self.current if self.current in self.library.plans else next(iter(self.all_plans()), None))

    def save_draft(self, copy):
        source = self.current
        name = source
        if copy or source not in self.library.plans:
            default = self.unique(source[:50] + " 副本") if copy else source
            name, ok = QInputDialog.getText(self, "保存草稿", "方案名称", text=default)
            name = name.strip()
            if not ok:
                return
            if not name or len(name) > 60 or (name in self.all_plans() and (copy or name != source)):
                QMessageBox.warning(self, "保存失败", "请输入不重复的方案名称，最多 60 字。")
                return
        try:
            previous = name if name in self.library.plans else None
            if previous and read_jpg(self.library.load(name)).team != self.axis.team:
                if QMessageBox.question(self, "阵容已变化", "保存后请核对游戏队伍绑定。继续保存吗？") != QMessageBox.Yes:
                    return
            self.library.save(previous, name, self.team.currentIndex(), self.raw, self.library.overrides)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "保存失败", str(exc))
            return
        try:
            self.drafts.delete(source)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "正式方案已保存", f"草稿未清理，请重新打开助手核对。{exc}")
        if self.browser and self.browser.name == source:
            self.browser.name = name
            self.browser.setWindowTitle("排轴编辑器 · " + name)
        self.update_tasks(None, name)
        self.open_plan(name)

    def open_website(self):
        if not QDesktopServices.openUrl(QUrl(AXLE_URL)):
            QMessageBox.warning(self, "无法打开浏览器", f"请在浏览器中打开 {AXLE_URL}")

    def open_plan(self, name):
        self.current = name
        self.welcome.setVisible(not name)
        self.editor.setVisible(bool(name))
        self.help_text.setVisible(True)
        self.title.setText(name or "")
        self.title.setCursorPosition(0)
        draft = name in self.drafts.plans
        self.team.setCurrentIndex(self.all_plans()[name]["team"] if name else 0)
        self.axis = self.raw = None
        self.refresh_binding()
        if name:
            try:
                self.raw = (self.drafts if draft else self.library).load(name)
                self.axis = read_jpg(self.raw)
            except (ValueError, OSError) as exc:
                self.help_text.setText(f"读取失败，请点击「更多 → 从 JPG 更新」重新选择 JPG 原图。{exc}")
        for w in (self.title, self.team, self.copy):
            w.setEnabled(bool(self.axis))
        for w in (self.remove, self.replace):
            w.setEnabled(bool(name))
        self.tabs.setCurrentIndex(0)
        self.roster.setVisible(bool(self.axis))
        self.tabs.setVisible(bool(self.axis))
        self.export_original.setEnabled(bool(name))
        plan = self.drafts.plans.get(name, {})
        self.undo.setEnabled(bool(plan.get("undo")))
        self.redo.setEnabled(bool(plan.get("redo")))
        self.save.setEnabled(draft and bool(self.axis))
        existing = name in self.library.plans
        self.discard_action.setVisible(draft)
        self.discard_action.setText("恢复正式版本" if existing else "删除草稿")
        self.remove.setVisible(not draft)
        self.draft_status.setVisible(draft)
        if draft:
            stamp = f" · {plan['saved']}" if plan.get("saved") else ""
            hint = "其他任务仍使用正式版本" if existing else "保存后其他任务即可使用"
            self.draft_status.setText(f'<span style="color:#289958">✓</span> 草稿已自动保存{stamp}　│　{hint}')
        if not self.axis:
            self.controls.reset()
            return
        warning = compatibility(self.axis)
        self.help_text.setVisible(bool(warning))
        self.help_text.setStyleSheet("background: rgba(224,157,39,32); border-left: 3px solid #d69227; padding: 5px")
        self.help_text.setText(warning)
        self.summary.setToolTip(warning)
        self.summary.setEnabled(bool(warning))
        self.summary.setCursor(Qt.PointingHandCursor if warning else Qt.ArrowCursor)
        self.icons = portraits(self.raw)
        keys = dict.fromkeys((role, skill_key(skill)) for role, skill in self.axis.skills)
        fill_skills(self.skills, keys, self.library)
        self.skill_count()
        self.preview()
        self.controls.reset()

    def show_roster(self, order):
        icons = self.icons
        for i, source in enumerate(order):
            role, style, _ = self.axis.team[source]
            icon, member = self.members[i]
            if icons:
                icon.setPixmap(icons[source])
            else:
                icon.setText(str(source+1))
            name = display_name(role)
            member.setText(short_name(name))
            for w in (member, icon):
                w.setToolTip(f"{name} · {style}")

    def unique(self, base):
        name = base
        i = 2
        while name in self.all_plans() or name == NO_PLAN:
            name = f"{base} ({i})"
            i += 1
        return name

    def browse(self, replace):
        title = f"更新「{self.current}」的排轴" if replace else "导入 HBR Axle Tool 原图"
        path, _ = QFileDialog.getOpenFileName(self, title, "", "JPG 排轴 (*.jpg *.jpeg)")
        if path:
            self.import_file(path, replace)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and Path(urls[0].toLocalFile()).suffix.lower() in (".jpg", ".jpeg"):
            event.acceptProposedAction()

    def dropEvent(self, event):
        event.setDropAction(Qt.CopyAction)
        event.accept()
        self.import_file(event.mimeData().urls()[0].toLocalFile(), False)

    def import_file(self, path, replace):
        try:
            raw = Path(path).read_bytes()
            axis = read_jpg(raw)
        except (ValueError, OSError) as exc:
            ImportErrorDialog(self, path, exc).exec()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("更新方案" if replace else "导入新方案")
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("方案名称"))
        title = QLineEdit(self.current if replace else self.unique(axis.title[:50] or "新方案"))
        title.setMaxLength(60)
        title.setReadOnly(replace)
        layout.addWidget(title)
        layout.addWidget(label(f"方案阵容 · {len(axis.steps)} 行行动 · {sum(s.enter for s in axis.steps)} 次确认"))
        icons = portraits(raw)
        lineup = QHBoxLayout()
        for i, (role, style, _) in enumerate(axis.team):
            column = QVBoxLayout()
            if icons:
                icon = label()
                icon.setPixmap(icons[i])
                column.addWidget(icon, 0, Qt.AlignCenter)
            member = label(display_name(role))
            member.setToolTip(style)
            column.addWidget(member, 0, Qt.AlignCenter)
            lineup.addLayout(column)
        layout.addLayout(lineup)
        layout.addWidget(label("游戏队伍绑定 · " + TEAM_ORDER))
        team = QComboBox()
        team.setAccessibleName("游戏队伍绑定")
        team.addItems(TEAM_NAMES)
        team.setCurrentIndex(self.team.currentIndex() if replace else 0)
        team.setEnabled(not replace)
        layout.addWidget(team)
        layout.addWidget(label("请在游戏内配好对应角色和站位，助手不会自动配队。"))
        if replace:
            layout.addWidget(label("将覆盖原排轴，保留方案名称、队伍绑定和任务选择。"))
            if self.axis and axis.team != self.axis.team:
                layout.addWidget(label("阵容已变化，请重新核对绑定的游戏队伍。"))
        warning = compatibility(axis)
        if warning:
            note = label(warning)
            note.setWordWrap(True)
            layout.addWidget(note)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(button("取消", dialog.reject))
        buttons.addWidget(button("确认更新" if replace else "确认导入", dialog.accept))
        layout.addLayout(buttons)
        while dialog.exec():
            if self.persist(title.text().strip(), raw, create=not replace, team=team.currentIndex()):
                break
        dialog.deleteLater()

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
        if name in self.drafts.plans:
            QMessageBox.warning(self, "草稿尚未保存", "请先保存同名草稿，或在「更多」中清除草稿。")
            self.title.setText(self.current or "")
            return False
        previous = None if create else self.current
        team = self.team.currentIndex() if team is None else team
        try:
            self.library.save(previous, name, team, raw if raw is not None else self.raw, self.library.overrides)
        except (ValueError, OSError) as exc:
            self.title.setText(self.current or "")
            self.team.setCurrentIndex(self.library.plans[self.current]["team"] if self.current else 0)
            QMessageBox.warning(self, "自动保存失败", str(exc))
            return False
        if previous and self.browser and self.browser.name == previous:
            if raw is not None:
                self.browser.close()
            else:
                self.browser.name = name
                self.browser.setWindowTitle("排轴编辑器 · " + name)
        if previous != name:
            self.update_tasks(previous, name)
        if previous != name or raw is not None:
            self.open_plan(name)
        else:
            self.title.setText(name)
            self.refresh_binding()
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

    def hover_step(self, index):
        self.steps.viewport().setCursor(Qt.PointingHandCursor if index.data(WARNING_ROLE) else Qt.ArrowCursor)

    def show_step_warning(self, index):
        if index.data(WARNING_ROLE):
            QMessageBox.information(self, f"第 {index.row() + 1} 行 · 技能警告", index.data(Qt.ToolTipRole))

    def preview(self):
        axis = self.axis
        warning = "   ⚠" if self.summary.toolTip() else ""
        self.summary.setText(f"{len(axis.steps)} 行 · {sum(s.enter for s in axis.steps)} 次确认{warning}")
        self.steps.viewport().unsetCursor()
        self.steps.setColumnWidth(4, 90 if any(s.enter and s.start_od for s in axis.steps) else 60)
        self.steps.clearSpans()
        self.steps.setRowCount(len(axis.steps))
        for i, s in enumerate(axis.steps):
            cells = []
            for m in s.moves:
                text = "—"
                if m.skill or m.target or m.form:
                    skill = skill_name(m.role, m.skill, self.library.overrides) if m.skill else "—"
                    text = display_name(m.role) + "\n" + skill
                if m.target:
                    text += "\n指定目标 · " + display_name(m.target)
                if m.form:
                    text += "\n不支持切换形态，方案无法执行。"
                cells.append(text)
            confirm = "Enter" if s.enter else "—"
            if s.cavalry:
                cells[0] = "魔界骑兵启动 · Alt"
            elif s.start_od and not s.enter:
                cells[0] = f"前置超频 · O → {s.start_od}"
            elif s.start_od:
                confirm = f"Enter → O\n后置 OD{s.start_od}"
            heading = "\n".join(filter(None, (s.turn, s.od_label))) or "特殊行动"
            if s.od_boundary:
                heading = f"{s.source}\n普通回合 · OD 分界"
            for j, text in enumerate((heading, *cells, confirm)):
                item = QTableWidgetItem(text)
                tip = f"{s.source}\n{text}" if s.source else text
                if j == 0:
                    item.setData(Qt.UserRole, turn_badge(s))
                    if s.od_boundary:
                        tip = f"{heading}\n本块在此步之前开启的 OD 为前置，之后开启的为后置。追加回合不改变分界。"
                elif 1 <= j <= 3:
                    move = s.moves[j - 1]
                    if move.target or move.form:
                        item.setData(WARNING_ROLE, True)
                        if move.target:
                            tip += "\n" + TARGET_HINT
                elif j == 4 and s.enter and s.start_od:
                    item.setData(Qt.UserRole, s.start_od)
                item.setToolTip(tip)
                self.steps.setItem(i, j, item)
            if s.cavalry or (s.start_od and not s.enter):
                self.steps.setSpan(i, 1, 1, 3)

    def delete(self):
        if QMessageBox.question(self, "删除方案", f"删除「{self.current}」？原始下载文件和全局纠错将保留。") != QMessageBox.Yes:
            return
        try:
            self.library.delete(self.current)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "无法删除", str(exc))
            return
        if self.browser and self.browser.name == self.current:
            self.browser.close()
        self.update_tasks(self.current, NO_PLAN)
        self.open_plan(next(iter(self.all_plans()), None))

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
