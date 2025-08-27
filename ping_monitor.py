#!/usr/bin/env python3
import sys
import subprocess
import platform
import re
from datetime import datetime, timedelta
from collections import deque
import argparse
import time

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
    def __init__(self, interval=5, target="8.8.8.8", max_time_minutes=30):
        super().__init__()
        self.interval = interval * 1000  # Convert to milliseconds
        self.target = target
        self.max_time_minutes = max_time_minutes
        self.ping_history = deque()  # Keep pings within time window
        self.time_history = deque()  # Store actual timestamps
        self.status_history = deque()  # Track success/failure separately
        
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
        self.graph_widget.setLabel('bottom', 'Time', color='#00ffcc', size='10pt')
        self.graph_widget.setYRange(0, 500)
        self.graph_widget.setFixedHeight(140)
        
        # Style the axes
        self.graph_widget.getAxis('left').setPen('#00ffcc')
        self.graph_widget.getAxis('left').setTextPen('#00ffcc')
        self.graph_widget.getAxis('bottom').setPen('#00ffcc')
        self.graph_widget.getAxis('bottom').setTextPen('#00ffcc')
        
        # Create plot line with neon cyan color for successful pings
        self.plot_line = self.graph_widget.plot([], [], pen=pg.mkPen(color=(0, 255, 204), width=2))
        # Create scatter plot for failed pings
        self.failure_scatter = self.graph_widget.plot([], [], pen=None, symbol='x', symbolBrush=(255, 0, 102), symbolSize=8)
        
        # Add a threshold line at 500ms
        self.threshold_line = self.graph_widget.addLine(y=500, pen=pg.mkPen('#ff0066', width=1, style=Qt.DashLine))
        
        layout.addWidget(self.graph_widget)
        
        self.setLayout(layout)
    
    def setup_ping_worker(self):
        self.ping_worker = PingWorker(self.interval, self.target)
        self.ping_worker.ping_result.connect(self.handle_ping_result)
        self.ping_worker.start()
    
    
    def handle_ping_result(self, ping_time):
        current_time = time.time()
        
        # Clean old data outside time window
        self._clean_old_data(current_time)
        
        if ping_time >= 0:
            # Update display
            self.ping_label.setText(f"{ping_time:.1f} ms")
            
            # Update status indicator
            self.status_indicator.set_status(ping_time <= 500)
            
            # Update history
            self.ping_history.append(ping_time)
            self.time_history.append(current_time)
            self.status_history.append(True)  # Success
        else:
            self.ping_label.setText("Failed")
            self.status_indicator.set_status(False)
            
            # Record failure but don't add to ping_history (to avoid plot issues)
            self.time_history.append(current_time)
            self.status_history.append(False)  # Failure
        
        # Update graph
        self._update_graph()
    
    def _clean_old_data(self, current_time):
        """Remove data older than max_time_minutes"""
        cutoff_time = current_time - (self.max_time_minutes * 60)
        
        while self.time_history and self.time_history[0] < cutoff_time:
            self.time_history.popleft()
            self.status_history.popleft()
            if self.ping_history and len(self.ping_history) > 0:
                # Only remove from ping_history if it corresponds to a successful ping
                if len(self.status_history) < len(self.ping_history) or (self.status_history and self.status_history[0]):
                    self.ping_history.popleft()
    
    def _update_graph(self):
        """Update the graph with current data"""
        if not self.time_history:
            return
            
        # Convert timestamps to relative seconds for display
        current_time = time.time()
        relative_times = [(t - current_time) / 60 for t in self.time_history]  # Convert to minutes ago
        
        # Separate successful pings and failures
        success_times = []
        success_pings = []
        failure_times = []
        failure_y_values = []  # Y position for failure markers
        
        ping_idx = 0
        for i, (rel_time, is_success) in enumerate(zip(relative_times, self.status_history)):
            if is_success and ping_idx < len(self.ping_history):
                success_times.append(rel_time)
                success_pings.append(self.ping_history[ping_idx])
                ping_idx += 1
            elif not is_success:
                failure_times.append(rel_time)
                # Place failure markers at top of current Y range
                y_range = self.graph_widget.getViewBox().viewRange()[1]
                failure_y_values.append(y_range[1] * 0.9)
        
        # Update plots
        self.plot_line.setData(success_times, success_pings)
        self.failure_scatter.setData(failure_times, failure_y_values)
        
        # Auto-scale Y axis for successful pings only
        if success_pings:
            max_ping = max(success_pings)
            min_ping = min(success_pings)
            padding = max(50, (max_ping - min_ping) * 0.1)
            self.graph_widget.setYRange(max(0, min_ping - padding), max_ping + padding)
        
        # Set X axis range to show full time window
        self.graph_widget.setXRange(-self.max_time_minutes, 0)
    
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
    parser.add_argument('--max-time', '-m', type=int, default=30,
                        help='Maximum time window in minutes (default: 30)')
    args = parser.parse_args()
    
    app = QApplication(sys.argv)
    monitor = PingMonitor(interval=args.interval, target=args.target, max_time_minutes=args.max_time)
    monitor.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()