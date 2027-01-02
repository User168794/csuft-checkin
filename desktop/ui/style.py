# -*- coding: utf-8 -*-
"""简笔画风格全局样式：米白底 #FAF6EE + 深灰线条 #3A362F + 点缀色 #E4642F。"""
from utils.paths import DATA_DIR, ensure_runtime_dirs

BG = "#FAF6EE"
CARD = "#FFFDF7"
NAV_BG = "#F6F0E4"
LINE = "#3A362F"
MUTED = "#8B857A"
ACCENT = "#E4642F"
SUCCESS = "#4C7A52"
DANGER = "#C0502F"

APP_QSS = """
* {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI";
    font-size: 14px;
    color: #3A362F;
}
QMainWindow, QDialog { background: #FAF6EE; }
QWidget#Page { background: #FAF6EE; }

/* 左侧导航 */
#NavBar { background: #F6F0E4; border-right: 2px solid #3A362F; }
#AppTitle { font-size: 16px; font-weight: 700; color: #3A362F; }
#AppSub { font-size: 12px; color: #8B857A; }
#NavButton { text-align: left; border: none; background: transparent; }

/* 页面标题 */
#PageTitle { font-size: 20px; font-weight: 700; }
#PageSub { color: #8B857A; font-size: 13px; }

/* 卡片 */
#Card { background: #FFFDF7; border: 2px solid #3A362F; border-radius: 12px; }

/* 按钮 */
QPushButton {
    background: #FFFDF7; border: 2px solid #3A362F; border-radius: 8px;
    padding: 6px 14px; color: #3A362F;
}
QPushButton:hover { background: #F6EDE0; }
QPushButton:pressed { background: #EFE2CF; }
QPushButton:disabled { color: #B9B2A6; border-color: #B9B2A6; background: #F4EFE4; }
QPushButton#Primary { background: #E4642F; border-color: #E4642F; color: #FFFFFF; font-weight: 600; }
QPushButton#Primary:hover { background: #D2571F; border-color: #D2571F; }
QPushButton#Danger { color: #C0502F; border-color: #C0502F; }
QPushButton#Danger:hover { background: #F9E9E3; }
QPushButton:checked { background: #F6EDE0; }

/* 输入控件 */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background: #FFFFFF; border: 2px solid #3A362F; border-radius: 8px;
    padding: 6px 8px;
    selection-background-color: #F3D9C8;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 2px solid #E4642F;
}

/* 标签页 */
QTabWidget::pane { border: none; background: transparent; margin-top: 8px; }
QTabBar::tab {
    background: #EFE7D8; border: 2px solid #3A362F; border-bottom: none;
    border-top-left-radius: 9px; border-top-right-radius: 9px;
    padding: 7px 16px; margin-right: 4px; color: #6E675B;
}
QTabBar::tab:selected { background: #FFFDF7; color: #3A362F; font-weight: 700; }
QTabBar::tab:hover { background: #F8F1E3; }

/* 表格 */
QTableWidget, QListWidget {
    background: #FFFDF7; border: 2px solid #3A362F; border-radius: 12px;
    gridline-color: #ECE4D4;
}
QTableWidget::item { padding: 6px; }
QTableWidget::item:selected { background: #F3E5D8; color: #3A362F; }
QHeaderView::section {
    background: #F6F0E4; border: none; border-bottom: 2px solid #3A362F;
    padding: 8px; font-weight: 700; color: #3A362F;
}
QTableCornerButton::section { background: #F6F0E4; border: none; }
QTableWidget { outline: none; }

/* 复选框 */
QCheckBox { spacing: 8px; }
QCheckBox::indicator {
    width: 18px; height: 18px; border-radius: 5px;
    border: 2px solid #3A362F; background: #FFFFFF;
}
QCheckBox::indicator:checked { border: none; image: url("%CHECK_ICON%"); }

/* 滚动条 */
QScrollBar:vertical { background: transparent; width: 10px; margin: 4px 0; }
QScrollBar::handle:vertical { background: #D8CDB8; border-radius: 5px; min-height: 36px; }
QScrollBar::handle:vertical:hover { background: #C4B69C; }
QScrollBar:horizontal { background: transparent; height: 10px; }
QScrollBar::handle:horizontal { background: #D8CDB8; border-radius: 5px; min-width: 36px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QStatusBar { background: transparent; color: #8B857A; }
QToolTip { background: #FFFDF7; border: 2px solid #3A362F; padding: 6px; border-radius: 6px; }
"""


def ensure_check_icon() -> str:
    """在本地数据目录生成勾选框对勾图标，返回 QSS 可用路径。"""
    ensure_runtime_dirs()
    path = DATA_DIR / "check_icon.png"
    if not path.exists():
        try:
            from PIL import Image, ImageDraw

            im = Image.new("RGBA", (36, 36), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle([2, 2, 33, 33], radius=8, fill=(228, 100, 47, 255))
            d.line([(9, 19), (16, 26), (27, 11)], fill=(255, 253, 247, 255), width=4)
            im.save(path)
        except Exception:
            return ""
    return str(path).replace("\\", "/")


APP_QSS = APP_QSS.replace("%CHECK_ICON%", ensure_check_icon())
