import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QPainter, QWheelEvent
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

from lantopo.exporters import export_scene_svg
from lantopo.models import Link, Node, Topology
from lantopo.ui.canvas import TopologyScene, TopologyView
from lantopo.ui.main_window import MainWindow


def wheel(view, delta):
    p = view.viewport().rect().center()
    event = QWheelEvent(QPointF(p), QPointF(view.viewport().mapToGlobal(p)),
                        QPoint(), QPoint(0, delta), Qt.NoButton, Qt.NoModifier,
                        Qt.NoScrollPhase, False)
    QApplication.sendEvent(view.viewport(), event)


class CanvasExportZoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_svg_background_and_content_are_aligned_off_origin(self):
        scene = TopologyScene()
        view = TopologyView(scene)
        self.addCleanup(view.close)
        bg = view.backgroundBrush().color()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "map.svg"
            for x, y in ((-4500, 8000), (8500, -9000)):
                scene.set_topology(Topology(nodes=[Node(x=x, y=y)]))
                export_scene_svg(scene, path)
                svg = QSvgRenderer(str(path))
                self.assertTrue(svg.isValid())
                img = QImage(svg.defaultSize(), QImage.Format_ARGB32)
                img.fill(Qt.white)
                painter = QPainter(img)
                svg.render(painter)
                painter.end()
                for corner in (img.rect().topLeft(), img.rect().bottomRight()):
                    self.assertEqual(img.pixelColor(corner), bg)
                self.assertNotEqual(img.pixelColor(img.rect().center()), bg)

    def test_zoom_after_large_layout_can_return_to_fit(self):
        w = MainWindow()
        self.addCleanup(w.close)
        w.resize(980, 670)
        w.show()
        self.app.processEvents()
        hub = Node(name="Core")
        others = [Node(name=f"Switch {i}") for i in range(150)]
        w.topology = Topology(nodes=[hub, *others],
                              links=[Link(source=hub.id, target=n.id) for n in others])
        w.scene.set_topology(w.topology)
        w.optimize_layout()
        start = w.view.transform().m11()
        self.assertLess(start, 0.06)
        wheel(w.view, 120)
        self.assertGreater(w.view.transform().m11(), start)
        for _ in range(14):
            wheel(w.view, 120)
        self.assertGreater(w.view.transform().m11(), 0.08)
        for _ in range(18):
            wheel(w.view, -120)
        self.assertAlmostEqual(w.view.transform().m11(), start)
        wheel(w.view, 120)
        self.assertGreater(w.view.transform().m11(), start)
