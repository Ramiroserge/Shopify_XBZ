"""
Simple health check server for the ETL application.

This provides HTTP endpoints for fly.io health checks and monitoring.
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Dict, Any

logger = logging.getLogger(__name__)


class HealthHandler(BaseHTTPRequestHandler):
    """HTTP request handler for health checks."""
    
    def do_GET(self):
        """Handle GET requests."""
        if self.path == '/health':
            self.handle_health_check()
        elif self.path == '/status':
            self.handle_status_check()
        else:
            self.send_error(404, "Not Found")
    
    def handle_health_check(self):
        """Handle basic health check."""
        try:
            health_status = self.get_health_status()
            
            if health_status['status'] == 'healthy':
                self.send_response(200)
            else:
                self.send_response(503)  # Service Unavailable
            
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            
            response = json.dumps(health_status, indent=2)
            self.wfile.write(response.encode('utf-8'))
            
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            self.send_error(500, "Internal Server Error")
    
    def handle_status_check(self):
        """Handle detailed status check."""
        try:
            status = self.get_detailed_status()
            
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            
            response = json.dumps(status, indent=2)
            self.wfile.write(response.encode('utf-8'))
            
        except Exception as e:
            logger.error(f"Status check failed: {e}")
            self.send_error(500, "Internal Server Error")
    
    def get_health_status(self) -> Dict[str, Any]:
        """Get basic health status."""
        checks = []
        overall_healthy = True
        
        # Check logs directory
        logs_dir = Path('/app/logs')
        if logs_dir.exists() and logs_dir.is_dir():
            checks.append({
                'name': 'logs_directory',
                'status': 'healthy',
                'message': 'Logs directory accessible'
            })
        else:
            checks.append({
                'name': 'logs_directory',
                'status': 'unhealthy',
                'message': 'Logs directory not accessible'
            })
            overall_healthy = False
        
        # Check data directory
        data_dir = Path('/app/data/output')
        if data_dir.exists() and data_dir.is_dir():
            checks.append({
                'name': 'data_directory',
                'status': 'healthy',
                'message': 'Data directory accessible'
            })
        else:
            checks.append({
                'name': 'data_directory',
                'status': 'unhealthy',
                'message': 'Data directory not accessible'
            })
            overall_healthy = False
        
        # Check recent log activity
        log_file = Path('/app/logs/etl_process.log')
        if log_file.exists():
            mod_time = datetime.fromtimestamp(log_file.stat().st_mtime)
            age = datetime.now() - mod_time
            
            if age < timedelta(hours=2):  # Log activity within 2 hours is considered healthy
                checks.append({
                    'name': 'log_activity',
                    'status': 'healthy',
                    'message': f'Recent log activity ({age.total_seconds():.0f}s ago)'
                })
            else:
                checks.append({
                    'name': 'log_activity',
                    'status': 'warning',
                    'message': f'No recent log activity ({age.total_seconds():.0f}s ago)'
                })
        else:
            checks.append({
                'name': 'log_activity',
                'status': 'warning',
                'message': 'No log file found'
            })
        
        return {
            'status': 'healthy' if overall_healthy else 'unhealthy',
            'timestamp': datetime.now().isoformat(),
            'checks': checks
        }
    
    def get_detailed_status(self) -> Dict[str, Any]:
        """Get detailed application status."""
        status = {
            'application': 'xbz-shopify-etl',
            'timestamp': datetime.now().isoformat(),
            'uptime': self.get_uptime(),
            'directories': {},
            'logs': {},
            'environment': {}
        }
        
        # Check directories
        for dir_name, dir_path in [
            ('logs', os.getenv('LOG_DIR', '/app/logs')),
            ('data_output', os.getenv('OUTPUT_DIR', '/app/data/output')),
            ('data_input', '/app/data/input'),
            ('data_volume', '/data')
        ]:
            path = Path(dir_path)
            status['directories'][dir_name] = {
                'exists': path.exists(),
                'is_directory': path.is_dir() if path.exists() else False,
                'writable': path.is_dir() and path.stat().st_mode & 0o200 if path.exists() else False
            }
        
        # Check log files
        logs_dir = Path('/app/logs')
        if logs_dir.exists():
            log_files = list(logs_dir.glob('*.log'))
            status['logs']['files'] = []
            
            for log_file in log_files:
                try:
                    stat = log_file.stat()
                    status['logs']['files'].append({
                        'name': log_file.name,
                        'size': stat.st_size,
                        'modified': datetime.fromtimestamp(stat.st_mtime).isoformat()
                    })
                except Exception as e:
                    status['logs']['files'].append({
                        'name': log_file.name,
                        'error': str(e)
                    })
        
        # Environment info
        status['environment'] = {
            'python_path': os.environ.get('PYTHONPATH', ''),
            'env': os.environ.get('ENV', ''),
            'log_level': os.environ.get('LOG_LEVEL', '')
        }
        
        return status
    
    def get_uptime(self) -> str:
        """Get application uptime."""
        # This is a simple implementation - in a real app you'd track start time
        uptime_file = Path('/tmp/app_start_time')
        
        if not uptime_file.exists():
            # Create start time file
            uptime_file.write_text(str(time.time()))
            return "Just started"
        
        try:
            start_time = float(uptime_file.read_text().strip())
            uptime_seconds = time.time() - start_time
            
            hours = int(uptime_seconds // 3600)
            minutes = int((uptime_seconds % 3600) // 60)
            seconds = int(uptime_seconds % 60)
            
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        except (ValueError, FileNotFoundError):
            return "Unknown"
    
    def log_message(self, format, *args):
        """Override to reduce logging noise."""
        pass  # Suppress default request logging


def start_health_server(port: int = 8000):
    """Start the health check server in a background thread."""
    def run_server():
        try:
            server = HTTPServer(('0.0.0.0', port), HealthHandler)
            logger.info(f"Health server started on port {port}")
            server.serve_forever()
        except Exception as e:
            logger.error(f"Health server failed to start: {e}")
    
    # Start server in daemon thread
    thread = threading.Thread(target=run_server, daemon=True)
    thread.start()
    
    return thread


if __name__ == "__main__":
    # Test the health server
    logging.basicConfig(level=logging.INFO)
    start_health_server(8000)
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Shutting down health server")
