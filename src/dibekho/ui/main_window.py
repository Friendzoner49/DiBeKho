import threading
import time

from PySide6.QtCore import QByteArray, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from dibekho import APP_NAME, __version__
from dibekho.core import activity, deliveries, fx, inbox, watch
from dibekho.core.cloud import approval
from dibekho.core.cloud import backup as cloud_backup
from dibekho.core.cloud import inbox as inbox_mod
from dibekho.core.cloud import sync as cloud_sync
from dibekho.core.cloud import twoway
from dibekho.core.cloud.client import CloudError
from dibekho.i18n import t
from dibekho.ui.common import AppContext, error, fit_window, info, open_path
from dibekho.ui.conflict_dialog import ConflictDialog
from dibekho.ui.count_page import CountPage
from dibekho.ui.orders_page import OrdersPage
from dibekho.ui.pending_page import PendingPage
from dibekho.ui.receipt_page import ReceiptPage
from dibekho.ui.search_page import SearchPage
from dibekho.ui.settings_page import SettingsPage
from dibekho.ui.stock_page import StockPage
from dibekho.ui.sync_runner import SyncRunner

PENDING, SEARCH, COUNT = 1, 2, 4  # rows in the navigation list
# pages where the user types work a refresh would wipe (mapping choices, counted numbers): the owner's web
# commands wait until the user is somewhere else
UNSAFE_PAGES = (PENDING, COUNT)
INBOX_POLL = 180_000  # ms between looks at the staff requests sent from the web
CLOSE_TIMEOUT = 8  # s per cloud request while closing the app
CLOSE_SLOW = 12  # s: when signing in already took this long, the full backup waits for next time
CLOSE_ORIGINALS = 4  # s: kept delivery notes uploaded while closing; the rest go next time
COPIES_SECONDS = 120  # s: kept notes fetched in the background (currency, Mở file gốc); the rest on the next run


