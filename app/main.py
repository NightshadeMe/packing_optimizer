import os
import sys

# Make `python main.py` work from inside app/ as well as `python -m app.main`
# from the parent folder (the package imports below are all `app.*`).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtWidgets import QApplication
from app.database.db import init_db
from app.database.seed import seed
from app.ui.main_window import MainWindow
from app.ui.theme import apply_theme


def main():
    init_db()
    seed()

    app = QApplication(sys.argv)
    apply_theme(app)      # GPV branding: Fusion + brand palette/stylesheet/font
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
