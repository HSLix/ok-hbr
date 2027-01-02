"""独立 WebView2 编辑器。Qt 消息循环驱动 WinRT 异步操作。"""
import base64
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QTimer, QUrl, Qt, QSettings
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QWidget, QMessageBox, QVBoxLayout, QHBoxLayout,
                               QPushButton, QLabel, QFileDialog, QComboBox, QListView, QMenu, QSizePolicy,
                               QDialog, QDialogButtonBox)

from battle_plan import atomic_write, display_name, style_character

AXLE_URL = "https://hbr-axletool.pages.dev/"
INSTALL_URL = "https://developer.microsoft.com/microsoft-edge/webview2/#download"
LANGUAGES = {
    "zh-CN-CN": "简体中文（B服）",
    "zh-CN": "简体中文（国际服）",
    "zh-TW": "繁體中文",
    "jp": "日本語",
}
SITE_LANGUAGE = """JSON.parse(localStorage.getItem('hbr-v2-setting') || '{}').lang"""
DOWNLOAD = """[...document.querySelectorAll('button')].find(
    b=>b.innerText.trim()==='Download JPG')"""

# 在网页生成预览和 JPG 之前清理，保证编辑器、图片和内嵌排轴一致。
CLEAR_UNASSIGNED = """(() => {
    const stores = document.querySelector('#app')?.__vue_app__?.config.globalProperties.$pinia?._s
    const axle = stores?.get('hbr-v2-axle')
    if (!Array.isArray(axle?.items)) return null
    const removed = []
    axle.items.forEach((item, block) => {
        if (item.kind !== 'turn') return
        item.phases.forEach((phase, step) => {
            for (const side of ['front', 'back']) {
                const cells = phase[side] ?? []
                cells.forEach((cell, pos) => {
                    if (!cell?.styleId) return
                    const skill = cell.skillId
                    if (skill != null && (typeof skill !== 'string' || skill.trim())) return
                    removed.push([block + 1, step + 1, side, pos + 1, cell.styleId])
                    Object.assign(cell, {teamId: null, styleId: null, activeFormId: null,
                                         skillId: null, target: null, is1Damage: false})
                })
            }
        })
    })
    return removed
})()"""


def runtime(parent):
    try:
        from winrt.microsoft.web.webview2.core import CoreWebView2Environment
        if CoreWebView2Environment.get_available_browser_version_string():
            return CoreWebView2Environment
    except (ImportError, OSError, RuntimeError):
        logging.exception("WebView2 检测失败")
    box = QMessageBox(parent)
    box.setWindowTitle("网页编辑器")
    box.setText("未检测到 Microsoft Edge WebView2 运行时。安装后请重新打开网页编辑器。")
    install = box.addButton("前往安装", QMessageBox.AcceptRole)
    external = box.addButton("使用外部浏览器", QMessageBox.ActionRole)
    box.addButton("取消", QMessageBox.RejectRole)
    box.exec()
    if box.clickedButton() == install:
        QDesktopServices.openUrl(QUrl(INSTALL_URL))
    elif box.clickedButton() == external:
        parent.open_website()


def save_jpg(parent, raw):
    path, _ = QFileDialog.getSaveFileName(parent, "保存 JPG", "排轴.jpg", "JPEG (*.jpg)")
    if path:
        try:
            atomic_write(Path(path), raw)
            return True
        except OSError as exc:
            QMessageBox.warning(parent, "保存失败", str(exc))
    return False


