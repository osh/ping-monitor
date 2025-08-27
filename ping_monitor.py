#!/usr/bin/env python3
import sys
import subprocess
import platform
import re
from datetime import datetime
from collections import deque
import argparse

from PyQt5.QtWidgets import QApplication, QWidget, QVBoxLayout, QLabel, QHBoxLayout
from PyQt5.QtCore import QTimer, pyqtSignal, QThread, Qt
from PyQt5.QtGui import QPalette, QColor, QPainter, QPen, QFont
import pyqtgraph as pg


class PingWorker(QThread):
    ping_result = pyqtSignal(float)  # emits ping time in ms, or -1 if failed
    ping_requested = pyqtSignal()
    
    def __init__(self, interval, target):
        super().__init__()
        self.target = target
        self.running = True
        self.interval = interval
    
    def run(self):
        while self.running:
            try:
                # Platform-specific ping command
                if platform.system().lower() == "windows":
                    cmd = ["ping", "-n", "1", "-w", "1000", self.target]
                    pattern = r"time=(\d+)ms"
                else:
                    cmd = ["ping", "-c", "1", "-t", "2", self.target]  # Use -t for timeout on macOS
                    # Match either "time=X ms" format or "min/avg/max" format
                    pattern = r"time=(\d+\.?\d*)\s*ms|min/avg/max/stddev\s*=\s*(\d+\.?\d*)/(\d+\.?\d*)"
                
                result = subprocess.run(cmd, capture_output=True, text=True)
                
                if result.returncode == 0:
                    # Extract ping time from output
                    match = re.search(pattern, result.stdout)
                    if match:
                        # Check which pattern matched
                        if match.group(1):  # time=X ms format
                            ping_time = float(match.group(1))
                        elif match.group(3):  # min/avg/max format - use average
                            ping_time = float(match.group(3))
                        else:
                            ping_time = -1
                        
                        if ping_time > 0:
                            self.ping_result.emit(ping_time)
                        else:
                            self.ping_result.emit(-1)
                    else:
                        self.ping_result.emit(-1)
                else:
                    self.ping_result.emit(-1)
            except Exception:
                self.ping_result.emit(-1)
            
            # Wait for the interval
            self.msleep(self.interval)
    
    def stop(self):
        self.running = False


class StatusIndicator(QWidget):
    def __init__(self):
        super().__init__()
        self.status_color = QColor(200, 200, 200)  # Gray initially
        self.setFixedSize(30, 30)
    
    def set_status(self, is_good):
        if is_good:
            self.status_color = QColor(0, 255, 204)  # Neon cyan
        else:
            self.status_color = QColor(255, 0, 102)  # Neon pink/red
        self.update()
    
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(self.status_color)
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(2, 2, 26, 26)


class PingMonitor(QWidget):
    def __init__(self, interval=5, target="8.8.8.8"):
        super().__init__()
        self.interval = interval * 1000  # Convert to milliseconds
        self.target = target
        self.ping_history = deque(maxlen=50)  # Keep last 50 pings
        self.time_history = deque(maxlen=50)
        
        self.init_ui()
        self.setup_ping_worker()
    
    def init_ui(self):
        self.setWindowTitle("Ping Monitor")
        self.setFixedSize(280, 200)
        
        # Make window stay on top
        self.setWindowFlags(Qt.WindowStaysOnTopHint)
        
        # Set dark theme
        self.setStyleSheet("""
            QWidget {
                background-color: #0a0e27;
                color: #00ffcc;
            }
            QLabel {
                color: #00ffcc;
            }
        """)
        
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        
        # Top row: Status indicator and current ping
        top_layout = QHBoxLayout()
        top_layout.setSpacing(10)
        
        self.status_indicator = StatusIndicator()
        top_layout.addWidget(self.status_indicator)
        
        self.ping_label = QLabel("Waiting...")
        self.ping_label.setFont(QFont("Courier", 12, QFont.Bold))
        top_layout.addWidget(self.ping_label)
        
        # Target label
        self.target_label = QLabel(f"→ {self.target}")
        self.target_label.setFont(QFont("Courier", 10))
        self.target_label.setStyleSheet("color: #ff00ff;")
        top_layout.addWidget(self.target_label)
        
        top_layout.addStretch()
        layout.addLayout(top_layout)
        
        # Graph with cyberpunk theme
        self.graph_widget = pg.PlotWidget()
        self.graph_widget.setBackground('#0a0e27')
        self.graph_widget.showGrid(x=True, y=True, alpha=0.2)
        self.graph_widget.setLabel('left', 'Ping (ms)', color='#00ffcc', size='10pt')
        self.graph_widget.setYRange(0, 1000)
        self.graph_widget.hideAxis('bottom')
        self.graph_widget.setFixedHeight(140)
        
        # Style the axes
        self.graph_widget.getAxis('left').setPen('#00ffcc')
        self.graph_widget.getAxis('left').setTextPen('#00ffcc')
        
        # Create plot line with neon cyan color
        self.plot_line = self.graph_widget.plot([], [], pen=pg.mkPen(color=(0, 255, 204), width=2))
        
        # Add a threshold line at 500ms
        self.threshold_line = self.graph_widget.addLine(y=500, pen=pg.mkPen('#ff0066', width=1, style=Qt.DashLine))
        
        layout.addWidget(self.graph_widget)
        
        self.setLayout(layout)
    
    def setup_ping_worker(self):
        self.ping_worker = PingWorker(self.interval, self.target)
        self.ping_worker.ping_result.connect(self.handle_ping_result)
        self.ping_worker.start()
    
    
    def handle_ping_result(self, ping_time):
        if ping_time >= 0:
            # Update display
            self.ping_label.setText(f"{ping_time:.1f} ms")
            
            # Update status indicator
            self.status_indicator.set_status(ping_time <= 500)
            
            # Update history
            self.ping_history.append(ping_time)
            self.time_history.append(len(self.ping_history))
            
            # Update graph
            self.plot_line.setData(list(self.time_history), list(self.ping_history))
            
            # Auto-scale Y axis if needed
            if self.ping_history:
                max_ping = max(self.ping_history)
                if max_ping > 900:
                    self.graph_widget.setYRange(0, max_ping + 100)
        else:
            self.ping_label.setText("Failed")
            self.status_indicator.set_status(False)
            
            # Add a high value to show failure on graph
            self.ping_history.append(1000)
            self.time_history.append(len(self.ping_history))
            self.plot_line.setData(list(self.time_history), list(self.ping_history))
    
    def closeEvent(self, event):
        self.ping_worker.stop()
        self.ping_worker.wait()
        event.accept()


def main():
    parser = argparse.ArgumentParser(description='Monitor ping latency with cyberpunk UI')
    parser.add_argument('--interval', '-i', type=int, default=5,
                        help='Ping interval in seconds (default: 5)')
    parser.add_argument('--target', '-t', type=str, default='8.8.8.8',
                        help='Target IP address to ping (default: 8.8.8.8)')
    args = parser.parse_args()
    
    app = QApplication(sys.argv)
    monitor = PingMonitor(interval=args.interval, target=args.target)
    monitor.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()