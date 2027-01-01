"""Dark "control room" theme for ONVIF Deck.

All colours live here so the widgets, the video wall and the PTZ panel share
one palette.  Keep the accent teal for primary actions only; status colours
(info / warn / error / ok) are reserved for state.
"""

from __future__ import annotations

BG = "#0a0e13"
SIDEBAR = "#070a0e"
PANEL = "#10161d"
CARD = "#151c25"
INPUT = "#1b2430"
BORDER = "#222c38"
BORDER_STRONG = "#2c3846"
TEXT = "#e6edf3"
TEXT_2 = "#9aa7b4"
TEXT_MUTED = "#6b7785"
ACCENT = "#2dd4bf"
ACCENT_STRONG = "#14b8a6"
ON_ACCENT = "#04201c"
INFO = "#38bdf8"
WARN = "#fbbf24"
ERROR = "#f87171"
OK = "#34d399"

MONO = '"SF Mono", Menlo, Consolas, "JetBrains Mono", "Noto Sans Mono CJK SC", monospace'

APP_STYLE = f"""
QWidget {{
  color: {TEXT};
  font-size: 13px;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
               "Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC",
               "WenQuanYi Zen Hei", sans-serif;
}}
QMainWindow, QWidget#appRoot, QWidget#workspace, QWidget#page,
QStackedWidget#pageStack, QDialog {{ background: {BG}; }}
QLabel {{ background: transparent; }}

/* Sidebar */
QFrame#sidebar {{ background: {SIDEBAR}; border: 0; border-right: 1px solid {BORDER}; }}
QLabel#brand {{ color: #f5f8fa; font-size: 15px; font-weight: 700; letter-spacing: 0.3px; }}
QLabel#brandSub {{ color: {TEXT_MUTED}; font-size: 11px; }}
QLabel#sidebarSection {{
  color: #4f5b68; font-size: 10px; font-weight: 700; padding-left: 8px; letter-spacing: 1px;
}}
QFrame#sidebarStatusCard {{
  background: {PANEL}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QLabel#sidebarStatusTitle {{ color: {TEXT}; font-size: 11px; font-weight: 600; }}
QLabel#sidebarStatusSub {{ color: {TEXT_MUTED}; font-size: 10px; }}
QLabel#sidebarVersion {{ color: #4f5b68; font-size: 11px; padding-top: 2px; }}
QPushButton#navButton {{
  background: transparent; color: {TEXT_2}; border: 0; border-radius: 9px;
  padding: 9px 12px 9px 12px; text-align: left; font-weight: 500; font-size: 13px;
}}
QPushButton#navButton:hover {{ background: #11181f; color: {TEXT}; }}
QPushButton#navButton[active="true"] {{
  background: rgba(45, 212, 191, 0.10); color: #f5f8fa; font-weight: 600;
}}

/* Top bar */
QFrame#topBar {{ background: {BG}; border-bottom: 1px solid {BORDER}; }}
QLabel#pageTitle {{ font-size: 19px; font-weight: 600; color: #f5f8fa; }}
QLabel#pageSubtitle {{ color: {TEXT_MUTED}; font-size: 11px; }}
QLabel#summaryChip {{
  background: {PANEL}; color: {TEXT_2}; border: 1px solid {BORDER};
  border-radius: 13px; padding: 4px 12px; font-weight: 500; font-size: 12px;
}}
QLabel#onlineChip {{
  background: rgba(52, 211, 153, 0.10); color: {OK}; border: 1px solid rgba(52, 211, 153, 0.30);
  border-radius: 13px; padding: 4px 12px; font-weight: 600; font-size: 12px;
}}
QLabel#onlineChip[state="working"] {{
  background: rgba(56, 189, 248, 0.10); color: {INFO}; border: 1px solid rgba(56, 189, 248, 0.32);
}}
QLabel#onlineChip[state="error"] {{
  background: rgba(248, 113, 113, 0.10); color: {ERROR}; border: 1px solid rgba(248, 113, 113, 0.32);
}}

/* Buttons */
QPushButton, QToolButton {{
  background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 7px 12px; font-weight: 500;
}}
QPushButton:hover, QToolButton:hover {{ background: #232e3b; border-color: #3a4757; }}
QPushButton:pressed, QToolButton:pressed {{ background: #2a3646; }}
QPushButton:disabled, QToolButton:disabled {{
  color: #4f5b68; background: {PANEL}; border-color: {BORDER};
}}
QPushButton:focus, QToolButton:focus {{ outline: 0; }}
QPushButton#primary, QPushButton#miniPrimary {{
  background: {ACCENT}; color: {ON_ACCENT}; border: 1px solid {ACCENT}; font-weight: 600;
}}
QPushButton#primary:hover, QPushButton#miniPrimary:hover {{
  background: #5eead4; border-color: #5eead4;
}}
QPushButton#primary:pressed, QPushButton#miniPrimary:pressed {{
  background: {ACCENT_STRONG}; border-color: {ACCENT_STRONG};
}}
QPushButton#primary:disabled, QPushButton#miniPrimary:disabled {{
  background: #163c3a; border-color: #163c3a; color: #4b7c76;
}}
QPushButton#miniPrimary {{ padding: 5px 10px; font-size: 11px; border-radius: 7px; }}
QPushButton#compactBtn {{ padding: 5px 9px; font-size: 11px; border-radius: 7px; }}
QPushButton#compactBtn[copied="true"], QToolButton#inlineCopyBtn[copied="true"] {{
  background: rgba(52, 211, 153, 0.14); color: {OK}; border-color: rgba(52, 211, 153, 0.45);
}}
QPushButton#danger {{
  background: rgba(248, 113, 113, 0.08); color: {ERROR}; border: 1px solid rgba(248, 113, 113, 0.35);
}}
QPushButton#danger:hover {{ background: rgba(248, 113, 113, 0.16); border-color: {ERROR}; }}
QPushButton#danger:disabled {{
  background: {PANEL}; color: #4f5b68; border-color: {BORDER};
}}
QPushButton#segmented {{
  background: {PANEL}; color: {TEXT_2}; border: 1px solid {BORDER};
  border-radius: 8px; padding: 6px 15px; font-weight: 500;
}}
QPushButton#segmented:hover {{ background: {INPUT}; color: {TEXT}; }}
QPushButton#segmented:checked {{
  background: rgba(45, 212, 191, 0.14); color: {ACCENT}; border-color: rgba(45, 212, 191, 0.55);
  font-weight: 600;
}}
QPushButton#filterChip {{
  background: {PANEL}; color: {TEXT_2}; border: 1px solid {BORDER};
  border-radius: 13px; padding: 4px 12px; font-size: 11px; font-weight: 500;
}}
QPushButton#filterChip:hover {{ background: {INPUT}; color: {TEXT}; }}
QPushButton#filterChip:checked {{
  background: {TEXT}; color: {BG}; border-color: {TEXT}; font-weight: 600;
}}
QToolButton#inlineCopyBtn {{
  background: {INPUT}; border: 1px solid {BORDER_STRONG}; border-radius: 6px; padding: 0;
}}
QToolButton#cardCopyBtn {{
  background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 7px; padding: 0 8px; font-size: 11px; font-weight: 500;
}}
QToolButton#cardCopyBtn:hover {{ background: #232e3b; border-color: #3a4757; }}
QPushButton#toggleBtn {{
  background: {PANEL}; color: {TEXT_2}; border: 1px solid {BORDER}; padding: 6px 12px;
}}
QPushButton#toggleBtn:hover {{ background: {INPUT}; color: {TEXT}; }}
QPushButton#toggleBtn:checked {{
  background: rgba(251, 191, 36, 0.12); color: {WARN}; border-color: rgba(251, 191, 36, 0.5);
  font-weight: 600;
}}

/* Inputs & ComboBoxes */
QLineEdit, QSpinBox {{
  background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
  padding: 7px 10px; selection-background-color: {ACCENT_STRONG}; selection-color: {ON_ACCENT};
}}
QLineEdit:hover {{ border-color: #3a4757; }}
QLineEdit:focus, QSpinBox:focus {{ border-color: {ACCENT}; background: #1e2834; }}
QLineEdit:disabled {{ color: #4f5b68; background: {PANEL}; }}
QComboBox {{
  background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 6px 28px 6px 10px; font-weight: 500;
}}
QComboBox:hover {{ border-color: #3a4757; }}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ width: 0; border: 0; background: transparent; }}
QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
QComboBox QAbstractItemView {{
  background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 4px; outline: 0;
  selection-background-color: rgba(45, 212, 191, 0.16); selection-color: #f5f8fa;
}}
QComboBox[darkCombo="true"] {{
  background: #111820; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 6px; padding: 3px 26px 3px 8px; font-size: 11px; font-weight: 500;
}}
QComboBox[darkCombo="true"]:hover {{ background: #18212b; border-color: #3a4757; }}
QComboBox[darkCombo="true"] QAbstractItemView {{
  background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  selection-background-color: rgba(45, 212, 191, 0.18); selection-color: #ffffff;
}}
QCheckBox {{ color: {TEXT_2}; spacing: 8px; }}
QCheckBox::indicator {{
  width: 15px; height: 15px; border-radius: 4px; border: 1px solid #3a4757; background: {INPUT};
}}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

/* Sliders */
QSlider::groove:horizontal {{ height: 4px; background: {BORDER_STRONG}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{
  background: #f5f8fa; border: 2px solid {ACCENT}; width: 12px; height: 12px;
  margin: -6px 0; border-radius: 8px;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}
QSlider::handle:horizontal:disabled {{ border-color: #3a4757; background: #4f5b68; }}
QSlider::sub-page:horizontal:disabled {{ background: #3a4757; }}

/* Containers */
QFrame#toolbar, QFrame#devicePane, QFrame#deviceInspector,
QFrame#credentialsListPane, QFrame#credentialsPanel, QFrame#logPageCard, QFrame#ptzPanel {{
  background: {PANEL}; border: 1px solid {BORDER}; border-radius: 12px;
}}
QFrame#devicePane {{ min-width: 316px; max-width: 348px; }}
QFrame#credentialsListPane {{ min-width: 296px; max-width: 332px; }}
QScrollArea, QScrollArea > QWidget > QWidget, QWidget#scrollBody {{
  background: transparent; border: 0;
}}

/* Typography & badges */
QLabel#sectionTitle {{ font-size: 13px; font-weight: 600; color: #f5f8fa; }}
QLabel#inspectorTitle, QLabel#formTitle {{ font-size: 18px; font-weight: 600; color: #f5f8fa; }}
QLabel#cardHeading {{ font-size: 13px; font-weight: 600; color: #f5f8fa; }}
QLabel#fieldLabelStrong {{ font-size: 12px; font-weight: 600; color: {TEXT}; }}
QLabel#emptyIcon {{ color: #3a4757; font-size: 42px; }}
QLabel#emptyTitle {{ font-size: 15px; font-weight: 600; color: {TEXT}; }}
QFrame#emptyState {{
  background: #0d1218; border: 1px dashed {BORDER_STRONG}; border-radius: 10px;
}}
QLabel#deviceName {{ font-size: 13px; font-weight: 600; color: #f5f8fa; }}
QLabel#badge {{
  background: {INPUT}; color: {TEXT_2}; border-radius: 6px;
  padding: 2px 7px; font-size: 10px; font-weight: 600;
}}
QLabel#protocolBadge {{
  background: rgba(56, 189, 248, 0.10); color: {INFO}; border: 1px solid rgba(56, 189, 248, 0.30);
  border-radius: 6px; padding: 2px 7px; font-size: 10px; font-weight: 600;
}}
QLabel#ptzBadge {{
  background: rgba(45, 212, 191, 0.10); color: {ACCENT}; border: 1px solid rgba(45, 212, 191, 0.32);
  border-radius: 6px; padding: 2px 7px; font-size: 10px; font-weight: 600;
}}
QLabel#credBadgeCustom {{
  background: rgba(251, 191, 36, 0.10); color: {WARN}; border: 1px solid rgba(251, 191, 36, 0.32);
  border-radius: 6px; padding: 2px 7px; font-size: 10px; font-weight: 600;
}}
QLabel#metricChip {{
  background: {INPUT}; color: {TEXT_2}; border-radius: 5px;
  padding: 2px 7px; font-size: 11px; font-family: {MONO};
}}
QLabel#muted, QLabel#fieldName {{ color: {TEXT_MUTED}; font-size: 11px; }}
QLabel#monoMuted {{ color: {TEXT_MUTED}; font-size: 11px; font-family: {MONO}; }}
QLabel#hint {{ color: {TEXT_MUTED}; font-size: 11px; }}
QLabel#urlPreviewHint {{
  color: {INFO}; font-size: 11px; background: rgba(56, 189, 248, 0.08);
  border-radius: 6px; padding: 5px 8px; font-family: {MONO};
}}
QLabel#dialogError {{ color: {ERROR}; font-size: 12px; font-weight: 600; }}
QLabel#cardStatus {{ color: {OK}; font-size: 11px; font-weight: 500; }}
QLabel#cardStatus[error="true"] {{ color: {ERROR}; }}
QLabel#fieldValue {{ color: {TEXT}; font-size: 12px; }}
QLabel#monoFieldValue {{ color: {TEXT}; font-size: 11px; font-family: {MONO}; }}

/* Lists & cards */
QListWidget#deviceList {{ background: transparent; border: 0; outline: 0; }}
QListWidget#deviceList::item {{ background: transparent; border: 0; }}
QFrame#deviceCard, QFrame#credTargetRow {{
  background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QFrame#deviceCard:hover, QFrame#credTargetRow:hover {{
  border-color: #3a4757; background: #18202a;
}}
QFrame#deviceCard[selected="true"], QFrame#credTargetRow[selected="true"] {{
  border: 1px solid rgba(45, 212, 191, 0.7); background: #12201f;
}}
QFrame#contentCard {{
  background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px;
}}
QFrame#wideStreamRow {{
  background: #111820; border: 1px solid {BORDER}; border-radius: 9px;
}}
QFrame#wideStreamRow:hover {{ border-color: #3a4757; }}
QLabel#roleBadgeMain {{
  background: rgba(56, 189, 248, 0.12); color: {INFO}; border-radius: 6px;
  padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QLabel#roleBadgeSub {{
  background: rgba(45, 212, 191, 0.12); color: {ACCENT}; border-radius: 6px;
  padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QLabel#roleBadgeAux {{
  background: {INPUT}; color: {TEXT_2}; border-radius: 6px;
  padding: 3px 8px; font-size: 11px; font-weight: 600;
}}
QLabel#streamName {{ font-weight: 600; font-size: 12px; color: #f5f8fa; }}
QLineEdit#streamUri {{
  background: #0d1218; color: {TEXT_2}; border: 1px solid {BORDER};
  border-radius: 6px; padding: 6px 9px; font-size: 11px; font-family: {MONO};
}}
QLabel#securityHint {{
  background: rgba(56, 189, 248, 0.07); color: #a5d8f3; border: 1px solid rgba(56, 189, 248, 0.25);
  border-radius: 8px; padding: 10px 12px; font-size: 12px;
}}
QFrame#tipCard {{
  background: {CARD}; border: 1px solid {BORDER}; border-radius: 9px;
}}

/* Video wall */
QFrame#videoWall {{
  background: #06090d; border: 1px solid {BORDER}; border-radius: 12px;
}}
QFrame#videoTile {{
  background: #04070a; border: 1px solid #1a222c; border-radius: 9px;
}}
QFrame#videoTile[active="true"] {{ border: 1px solid {ACCENT}; }}
QFrame#videoHeader, QFrame#videoFooter {{ background: #0c1117; border: 0; }}
QFrame#videoHeader {{ border-bottom: 1px solid #18202a; }}
QFrame#videoFooter {{ border-top: 1px solid #18202a; }}
QLabel#videoTitle {{ color: #f5f8fa; font-weight: 600; font-size: 12px; }}
QLabel#videoMeta {{ color: {TEXT_2}; font-size: 11px; font-family: {MONO}; }}
QLabel#videoState {{ color: {TEXT_MUTED}; font-size: 11px; font-weight: 500; }}
QLabel#tileCodecChip {{
  background: #131b24; color: #7dd3fc; border-radius: 4px;
  padding: 1px 6px; font-size: 10px; font-weight: 600; font-family: {MONO};
}}
QToolButton#tileToolBtn {{
  background: #131b24; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 6px; padding: 0; font-size: 12px; font-weight: 500;
}}
QToolButton#tileToolBtn:hover {{ background: #1e2834; border-color: #3a4757; }}
QToolButton#tileToolBtn:checked {{ background: rgba(45, 212, 191, 0.18); border-color: {ACCENT}; }}
QToolButton#tileToolBtn:disabled {{
  background: #0c1117; color: #3a4757; border-color: #18202a;
}}
QPushButton#tileRetryButton {{
  background: {ACCENT}; color: {ON_ACCENT}; border: 1px solid {ACCENT};
  border-radius: 15px; padding: 4px 12px; font-size: 12px; font-weight: 600;
}}
QPushButton#tileRetryButton:hover {{ background: #5eead4; }}

/* PTZ panel */
QLabel#ptzTitle {{ font-size: 13px; font-weight: 600; color: #f5f8fa; }}
QLabel#ptzTarget {{ color: {TEXT_2}; font-size: 11px; }}
QLabel#ptzSection {{
  color: #4f5b68; font-size: 10px; font-weight: 700; letter-spacing: 1px;
}}
QLabel#ptzHint {{
  color: {TEXT_MUTED}; font-size: 11px; background: #0d1218;
  border: 1px dashed {BORDER_STRONG}; border-radius: 8px; padding: 10px;
}}
QLabel#ptzSpeedValue {{ color: {ACCENT}; font-size: 11px; font-family: {MONO}; }}
QToolButton#ptzHoldBtn {{
  background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 0; font-size: 11px;
}}
QToolButton#ptzHoldBtn:hover {{ border-color: {ACCENT}; }}
QToolButton#ptzHoldBtn:pressed {{ background: rgba(45, 212, 191, 0.22); border-color: {ACCENT}; }}
QListWidget#ptzPresetList {{
  background: #0d1218; border: 1px solid {BORDER}; border-radius: 8px; outline: 0; padding: 3px;
}}
QListWidget#ptzPresetList::item {{
  color: {TEXT}; padding: 6px 8px; border-radius: 6px;
}}
QListWidget#ptzPresetList::item:hover {{ background: {INPUT}; }}
QListWidget#ptzPresetList::item:selected {{
  background: rgba(45, 212, 191, 0.16); color: #f5f8fa;
}}

/* Logs */
QTextEdit#logEdit {{
  background: #06090d; color: {TEXT}; border: 1px solid {BORDER};
  border-radius: 9px; padding: 12px; font-size: 12px; font-family: {MONO};
  selection-background-color: rgba(45, 212, 191, 0.3);
}}

/* Status bar, scrollbars, menus, tooltips */
QStatusBar {{
  background: {SIDEBAR}; border-top: 1px solid {BORDER}; color: {TEXT_MUTED}; font-size: 11px;
}}
QStatusBar QLabel {{ color: {TEXT_MUTED}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2a3542; border-radius: 4px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: #3a4757; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #2a3542; border-radius: 4px; min-width: 28px; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QMenu {{
  background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 8px; padding: 5px;
}}
QMenu::item {{ padding: 6px 18px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: rgba(45, 212, 191, 0.16); color: #ffffff; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QToolTip {{
  background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_STRONG};
  border-radius: 6px; padding: 5px 8px; font-size: 11px;
}}
QMessageBox {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
"""