class BattleEditor(QWidget):
    controller = view = job = None

    def __init__(self, tab, environment, name, raw):
        super().__init__(tab, Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.tab, self.name = tab, name
        screen = self.screen().availableGeometry()
        self.resize(min(1260, screen.width()-48), min(820, screen.height()-80))
        self.setWindowTitle("排轴编辑器 · " + (name or "新方案"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.host = QWidget()
        self.host.setAttribute(Qt.WA_NativeWindow)
        layout.addWidget(self.host, 1)

        footer = QWidget()
        footer.setObjectName("editorFooter")
        footer.setAttribute(Qt.WA_StyledBackground)
        footer.setStyleSheet("""
            QWidget#editorFooter {background:#181a24; border-top:1px solid #303341}
            #editorFooter QLabel {color:#b8bfce}
            #editorFooter QPushButton, #editorFooter QComboBox {
                background:#252836; color:#f2f4fa; border:1px solid #383c4e;
                border-radius:5px; padding:0 10px; min-height:30px;
            }
            #editorFooter QPushButton:hover, #editorFooter QComboBox:hover {background:#323647}
            #editorFooter QPushButton#sync {background:#126ca2; border-color:#2589c6; font-weight:600}
            #editorFooter QPushButton#sync:hover {background:#187fb9}
            #editorFooter QPushButton:disabled, #editorFooter QComboBox:disabled {color:#929aaa}
            #editorFooter QPushButton::menu-indicator {image:none}
        """)
        layout.addWidget(footer)
        bar = QHBoxLayout(footer)
        bar.setContentsMargins(12, 7, 12, 7)
        bar.setSpacing(8)
        self.refresh = QPushButton("刷新")
        self.refresh.clicked.connect(self.reload)
        bar.addWidget(self.refresh)
        self.settings = QSettings(str(tab.library.directory / "editor.ini"), QSettings.IniFormat)
        self.language = QComboBox()
        popup = QListView()
        popup.setStyleSheet("""
            QListView {background:#252836; color:white; border:1px solid #45495c;
                       selection-color:white; selection-background-color:#34577d; outline:0}
            QListView::item {color:white; padding:0 9px; min-height:30px}
            QListView::item:hover, QListView::item:selected {color:white; background:#34577d}
        """)
        self.language.setView(popup)
        self.language.setAccessibleName("游戏数据语言")
        self.language.setToolTip("切换角色和技能等游戏数据的语言，不翻译网页界面")
        for code, title in LANGUAGES.items():
            self.language.addItem(title, code)
        self.restore_language()
        self.language.activated.connect(lambda: self.start(self.change_language()))
        bar.addWidget(self.language)
        self.unit = QPushButton("从游戏读取配队")
        self.unit.setToolTip("覆盖网页当前队伍的风格、突破、转生、开花和支援")
        self.unit.clicked.connect(self.read_unit)
        bar.addWidget(self.unit)
        self.status = QLabel("正在启动 WebView2…")
        self.status.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.status.setTextFormat(Qt.PlainText)
        self.status.setAlignment(Qt.AlignCenter)
        bar.addWidget(self.status, 1)
        more = QPushButton("•••")
        more.setAccessibleName("更多")
        more.setToolTip("更多")
        menu = QMenu(more)
        self.save = menu.addAction("保存 JPG", lambda: self.start(self.export(False)))
        self.gallery = menu.addAction("更新风格图库", lambda: self.start(self.update_gallery()))
        menu.addAction("在浏览器中打开", tab.open_website)
        more.setMenu(menu)
        bar.addWidget(more)
        self.sync = QPushButton("同步至方案")
        self.sync.setObjectName("sync")
        self.sync.setToolTip("更新助手草稿，保留正式方案")
        self.sync.clicked.connect(lambda: self.start(self.export(True)))
        bar.addWidget(self.sync)
        self.timer = QTimer(self)
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="battle-unit")
        self.controls = (self.save, self.sync, self.refresh, self.language, self.unit, self.gallery)
        self.timer.timeout.connect(self.tick)
        self.raw = raw
        self.start(self.initialize(environment))

    def start(self, job):
        self.job = job
        for b in self.controls:
            b.setEnabled(False)
        self.timer.start(30)

    def tick(self):
        try:
            next(self.job)
            return
        except StopIteration:
            pass
        except Exception as exc:
            logging.exception("网页编辑器操作失败")
            self.restore_language()
            self.status.setText(f"操作失败：{exc}。可刷新或使用外部浏览器。")
        self.status.setToolTip(self.status.text())
        self.job = None
        self.timer.stop()
        for b in self.controls:
            b.setEnabled(self.view is not None)

    def read_unit(self):
        from battle_unit import EXAMPLE
        if not self.settings.value("unitHintSeen", False, type=bool):
            dialog = QDialog(self)
            dialog.setWindowTitle("从游戏读取配队")
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel("请在游戏中打开下图所示的「队伍」页面，显示完整六人并保持窗口未最小化。"))
            picture = QLabel()
            picture.setPixmap(QPixmap(str(EXAMPLE)).scaledToWidth(
                min(760, int(self.screen().availableGeometry().height() * 1.05)), Qt.SmoothTransformation))
            layout.addWidget(picture)
            layout.addWidget(QLabel("将覆盖网页当前队伍的风格、站位、突破、转生、开花和支援。\n"
                                    "每个头像取最相似的风格，请核对结果。涉及清除排轴内容时会再次确认。"))
            buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            buttons.button(QDialogButtonBox.Ok).setText("读取并覆盖")
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            accepted = dialog.exec()
            dialog.deleteLater()
            if not accepted:
                return
            self.settings.setValue("unitHintSeen", True)
        self.start(self.import_unit())

    def background(self, func, *args):
        future = self.worker.submit(func, *args)
        while not future.done():
            yield
        return future.result()

    def update_gallery(self):
        from battle_gallery import update_gallery
        self.status.setText("正在从 GitHub 更新风格图库…")
        count = yield from self.background(update_gallery)
        self.status.setText(f"图库已更新，共 {count} 个风格")

    def team_call(self, *args):
        script = Path(__file__).with_name("battle_team.js").read_text("utf-8")
        result = yield from self.js(f"({script})(...{json.dumps(args)})")
        if not result or result.get("error"):
            raise RuntimeError((result or {}).get("error", "网页配队接口不可用"))
        return result

    def import_unit(self):
        from battle_unit import capture_unit
        team = (yield from self.team_call())["id"]
        self.status.setText(f"正在识别游戏配队，准备写入第 {team} 队…")
        slots = yield from self.background(capture_unit, self.tab.executor)
        result = yield from self.team_call(slots, team, False)
        if impact := result.get("impact"):
            self.timer.stop()
            answer = QMessageBox.warning(
                self, "确认清除离队角色的排轴内容",
                f"覆盖第 {team} 队将清除 {impact['actions']} 个行动位、{impact['states']} 个状态"
                f"和 {impact['targets']} 个失效目标。是否继续？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            self.timer.start()
            if answer != QMessageBox.Yes:
                self.status.setText("已取消，网页配队未修改")
                return
            yield from self.team_call(slots, team, True)
        self.status.setText(f"已读取第 {team} 队，请核对风格、突破、转生和支援")

    def wait(self, predicate, message, seconds=30):
        deadline = monotonic() + seconds
        while not predicate():
            if monotonic() > deadline:
                raise TimeoutError(message)
            yield

    def result(self, op):
        yield from self.wait(lambda: op.status != 0, "WebView2 响应超时")
        return op.get_results()

    def js(self, script):
        if self.view.source != AXLE_URL:
            raise RuntimeError("请先载入排轴网站")
        value = yield from self.result(self.view.execute_script_async(script))
        return json.loads(value)

    def initialize(self, environment):
        from winrt.microsoft.web.webview2.core import CoreWebView2ControllerWindowReference
        profile = Path("cache/axle-webview").resolve()
        self.env = yield from self.result(environment.create_with_options_async("", str(profile), None))
        ref = CoreWebView2ControllerWindowReference.create_from_window_handle(int(self.host.winId()))
        self.controller = yield from self.result(self.env.create_core_webview2_controller_async(ref))
        self.fit()
        self.controller.is_visible = True
        self.view = self.controller.core_webview2
        self.view.add_navigation_starting(self.navigating)
        self.view.add_navigation_completed(self.navigated)
        self.view.add_new_window_requested(self.popup)
        yield from self.load()

    def fit(self):
        if self.controller:
            size = self.host.size() * self.host.devicePixelRatioF()
            self.controller.bounds = (0, 0, size.width(), size.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def navigating(self, sender, args):
        if args.uri != AXLE_URL:
            args.cancel = True

    def popup(self, sender, args):
        args.handled = True
        if args.is_user_initiated and QUrl(args.uri).scheme() == "https":
            QDesktopServices.openUrl(QUrl(args.uri))

    def navigated(self, sender, args):
        self.loaded = args.is_success

    def reload(self):
        if QMessageBox.question(self, "刷新", "将丢弃网页中尚未同步的修改，继续吗？") == QMessageBox.Yes:
            self.start(self.load())

    def load(self):
        self.loaded = None
        self.status.setText("正在加载排轴网站…")
        self.view.navigate(AXLE_URL)
        yield from self.wait(lambda: self.loaded is not None, "网站加载超时", 60)
        if not self.loaded:
            raise RuntimeError("网站加载失败")
        forms = Path(__file__).with_name("battle_forms.js").read_text("utf-8")
        yield from self.js(f"""(() => {{
            window.__hbrForms = null;
            ({forms})().then(() => window.__hbrForms = true,
                             err => window.__hbrForms = String(err));
        }})()""")
        yield from self.poll_js("window.__hbrForms !== null", "初始化多形态技能超时")
        forms_status = yield from self.js("window.__hbrForms")
        if forms_status is not True:
            QMessageBox.warning(self, "网页编辑器", f"多形态技能未合并，请使用头像上的切换按钮。\n{forms_status}")
        # 只在进入页面时收起，用户展开后切换语言、同步都保持原状。
        yield from self.js("""document.querySelector(
            'button[aria-label="Toggle Axle List"] .i-lucide-panel-left-close'
        )?.closest('button').click()""")
        if self.raw:
            self.status.setText("正在导入当前方案…")
            payload = base64.b64encode(self.raw).decode("ascii")
            ok = yield from self.js("""(()=>{
                const el=document.querySelector('input[type=file]');
                if (!el) return false;
                const dt=new DataTransfer();
                const data=Uint8Array.from(atob('%s'),x=>x.charCodeAt(0));
                dt.items.add(new File([data],'axis.jpg',{type:'image/jpeg'}));
                el.files=dt.files;
                el.dispatchEvent(new Event('change',{bubbles:true}));
                return true;
            })()""" % payload)
            if not ok:
                raise RuntimeError("未找到 JPG 上传入口")
            yield from self.poll_js("document.body.innerText.includes('Axle loaded from image!')",
                                    "未确认 JPG 导入成功，请核对网页内容")
        # 导入原图会应用图片内的语言，所以在导入完成后设置偏好。
        yield from self.change_language()
        self.status.setText("已载入当前方案" if self.raw else "编辑完成后点击「同步至方案」生成草稿")

    def restore_language(self):
        code = self.settings.value("language", "zh-CN-CN")
        self.language.setCurrentIndex(max(0, self.language.findData(code)))

    def change_language(self):
        code = self.language.currentData()
        title = self.language.currentText()
        if (yield from self.js(SITE_LANGUAGE)) != code:
            self.status.setText("正在切换游戏数据语言…")
            # 使用网页自己的设置按钮，避免刷新或修改排轴数据。
            choice = f"""[...document.querySelectorAll('button')].find(
                b=>b.textContent.trim()==={json.dumps(title)})"""
            if not (yield from self.js(f"!!({choice})")):
                if (yield from self.js("""!!document.querySelector('button[aria-label="Close"]')""")):
                    raise RuntimeError("请先关闭网页弹窗再切换语言")
                yield from self.js("""document.querySelector('button[aria-label="Settings"]')?.click()""")
            yield from self.poll_js(f"!!({choice})", "未找到网页语言选项")
            yield from self.js(f"({choice}).click()")
            yield from self.poll_js(f"{SITE_LANGUAGE}==={json.dumps(code)}", "网页未确认语言切换")
            yield from self.js("""document.querySelector('button[aria-label="Close"]')?.click()""")
            yield from self.poll_js(f"!({choice})", "请关闭网页设置")
        self.settings.setValue("language", code)
        self.status.setText(f"游戏数据语言已切换为{title}")

    def poll_js(self, expression, message):
        deadline = monotonic() + 12
        while not (yield from self.js(expression)):
            if monotonic() > deadline:
                raise TimeoutError(message)
            yield

    def capture_jpg(self):
        # 网页在触发链接点击后就提示下载成功，此时 WebView2 还未写入文件。
        # 仅在助手发起导出时接收本站生成的 Blob，直接读取原始字节（保留 EXIF）。
        started = yield from self.js(r"""(()=>{
            const button = %s;
            if (!button || button.disabled) return false;
            const job = window.__hbrExport = {data:null, error:false};
            const listen = event => {
                const link = event.target.closest?.('a[download]');
                if (!link || !link.href.startsWith('blob:' + location.origin + '/')
                    || !/\.jpe?g$/i.test(link.download)) return;
                event.preventDefault();
                job.stop();
                fetch(link.href).then(response => response.blob()).then(blob => {
                    if (blob.type !== 'image/jpeg') throw new Error();
                    const reader = new FileReader();
                    reader.onload = () => { job.data = reader.result.split(',')[1]; };
                    reader.onerror = () => { job.error = true; };
                    reader.readAsDataURL(blob);
                }).catch(() => { job.error = true; });
            };
            job.stop = () => document.removeEventListener('click', listen, true);
            document.addEventListener('click', listen, true);
            button.click();
            return true;
        })()""" % DOWNLOAD)
        if not started:
            raise RuntimeError("网页导出按钮不可用")
        try:
            deadline = monotonic() + 60
            while True:
                size = yield from self.js("window.__hbrExport.error ? -1 : window.__hbrExport.data?.length")
                if size is not None:
                    break
                if monotonic() > deadline:
                    raise TimeoutError("未收到网页生成的 JPG，请检查预览")
                yield
            if size <= 0:
                raise RuntimeError("无法读取网页生成的 JPG")
            # 分块传递长轴原图，避免单个 WebView2 脚本返回值过大。
            raw = bytearray()
            for offset in range(0, size, 524288):
                data = yield from self.js(f"window.__hbrExport.data.slice({offset},{offset+524288})")
                raw.extend(base64.b64decode(data, validate=True))
            if not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
                raise RuntimeError("网页生成的 JPG 不完整")
            return bytes(raw)
        finally:
            # 窗口关闭时生成器不能再 yield，控制器会随窗口释放。
            if self.view.source == AXLE_URL:
                self.view.execute_script_async("window.__hbrExport?.stop(); delete window.__hbrExport")

    def export(self, sync):
        if sync:
            if self.tab.controls.task:
                self.status.setText("请在本次战斗执行结束后同步")
                return
            removed = yield from self.js(CLEAR_UNASSIGNED)
            if removed is None:
                raise RuntimeError("无法读取网页排轴，请刷新后再同步")
            if removed:
                lines = [f"第 {block} 块第 {step} 步 · {'前排' if side == 'front' else '后排'}"
                         f" {pos} 号位 · {display_name(style_character(style))}"
                         for block, step, side, pos, style in removed]
                self.timer.stop()
                QMessageBox.information(self, "没有指派技能",
                    f"以下 {len(lines)} 处没有指派技能，已自动去除人物安排，队伍成员不变。\n\n"
                    + "\n".join(lines[:10]) + ("\n…" if len(lines) > 10 else ""))
                self.timer.start()
                if (yield from self.js("!!" + DOWNLOAD)):
                    yield from self.js("""document.querySelector('button[aria-label="Close"]')?.click()""")
                    yield from self.poll_js(f"!({DOWNLOAD})", "请关闭旧预览后重新同步")
        self.status.setText("正在生成 JPG…")
        if not (yield from self.js("!!" + DOWNLOAD)):
            yield from self.js("""document.querySelector('button[title="Preview & Export Table"]')?.click()""")
        yield from self.poll_js(f"({DOWNLOAD})?.disabled===false", "未找到可用的 Download JPG，请检查行动预览")
        raw = yield from self.capture_jpg()
        # 等网页释放下载锁，关闭预览后才允许再次同步。
        yield from self.js("""document.querySelector('button[aria-label="Close"]')?.click()""")
        try:
            yield from self.poll_js(f"!({DOWNLOAD})", "预览未关闭")
        except TimeoutError:
            logging.warning("预览未关闭，保留本次已完成的下载")
        self.timer.stop()
        if sync:
            if self.tab.sync_draft(self, raw):
                self.raw = raw
                self.setWindowTitle("排轴编辑器 · " + self.name)
                self.status.setText("已同步至草稿")
                self.tab.window().raise_()
                self.tab.window().activateWindow()
            else:
                self.status.setText("未同步，请检查助手中的提示")
        else:
            self.status.setText("已保存 JPG" if save_jpg(self, raw) else "未保存 JPG")

    def closeEvent(self, event):
        self.timer.stop()
        self.worker.shutdown(wait=False, cancel_futures=True)
        if self.job:
            self.job.close()
        if self.controller:
            self.controller.close()
        self.tab.browser = None
        super().closeEvent(event)