class MainWindow(QMainWindow):
    _bg_done = Signal(object, object, object)  # callback, result, error: always delivered on the main thread

    def __init__(self, ctx: AppContext):
        super().__init__()
        self.ctx = ctx
        self._pulling = False
        self._watch = watch.NoteWatch()  # new notes are read by themselves (core/watch.py)
        self._copies_asked = False  # the stored copies this computer lacks were asked from the cloud this run
        self._bg_done.connect(self._bg_finished)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        fit_window(self, 1280, 800)
        self._restore_geometry()

        self.nav = QListWidget()
        self.nav.setFixedWidth(200)
        self.nav.setIconSize(QSize(20, 20))
        font = self.nav.font()
        font.setPointSize(font.pointSize() + 1)
        self.nav.setFont(font)
        self.nav.setSpacing(2)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.stack = QStackedWidget()

        self.pending = PendingPage(ctx, self.rescan)
        self.search = SearchPage(ctx)
        # Orders, customers and statistics are opened from buttons on the search screen (used less often);
        # data transfer and backups live in a tab of the settings screen.
        pages = [
            ("nav.stock", StockPage(ctx)),
            ("nav.pending", self.pending),
            ("nav.search", self.search),
            ("nav.receipts", ReceiptPage(ctx, self.show_pending)),
            ("nav.count", CountPage(ctx, self.rescan)),
            ("nav.online", OrdersPage(ctx, online=True)),
            ("nav.settings", SettingsPage(ctx, self.show_pending)),
        ]
        for key, page in pages:
            self.nav.addItem(QListWidgetItem(t(key)))
            if page is self.pending:
                # its sections stack up (orders without a place, unknown names, counts, web requests, files): on a
                # small screen it scrolls instead of making the whole window taller than the screen
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.NoFrame)
                scroll.setWidget(page)
                page = scroll
            self.stack.addWidget(page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.currentRowChanged.connect(
            lambda r: r >= 0 and activity.log("page", self.nav.item(r).text().split("  (")[0]))

        top = QHBoxLayout()
        scan = QPushButton(t("main.rescan"))
        scan.setToolTip("F5")
        scan.clicked.connect(lambda: self.rescan())
        open_notes = QPushButton(t("main.open_deliveries"))
        open_notes.clicked.connect(lambda: open_path(ctx.ws.deliveries))
        issue = QPushButton(t("issue.button"))
        issue.clicked.connect(self.new_issue_note)
        self.status = QLabel()
        top.addWidget(scan)
        top.addWidget(open_notes)
        top.addWidget(issue)
        top.addWidget(self.status, 1)
        self.sync_btn = QPushButton()  # cloud mode only: sync state; click = conflicts to decide, or sync now
        self.sync_btn.setFlat(True)
        self.sync_btn.clicked.connect(self._sync_clicked)
        top.addWidget(self.sync_btn)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.addLayout(top)
        right_lay.addWidget(self.stack)
        # bottom left, under the pages: the ₫ / ¥ switch, every amount on screen in dong or yuan (user, 14/11/2026)
        left = QWidget()
        left.setFixedWidth(self.nav.width())
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.addWidget(self.nav, 1)
        from dibekho.ui.currency_switch import CurrencySwitch

        self.currency = CurrencySwitch(ctx, left)
        self.currency._got.connect(self._rate_arrived)  # after the switch keeps it
        self.currency.changed.connect(ctx.notify)
        ctx.ask_rate = self.currency.refresh
        left_lay.addWidget(self.currency)
        body = QWidget()
        lay = QHBoxLayout(body)
        lay.addWidget(left)
        lay.addWidget(right, 1)
        self.setCentralWidget(body)

        refresh = QAction(self)
        refresh.setShortcut(QKeySequence(Qt.Key_F5))
        refresh.triggered.connect(lambda: self.rescan())
        self.addAction(refresh)
        find = QAction(self)
        find.setShortcut(QKeySequence.Find)
        find.triggered.connect(self.show_search)
        self.addAction(find)

        self.nav.setCurrentRow(0)
        self._last = None
        self._update_badge()
        # e.g. a note read again from its detail window: keep the 'Cần xử lý' counter current
        ctx.changed.connect(lambda: self._update_badge(self._last))
        QTimer.singleShot(1500, self._cloud_check_on_open)  # after the window is up, not before
        # The shop app is open all day: staff requests sent from the web must not wait for the next start.
        self._inbox_timer = QTimer(self)
        self._inbox_timer.timeout.connect(self._inbox_tick)
        self._inbox_timer.start(INBOX_POLL)
        self._watch_timer = QTimer(self)
        self._watch_timer.timeout.connect(self._watch_tick)
        self._watch_timer.start(watch.PERIOD * 1000)
        # cloud as the source of truth (docs/cloud/06): two-way sync in the background
        self.sync = SyncRunner(ctx, self._safe, lambda text: info(self, text), self)
        ctx.sync_runner = self.sync
        self.sync.status_changed.connect(self._update_sync)
        ctx.changed.connect(self._update_sync)
        self._update_sync()
        QTimer.singleShot(2500, self.sync.start)
        from dibekho.ui import updater

        updater.check_on_start(self)  # a newer version, looked for in the background (core/update.py)

    def _currencies(self):
        """Notes recorded before 0.5.5 get their currency (deliveries.backfill_currency): an owner's machine only. A note
        in yuan read while no rate was known asks the ₫ | ¥ switch for one (in the background); it is given to the
        notes when it arrives."""
        if approval.is_staff(self.ctx.cfg):
            return
        try:
            deliveries.backfill_currency(self.ctx.conn, self.ctx.ws)
            if deliveries.needs_rate(self.ctx.conn) and fx.Display.rate is None:
                self.currency.refresh()
            self._fetch_copies()
        except Exception as exc:  # never in the way of the scan
            activity.log("error", f"currency: {type(exc).__name__}: {exc}")

    def _fetch_copies(self):
        """Undecided notes whose stored copy is only on the cloud (a Mac signed in for the first time: the database
        came down, the files did not; user, 15/11/2026: order 155 still showed as dong): download them in the
        background, once per run, then read their currency. Every other order's copy comes down the same way, so
        'Mở file gốc' works on a new or reinstalled machine (user, 21/11/2026); the rest on the next run."""
        if self._copies_asked:
            return
        names = deliveries.missing_originals(self.ctx.conn, self.ctx.ws)
        if not names:
            return
        self._copies_asked = True
        cfg, ws = self.ctx.cfg, self.ctx.ws

        def work():
            pair = cloud_sync.session(cfg, timeout=10)
            if pair is None:
                return None
            client, token = pair
            return cloud_backup.fetch_named(ws, client, token, names, max_seconds=COPIES_SECONDS)

        def then(result, err):
            if err is not None:
                activity.log("error", f"currency copies: {err}")
                return
            if not result:
                return
            activity.log("cloud", f"currency copies: {result[0]} downloaded, {result[1]} not found")
            if result[0]:
                try:
                    if deliveries.backfill_currency(self.ctx.conn, self.ctx.ws) and self._safe():
                        self.ctx.notify()
                    if deliveries.needs_rate(self.ctx.conn) and fx.Display.rate is None:
                        self.currency.refresh()
                except Exception as exc:
                    activity.log("error", f"currency: {type(exc).__name__}: {exc}")

        self._in_background(work, then)

    def _rate_arrived(self, *args):
        if not approval.is_staff(self.ctx.cfg) and fx.Display.rate is not None:
            try:
                if deliveries.fill_rates(self.ctx.conn):
                    self.ctx.changed.emit()
            except Exception as exc:
                activity.log("error", f"currency: {type(exc).__name__}: {exc}")

    def rescan(self, quiet: bool = False, allow_partial: bool = False, auto: bool = False):
        """Scan phieu-giao-hang/ and refresh everything. quiet=True: only notify if something changed.
        allow_partial=True after 'Apply': waiting notes are imported with their approved lines.
        auto=True: the app's own scan of a new note, quiet, without a message box when it fails."""
        quiet = quiet or auto
        self._watch.scanning(self.ctx.ws)
        try:
            with activity.slow_watch("scan"):
                result = deliveries.scan(self.ctx.conn, self.ctx.ws, allow_partial)
        except Exception as exc:
            if auto:
                activity.log_exception("error", "automatic scan")
            else:
                error(self, t("main.scan_failed", error=str(exc)))
            return None
        self._last = result
        self._currencies()
        if result.imported or result.pending:
            activity.log("scan", f"read {len(result.imported)}: {', '.join(result.imported)} · waiting {result.pending}"
                         if result.imported else f"waiting {result.pending}")
        if not quiet:
            # the button also refreshes requests sent from the web; the user asked: show them when they arrive
            self._pull_async(notify=True, explicit=True)
            self.currency.refresh_if_shown()  # F5 also asks for the rate of the minute (user, 15/11/2026)
        if result.imported or not quiet:
            self.ctx.notify()
        self._update_badge(result)
        return result

    def _in_background(self, work, then) -> None:
        """Run `work` (network only, never the database connection) off the main thread; `then(result, error)` runs
        back on it. The window stays usable while the cloud answers (a slow line froze it for seconds)."""
        def target():
            try:
                self._bg_done.emit(then, work(), None)
            except Exception as exc:  # delivered to `then`, which decides what a failure means
                self._bg_done.emit(then, None, exc)
        threading.Thread(target=target, daemon=True).start()

    def _bg_finished(self, then, result, err) -> None:
        then(result, err)

    def _pull_async(self, notify: bool, explicit: bool = False) -> None:
        """Ask the cloud for the staff requests without blocking. The database is read here, the network in the thread."""
        if self._pulling or approval.is_staff(self.ctx.cfg):  # the web's staff requests are the owner's
            return
        cfg, conn = self.ctx.cfg, self.ctx.conn
        seen = inbox_mod.applied_map(conn)

        def work():
            pair = cloud_sync.session(cfg, timeout=10)
            if pair is None:
                return None
            client, token = pair
            return inbox_mod.fetch_pending(None, client, token, seen)

        def then(result, err):
            self._pulling = False
            if err is not None:
                activity.log("error", f"cloud pull: {err}")
                return
            if result is None:
                return
            activity.log("cloud", f"web inbox: {len(result)} to approve")
            self.ctx.web_inbox = result
            if notify and (explicit or self._safe()):  # explicit = Quét lại pressed: refresh whatever page
                self.ctx.notify()
            else:
                self._update_badge(self._last)

        self._pulling = True
        self._in_background(work, then)

    def _update_badge(self, result=None):
        pending = (deliveries.pending_count(self.ctx.conn) + deliveries.unplaced_count(self.ctx.conn)
                   + len(deliveries.count_conflicts(self.ctx.conn)) + len(inbox.items(self.ctx.conn, self.ctx.ws))
                   + len(self.ctx.web_inbox) + len(self.ctx.staff_pushes))
        label = t("nav.pending") + (f"  ({pending})" if pending else "")
        self.nav.item(PENDING).setText(label)
        self.nav.item(PENDING).setForeground(Qt.red if pending else self.nav.palette().text().color())
        parts = []
        if result is not None:
            parts.append(t("main.scan_result", count=len(result.imported)))
            if result.copies:
                parts.append(t("main.scan_copies", count=len(result.copies)))
        if pending:
            parts.append(t("main.pending", count=pending))
        self.status.setText(" · ".join(parts))

    def new_issue_note(self):
        from dibekho.ui.issue_form import open_issue_form

        if open_issue_form(self.ctx, self) is not None:
            self.ctx.notify()

    def show_pending(self):
        self.rescan(quiet=True)
        self.nav.setCurrentRow(PENDING)

    def show_search(self):
        self.nav.setCurrentRow(SEARCH)
        self.search.focus()

    def _restore_geometry(self) -> None:
        """Open the way the window was left (size, place, maximised), if that still fits a screen."""
        saved = getattr(self.ctx.cfg, "_extras", {}).get("window_geometry")
        if isinstance(saved, str):
            try:
                self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii")))
            except (ValueError, UnicodeError):
                pass

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_placed", False):
            self._placed = True
            QTimer.singleShot(0, self._keep_on_screen)  # after the title bar exists: its height counts too

    def _keep_on_screen(self) -> None:
        """The whole window, title bar included, inside the screen's free area (not under the taskbar). A size saved
        on a larger screen or at another zoom must not open half off the screen."""
        if self.isMaximized() or self.isFullScreen():
            return
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        avail = screen.availableGeometry()
        frame = self.frameGeometry()
        extra_w, extra_h = frame.width() - self.width(), frame.height() - self.height()
        w = min(self.width(), avail.width() - extra_w)
        h = min(self.height(), avail.height() - extra_h)
        if (w, h) != (self.width(), self.height()):
            self.resize(w, h)
            frame = self.frameGeometry()
        x = min(max(frame.x(), avail.x()), avail.right() - frame.width() + 1)
        y = min(max(frame.y(), avail.y()), avail.bottom() - frame.height() + 1)
        if (x, y) != (frame.x(), frame.y()):
            self.move(x, y)

    def _save_geometry(self) -> None:
        try:
            extras = self.ctx.cfg.__dict__.setdefault("_extras", {})
            extras["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
            self.ctx.cfg.save()
        except OSError:
            pass

    def _update_sync(self) -> None:
        text = self.sync.status_text()
        self.sync_btn.setText(text)
        self.sync_btn.setVisible(bool(text))

    def _sync_clicked(self) -> None:
        if self.sync.signed_out:  # the session ended (password changed, signed out on the web): ask once more
            from dibekho.ui.login_dialog import sign_in_again

            if sign_in_again(self.ctx.cfg, self) is not None:
                self.sync.signed_out = False
                self.sync.start()
            self._update_sync()
        elif twoway.conflicts(self.ctx.conn):
            ConflictDialog(self.ctx, self).exec()
            self._update_sync()
        else:
            self.sync.start()

    def closeEvent(self, event):
        self._save_geometry()
        self.sync.timer.stop()
        self.sync.send_before_closing()
        self._cloud_backup_on_close()
        self.ctx.close()
        super().closeEvent(event)

    # ------------------------------------------------------------ cloud (docs/cloud/06-cloud-la-goc.md)

    def _cloud_backup_on_close(self):
        """Closing a work session: confirm the staff requests approved here and put a full backup on the cloud when the
        data changed since the last one. Offline or expired session: skip silently -- the next close or Đồng bộ ngay
        catches up. Bounded: each request waits at most CLOSE_TIMEOUT s, and the backup is skipped on a slow line, so
        the window cannot look frozen for a minute."""
        try:
            if approval.is_staff(self.ctx.cfg):  # the backup on the cloud is the owner's
                return
            if not cloud_sync.has_unpushed(self.ctx.conn) and not inbox_mod.applied_map(self.ctx.conn):
                return
            QGuiApplication.setOverrideCursor(Qt.WaitCursor)
            started = time.monotonic()
            pair = cloud_sync.session(self.ctx.cfg, timeout=CLOSE_TIMEOUT)
            if pair is None:
                return
            client, token = pair
            slow = time.monotonic() - started > CLOSE_SLOW
            with_backup = cloud_sync.has_unpushed(self.ctx.conn) and not slow
            cloud_sync.finish_push(self.ctx.conn, self.ctx.cfg, client, token, with_backup=with_backup, ws=self.ctx.ws,
                                   originals_seconds=CLOSE_ORIGINALS)
            if slow:
                activity.log("cloud", "slow line on close: full backup skipped, the next close makes it")
        except CloudError as exc:
            activity.log("error", f"cloud on close: {exc}")
        finally:
            while QGuiApplication.overrideCursor() is not None:
                QGuiApplication.restoreOverrideCursor()

    def _cloud_check_on_open(self):
        """Pull the staff requests into 'Cần xử lý' soon after opening."""
        if self.ctx.conn is None:  # the window is gone or the file is being replaced
            return
        self._pull_async(notify=True)

    # ------------------------------------------------------------ safe moments, staff requests

    def _safe(self) -> bool:
        """No dialog open and the user is not in the middle of typing on Cần xử lý or Kiểm kê."""
        return QApplication.activeModalWidget() is None and self.nav.currentRow() not in UNSAFE_PAGES

    def _typing_in_table(self) -> bool:
        """A cell is being typed in (a stock note): refreshing the table would throw the text away."""
        editor = QApplication.focusWidget()
        viewport = editor.parentWidget() if editor is not None else None
        return viewport is not None and isinstance(viewport.parentWidget(), QAbstractItemView)

    def _watch_tick(self) -> None:
        """A new delivery note is ready in phieu-giao-hang/: read it, when nobody is in the middle of something
        (otherwise at a later tick)."""
        if self.ctx.conn is None:
            return
        try:
            due = self._watch.due(self.ctx.conn, self.ctx.ws)
        except Exception as exc:  # the folder is gone for a moment: never in the way
            activity.log("error", f"watching the notes: {type(exc).__name__}: {exc}")
            return
        if due and self._safe() and not self._typing_in_table():
            self.rescan(auto=True)

    def _inbox_tick(self) -> None:
        if not self.ctx.cfg.cloud_refresh_token:  # the cloud is not set up here (the customers): nothing to ask
            return
        if self.ctx.conn is not None and QApplication.activeModalWidget() is None:
            self._pull_async(notify=True)
