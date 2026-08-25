import sys
from PySide6.QtWidgets import QApplication
from app.database.db import init_db
from app.database.seed import seed
from app.ui.main_window import MainWindow


def main():
    init_db()
    seed()

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
