"""界面层公共样式与小组件。"""
import csv
import io
from datetime import date, datetime

import flet as ft

import config
from database.models import TxType

# 子账户中文名
SUB_ACCOUNT_LABELS = {"main": "主账户", "loan": "贷款账户", "welfare": "福利账户"}


def sub_account_label(sub: str) -> str:
    """子账户代码转中文名（主账户/贷款账户/福利账户）。"""
    return SUB_ACCOUNT_LABELS.get(sub or "main", sub or "-")


def parse_flexible_date(text: str, end: bool = False):
    """解析 YYYY-MM-DD（兼容 / 与 . 分隔）日期；end=True 取当天 23:59:59。失败返回 None。"""
    text = (text or "").strip().replace("/", "-").replace(".", "-")
    if not text:
        return None
    try:
        d = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    if end:
        return d.replace(hour=23, minute=59, second=59)
    return d.replace(hour=0, minute=0, second=0)


def _as_datetime(value):
    """把 datetime / date / ISO 字符串统一转成 naive datetime；无法解析返回 None。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day)
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    # 客户端回传的时间带时区，统一去掉 tzinfo，避免 naive/aware 混比报错
    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)
    return dt


def _days_in_month(year: int, month: int) -> int:
    if month == 12:
        nxt = date(year + 1, 1, 1)
    else:
        nxt = date(year, month + 1, 1)
    return (nxt - date(year, month, 1)).days


_WEEKDAY_LABELS = ["一", "二", "三", "四", "五", "六", "日"]

# 弹窗自适应：小屏（APK / 手机浏览器）铺满，大屏限制上限，避免过宽
DIALOG_MIN_WIDTH = 300
DIALOG_MAX_WIDTH = 520
DIALOG_INSET = 12


def dialog_max_width(page, margin: int = 32):
    """按当前界面宽度计算弹窗内容宽度（APK / Web 自适应）；无法获取时返回 None。"""
    width = getattr(page, "width", None)
    try:
        width = float(width)
    except (TypeError, ValueError):
        return None
    if width <= 0:
        return None
    return float(max(DIALOG_MIN_WIDTH, min(width - margin, DIALOG_MAX_WIDTH)))


def install_responsive_dialogs(page):
    """包装 page.show_dialog：让所有 AlertDialog 宽度跟随界面宽度（APK 自动适配）。"""
    original = page.show_dialog

    def show_dialog(dialog, *args, **kwargs):
        try:
            if isinstance(dialog, ft.AlertDialog) and dialog.content is not None:
                target = dialog_max_width(page)
                if target:
                    # 只限定宽度，不设 alignment（否则容器会纵向撑满整个界面）
                    dialog.content = ft.Container(content=dialog.content, width=target)
                    dialog.inset_padding = ft.Padding.symmetric(
                        horizontal=DIALOG_INSET, vertical=DIALOG_INSET
                    )
        except Exception:
            pass
        return original(dialog, *args, **kwargs)

    page.show_dialog = show_dialog
    return original


def open_date_range_picker(page, initial_start=None, initial_end=None, on_ok=None):
    """弹出紧凑的单月日历做区间选择。

    左上角为年份、右上角为月份，中间只有一个月份网格；点一下选开始日，
    再点一下选结束日（若早于开始日则自动交换）。
    确认后回调 on_ok(start, end)：start 取当天 00:00:00，end 取 23:59:59；取消不回调。
    """
    today = datetime.now()
    ref = _as_datetime(initial_start) or today
    view = {"year": ref.year, "month": ref.month}
    picked = {"start": _as_datetime(initial_start), "end": _as_datetime(initial_end)}
    if picked["start"] and picked["end"] and picked["end"] < picked["start"]:
        picked["start"], picked["end"] = picked["end"], picked["start"]

    def day_only(d):
        return date(d.year, d.month, d.day)

    # ---- 头部：年份 + 月份，用 PopupMenuButton（只显示数字，无下拉箭头）----
    GRID_W = 7 * 34 + 6 * 2  # 与下方 7 列日历网格等宽（250）

    def nav_btn(icon, tip, handler):
        """紧凑导航箭头：去掉默认 48px 触控边距，避免挤占年月显示空间。"""
        return ft.IconButton(
            icon, icon_size=18, tooltip=tip, on_click=handler,
            width=24, height=24, padding=0,
        )

    year_text = ft.Text(str(view["year"]), size=14, text_align=ft.TextAlign.CENTER)
    month_text = ft.Text(f"{view['month']}月", size=14, text_align=ft.TextAlign.CENTER)

    def pick_year(y):
        set_view(str(y), None)

    def pick_month(m):
        set_view(None, str(m))

    # 年月标签统一固定宽度并居中：去掉弹出按钮自带的内边距，避免数字右侧
    # 与箭头之间出现多余空隙；两个标签等宽，左右箭头也严格对称。
    LABEL_W = 56

    def label_menu(text_ctrl, items, tip):
        """只显示居中文字的可点击标签（无下拉箭头、无额外内边距）。"""
        return ft.PopupMenuButton(
            content=ft.Container(
                content=text_ctrl,
                width=LABEL_W,
                height=24,
                alignment=ft.Alignment.CENTER,
            ),
            items=items,
            tooltip=tip,
            padding=0,
            border_radius=8,
        )

    year_menu = label_menu(
        year_text,
        [
            ft.PopupMenuItem(content=ft.Text(str(y)), on_click=lambda e, y=y: pick_year(y))
            for y in range(2000, 2101)
        ],
        "选择年份",
    )
    month_menu = label_menu(
        month_text,
        [
            ft.PopupMenuItem(content=ft.Text(f"{m}月"), on_click=lambda e, m=m: pick_month(m))
            for m in range(1, 13)
        ],
        "选择月份",
    )

    header = ft.Row(
        [
            ft.Row(
                [
                    nav_btn(ft.Icons.CHEVRON_LEFT, "上一年", lambda e: shift(-12)),
                    year_menu,
                    nav_btn(ft.Icons.CHEVRON_RIGHT, "下一年", lambda e: shift(12)),
                ],
                spacing=0,
            ),
            ft.Row(
                [
                    nav_btn(ft.Icons.CHEVRON_LEFT, "上个月", lambda e: shift(-1)),
                    month_menu,
                    nav_btn(ft.Icons.CHEVRON_RIGHT, "下个月", lambda e: shift(1)),
                ],
                spacing=0,
            ),
        ],
        width=GRID_W,
        alignment=ft.MainAxisAlignment.CENTER,
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    grid_holder = ft.Column(tight=True, spacing=2)
    summary = ft.Text(size=12, color=PRIMARY)

    def cell_for(d):
        if d is None:
            return ft.Container(width=34, height=34)
        s, e = picked["start"], picked["end"]
        day = day_only(d)
        is_edge = (s and day == day_only(s)) or (e and day == day_only(e))
        in_mid = bool(s and e and day_only(s) < day < day_only(e))
        if is_edge:
            bg, fg = PRIMARY, ft.Colors.WHITE
        elif in_mid:
            bg, fg = "#BBDEFB", ft.Colors.BLACK
        else:
            bg, fg = None, ft.Colors.BLACK
        return ft.Container(
            content=ft.Text(str(d.day), size=12, color=fg, text_align=ft.TextAlign.CENTER),
            width=34,
            height=34,
            border_radius=17,
            bgcolor=bg,
            alignment=ft.Alignment.CENTER,
            ink=True,
            on_click=lambda e, dd=d: pick_day(dd),
        )

    def weekday_row():
        return ft.Row(
            [
                ft.Container(
                    content=ft.Text(w, size=11, color=MUTED, text_align=ft.TextAlign.CENTER),
                    width=34,
                    height=22,
                    alignment=ft.Alignment.CENTER,
                )
                for w in _WEEKDAY_LABELS
            ],
            spacing=2,
            alignment=ft.MainAxisAlignment.CENTER,
        )

    def month_grid():
        y, m = view["year"], view["month"]
        cells = [None] * date(y, m, 1).weekday()
        cells += [date(y, m, i) for i in range(1, _days_in_month(y, m) + 1)]
        while len(cells) % 7:
            cells.append(None)
        return [
            ft.Row(
                [cell_for(c) for c in cells[i:i + 7]],
                spacing=2,
                alignment=ft.MainAxisAlignment.CENTER,
            )
            for i in range(0, len(cells), 7)
        ]

    def summary_text():
        s, e = picked["start"], picked["end"]
        if s and e:
            return f"开始：{s.strftime('%Y-%m-%d')}    结束：{e.strftime('%Y-%m-%d')}"
        if s:
            return f"开始：{s.strftime('%Y-%m-%d')}    结束：请再点一次"
        return "点一下选开始日，再点一下选结束日"

    def refresh():
        year_text.value = str(view["year"])
        month_text.value = f"{view['month']}月"
        grid_holder.controls = [weekday_row(), *month_grid()]
        summary.value = summary_text()
        for c in (year_text, month_text, grid_holder, summary):
            try:
                c.update()
            except Exception:
                pass

    def shift(months):
        total = view["year"] * 12 + (view["month"] - 1) + months
        view["year"], view["month"] = total // 12, total % 12 + 1
        refresh()

    def set_view(year_val, month_val):
        if year_val:
            view["year"] = int(year_val)
        if month_val:
            view["month"] = int(month_val)
        refresh()

    def pick_day(d):
        s, e = picked["start"], picked["end"]
        if s is None or e is not None:
            picked["start"], picked["end"] = d, None
        elif d < s:
            picked["start"], picked["end"] = d, s
        else:
            picked["end"] = d
        refresh()

    def confirm(e):
        s, en = picked["start"], picked["end"]
        page.pop_dialog()
        if not on_ok or s is None:
            return
        if en is None:
            en = s
        on_ok(
            datetime(s.year, s.month, s.day),
            datetime(en.year, en.month, en.day, 23, 59, 59),
        )

    refresh()
    dialog_w = dialog_max_width(page) or (GRID_W + 48)
    page.show_dialog(
        ft.AlertDialog(
            title=ft.Text("选择日期区间"),
            content=ft.Column(
                [header, grid_holder, summary],
                tight=True,
                spacing=8,
                width=dialog_w,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            actions=[
                ft.TextButton("取消", on_click=lambda e: page.pop_dialog()),
                ft.FilledButton("确定", on_click=confirm),
            ],
        )
    )


def csv_bytes(rows) -> bytes:
    """把二维数据转成带 BOM 的 UTF-8 CSV 字节，Excel/WPS 可直接打开。"""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8-sig")


# ---- 品牌色（对标农行绿）----
PRIMARY = ft.Colors.GREEN_600
PRIMARY_DARK = ft.Colors.GREEN_800
DANGER = ft.Colors.RED_400
ACCENT = ft.Colors.ORANGE_700
BLUE = ft.Colors.BLUE_600
WARN_BG = "#FFF8E1"
MUTED = ft.Colors.GREY_600
BG_APP = "#F1F6F2"


def fmt(value) -> str:
    """金额格式化：去掉多余小数位。"""
    return f"{round(float(value), 2):g}"


def money(value, symbol=None) -> str:
    if symbol is None:
        symbol = config.CURRENCY_SYMBOL
    return f"{fmt(value)} {symbol}"


def card(content, padding=16, radius=18, bgcolor=ft.Colors.WHITE, on_click=None, expand=None):
    """统一卡片容器：白底 + 圆角 + 柔和投影。"""
    return ft.Container(
        content=content,
        padding=padding,
        bgcolor=bgcolor,
        border_radius=radius,
        on_click=on_click,
        expand=expand,
        shadow=ft.BoxShadow(blur_radius=12, color="#12000000", offset=ft.Offset(0, 3)),
    )


def reject_button(on_click, label: str = "驳回") -> ft.Control:
    """红色的「驳回」小方框按钮：细边框紧贴文字，不要太大。"""
    return ft.Container(
        content=ft.Text(label, size=12, color=DANGER, weight=ft.FontWeight.W_500),
        padding=ft.Padding.symmetric(horizontal=8, vertical=3),
        border=ft.Border.all(1, DANGER),
        border_radius=8,
        ink=True,
        on_click=on_click,
        tooltip="驳回该申请",
    )


def tight_button_style(extra: "ft.ButtonStyle | None" = None) -> ft.ButtonStyle:
    """统一的按钮样式：内边距收紧，让方框紧贴文字。"""
    style = ft.ButtonStyle(
        padding=ft.Padding.symmetric(horizontal=12, vertical=2),
        visual_density=ft.VisualDensity.COMPACT,
    )
    if extra is not None:
        for field in (
            "color", "bgcolor", "side", "shape", "text_style",
            "icon_color", "icon_size", "overlay_color", "elevation",
        ):
            value = getattr(extra, field, None)
            if value is not None:
                setattr(style, field, value)
    return style


def section(title: str) -> ft.Row:
    """带竖条的小节标题。"""
    return ft.Row(
        [
            ft.Container(width=4, height=18, bgcolor=PRIMARY, border_radius=2),
            ft.Text(title, size=17, weight=ft.FontWeight.W_600, color="#24352B"),
        ],
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )


TX_TITLES = {
    TxType.REWARD: "奖励到账",
    TxType.PENALTY: "违规扣款",
    TxType.REDEEM: "心愿兑换",
    TxType.DEPOSIT: "定期存入",
    TxType.WITHDRAW: "定期取回",
    TxType.INTEREST: "利息收入",
    TxType.ADJUST: "账户调整",
    TxType.TRANSFER: "家人转账",
    TxType.FUND_BUY: "理财买入",
    TxType.FUND_SELL: "理财赎回",
    TxType.WITHDRAW_REAL: "真实取款",
    TxType.LOTTERY: "抽奖支出",
}


def tx_title(tx) -> str:
    return TX_TITLES.get(tx.type, tx.type)


def tx_visual(tx_type: str, amount: float):
    """返回流水的 (图标, 主色, 浅底色)，红蓝区分奖惩。"""
    if amount > 0:
        return ft.Icons.TRENDING_UP, PRIMARY, "#E8F5E9"
    if tx_type == TxType.REDEEM:
        return ft.Icons.REDEEM, ACCENT, "#FFF3E0"
    if tx_type == TxType.DEPOSIT:
        return ft.Icons.LOCK, ft.Colors.INDIGO_400, "#E8EAF6"
    if tx_type == TxType.WITHDRAW:
        return ft.Icons.SAVINGS, BLUE, "#E3F2FD"
    if tx_type == TxType.TRANSFER:
        return ft.Icons.SEND, BLUE, "#E3F2FD"
    if tx_type == TxType.FUND_BUY:
        return ft.Icons.ACCOUNT_BALANCE_WALLET, ACCENT, "#FFF3E0"
    if tx_type == TxType.FUND_SELL:
        return ft.Icons.ACCOUNT_BALANCE_WALLET, PRIMARY, "#E8F5E9"
    if tx_type == TxType.WITHDRAW_REAL:
        return ft.Icons.ACCOUNT_BALANCE, ft.Colors.BLUE_GREY_400, "#ECEFF1"
    if tx_type == TxType.LOTTERY:
        return ft.Icons.CASINO, ft.Colors.PURPLE_400, "#F3E5F5"
    return ft.Icons.TRENDING_DOWN, DANGER, "#FFEBEE"
