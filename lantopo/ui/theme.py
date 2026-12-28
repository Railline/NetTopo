CANVAS_BACKGROUND = "#0b0f14"

APP_STYLESHEET = """
QMainWindow, QDialog {
    background: #101418;
    color: #e7edf2;
    font-family: Segoe UI;
    font-size: 10pt;
}
QMenuBar, QMenu {
    background: #151b21;
    color: #e7edf2;
}
QMenu::item:selected {
    background: #276ef1;
}
QToolBar {
    background: #151b21;
    border: 0;
    spacing: 8px;
    padding: 8px;
}
QLabel#appTitle {
    color: #f3f8ff;
    font-size: 15pt;
    font-weight: 700;
    padding: 0 8px 0 2px;
}
QToolButton, QPushButton {
    background: #222b34;
    border: 1px solid #33414f;
    border-radius: 6px;
    color: #edf4fa;
    padding: 7px 12px;
}
QToolButton:hover, QPushButton:hover {
    background: #2a3540;
    border: 1px solid #36d5ff;
    border-bottom-color: #9b5cff;
    border-right-color: #9b5cff;
}
QToolButton:focus, QPushButton:focus, QLineEdit:focus, QComboBox:focus, QListWidget:focus {
    border: 1px solid #61beef;
}
QToolButton:pressed, QPushButton:pressed {
    background: #276ef1;
}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox {
    background: #0d1116;
    border: 1px solid #33414f;
    border-radius: 6px;
    color: #edf4fa;
    padding: 7px;
    selection-background-color: #276ef1;
}
QLabel, QCheckBox {
    color: #dce6ee;
}
QMenu::item:disabled {
    color: #8995a0;
}
QStatusBar {
    background: #151b21;
    color: #b9c6d2;
}
QDockWidget {
    background: #101418;
    color: #e7edf2;
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}
QListWidget, QTreeWidget {
    background: #0d1116;
    border: 1px solid #26313b;
    border-radius: 6px;
    color: #e7edf2;
    alternate-background-color: #121920;
}
"""
