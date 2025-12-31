"""
Docker Event Monitor - Background task for monitoring Docker events
Handles real-time Docker event stream monitoring and notification triggering
"""
import asyncio
import docker
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Set, Callable
from dataclasses import dataclass
from enum import Enum
import json
import threading
from contextlib import asynccontextmanager

from database import get_db, ContainerState
from notification_manager import (
    get_notification_manager, NotificationType, NotificationPriority,
    notify_container_started, notify_container_stopped, notify_container_failed,
    notify_container_restarted, notify_new_container, notify_system_alert
)
from docker_manager import get_docker_manager, DockerManagerError

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EventType(Enum):
    """Docker event types we monitor"""
    CONTAINER_CREATE = "create"
    CONTAINER_START = "start"
    CONTAINER_STOP = "stop"
    CONTAINER_DIE = "die"
    CONTAINER_RESTART = "restart"
    CONTAINER_PAUSE = "pause"
    CONTAINER_UNPAUSE = "unpause"
    CONTAINER_DESTROY = "destroy"
    CONTAINER_KILL = "kill"
    CONTAINER_OOM = "oom"
    IMAGE_PULL = "pull"
    IMAGE_DELETE = "delete"
    NETWORK_CREATE = "create"
    NETWORK_DESTROY = "destroy"
    VOLUME_CREATE = "create"
    VOLUME_DESTROY = "destroy"


@dataclass
class DockerEvent:
    """Docker event data structure"""
    event_type: str
    action: str
    actor_id: str
    actor_name: str
    actor_attributes: Dict[str, Any]
    timestamp: datetime
    scope: str  # container, image, network, volume, etc.
    
    @classmethod
    def from_docker_event(cls, event: Dict[str, Any]) -> 'DockerEvent':
        """Create DockerEvent from Docker API event"""
        actor = event.get('Actor', {})
        attributes = actor.get('Attributes', {})
        
        return cls(
            event_type=event.get('Type', 'unknown'),
            action=event.get('Action', 'unknown'),
            actor_id=actor.get('ID', ''),
            actor_name=attributes.get('name', ''),
            actor_attributes=attributes,
            timestamp=datetime.fromtimestamp(event.get('time', 0)),
            scope=event.get('scope', 'local')
        )
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for logging/storage"""
        return {
            'event_type': self.event_type,
            'action': self.action,
            'actor_id': self.actor_id,
            'actor_name': self.actor_name,
            'actor_attributes': self.actor_attributes,
            'timestamp': self.timestamp.isoformat(),
            'scope': self.scope
        }


class EventMonitorError(Exception):
    """Custom exception for event monitor errors"""
    pass


class DockerEventMonitor:
    """
    Docker Event Monitor for real-time event processing
    
    Monitors Docker daemon events and triggers appropriate notifications
    and state tracking updates.
    """
    
    def __init__(self):
        """Initialize the event monitor"""
        self.docker_manager = None
        self.notification_manager = None
        self.is_running = False
        self.monitor_thread = None
        self.known_containers: Set[str] = set()
        self.event_handlers: Dict[str, Callable] = {}
        self.mock_mode = False
        
        # Initialize components
        try:
            self.docker_manager = get_docker_manager()
            self.notification_manager = get_notification_manager()
            
            # Check if we're in mock mode
            self.mock_mode = getattr(self.docker_manager, 'mock_mode', False)
            
            logger.info(f"Event monitor initialized (mock_mode: {self.mock_mode})")
        except Exception as e:
            logger.error(f"Failed to initialize event monitor: {e}")
            raise EventMonitorError(f"Initialization failed: {e}")
        
        # Register default event handlers
        self._register_default_handlers()
    
    def _register_default_handlers(self):
        """Register default event handlers"""
        self.event_handlers = {
            'container.create': self._handle_container_create,
            'container.start': self._handle_container_start,
            'container.stop': self._handle_container_stop,
            'container.die': self._handle_container_die,
            'container.restart': self._handle_container_restart,
            'container.destroy': self._handle_container_destroy,
            'container.kill': self._handle_container_kill,
            'container.oom': self._handle_container_oom,
            'image.pull': self._handle_image_pull,
            'image.delete': self._handle_image_delete,
        }
    
    def start_monitoring(self) -> bool:
        """
        Start the Docker event monitoring in a background thread
        
        Returns:
            True if monitoring started successfully, False otherwise
        """
        if self.is_running:
            logger.warning("Event monitoring is already running")
            return True
        
        try:
            if self.mock_mode:
                logger.info("Starting event monitor in mock mode")
                self.is_running = True
                # In mock mode, we don't actually monitor events
                return True
            
            # Check Docker availability
            if not self.docker_manager.is_docker_available():
                logger.error("Docker daemon is not available for event monitoring")
                return False
            
            logger.info("Docker daemon is available, starting event monitoring...")
            
            # Load initial container state
            try:
                self._load_initial_container_state()
            except Exception as e:
                logger.warning(f"Failed to load initial container state: {e}")
                # Continue anyway, we'll track containers as events come in
            
            # Start monitoring thread
            self.monitor_thread = threading.Thread(
                target=self._monitor_events,
                daemon=True,
                name="DockerEventMonitor"
            )
            
            # Set running flag before starting thread
            self.is_running = True
            self.monitor_thread.start()
            
            # Give thread a moment to start
            time.sleep(0.1)
            
            if self.monitor_thread.is_alive():
                logger.info("Docker event monitoring thread started successfully")
                return True
            else:
                logger.error("Docker event monitoring thread failed to start")
                self.is_running = False
                return False
            
        except Exception as e:
            logger.error(f"Failed to start event monitoring: {e}")
            self.is_running = False
            return False
    
    def stop_monitoring(self):
        """Stop the Docker event monitoring"""
        if not self.is_running:
            return
        
        self.is_running = False
        
        if self.monitor_thread and self.monitor_thread.is_alive():
            logger.info("Stopping Docker event monitoring...")
            # The thread will stop when is_running becomes False
            self.monitor_thread.join(timeout=5)
        
        logger.info("Docker event monitoring stopped")
    
    def _load_initial_container_state(self):
        """Load initial container state to detect new containers"""
        try:
            containers = self.docker_manager.list_containers(all_containers=True)
            self.known_containers = {container.id for container in containers}
            logger.info(f"Loaded {len(self.known_containers)} known containers")
            
            # Update database state
            self._update_container_states(containers)
            
        except Exception as e:
            logger.error(f"Failed to load initial container state: {e}")
    
    def _monitor_events(self):
        """Main event monitoring loop (runs in background thread)"""
        retry_count = 0
        max_retries = 5
        
        while self.is_running and retry_count < max_retries:
            try:
                if not hasattr(self.docker_manager, 'client') or self.docker_manager.client is None:
                    logger.error("Docker client not available for event monitoring")
                    break
                
                logger.info("Starting Docker event stream monitoring...")
                retry_count = 0  # Reset retry count on successful connection
                
                # Monitor Docker events
                for event in self.docker_manager.client.events(decode=True):
                    if not self.is_running:
                        break
                    
                    try:
                        # Parse the event
                        docker_event = DockerEvent.from_docker_event(event)
                        
                        # Log the event
                        logger.debug(f"Docker event: {docker_event.event_type}.{docker_event.action} - {docker_event.actor_name}")
                        
                        # Handle the event
                        self._handle_event(docker_event)
                        
                    except Exception as e:
                        logger.error(f"Error processing Docker event: {e}")
                        continue
                        
            except docker.errors.APIError as e:
                retry_count += 1
                logger.error(f"Docker API error in event monitoring (attempt {retry_count}/{max_retries}): {e}")
                if retry_count < max_retries and self.is_running:
                    import time
                    time.sleep(min(2 ** retry_count, 30))  # Exponential backoff, max 30s
                    logger.info("Attempting to reconnect to Docker event stream...")
                    
            except docker.errors.DockerException as e:
                retry_count += 1
                logger.error(f"Docker connection error in event monitoring (attempt {retry_count}/{max_retries}): {e}")
                if retry_count < max_retries and self.is_running:
                    import time
                    time.sleep(min(2 ** retry_count, 30))  # Exponential backoff, max 30s
                    logger.info("Attempting to reconnect to Docker event stream...")
                    
            except Exception as e:
                retry_count += 1
                logger.error(f"Unexpected error in event monitoring (attempt {retry_count}/{max_retries}): {e}")
                if retry_count < max_retries and self.is_running:
                    import time
                    time.sleep(min(2 ** retry_count, 30))  # Exponential backoff, max 30s
                    
        if retry_count >= max_retries:
            logger.error(f"Event monitoring failed after {max_retries} attempts, stopping")
            
        self.is_running = False
        logger.info("Docker event monitoring stopped")
    
    def _handle_event(self, event: DockerEvent):
        """Handle a Docker event"""
        try:
            # Create handler key
            handler_key = f"{event.event_type}.{event.action}"
            
            # Find and execute handler
            handler = self.event_handlers.get(handler_key)
            if handler:
                handler(event)
            else:
                logger.debug(f"No handler for event: {handler_key}")
                
        except Exception as e:
            logger.error(f"Error handling event {event.event_type}.{event.action}: {e}")
    
    def _handle_container_create(self, event: DockerEvent):
        """Handle container create event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        image_name = event.actor_attributes.get('image', 'unknown')
        
        logger.info(f"Container created: {container_name} ({image_name})")
        
        # Check if this is a new container
        if container_id not in self.known_containers:
            self.known_containers.add(container_id)
            
            # Send new container notification
            try:
                notify_new_container(
                    container_name=container_name,
                    container_id=container_id,
                    image_name=image_name
                )
            except Exception as e:
                logger.error(f"Failed to send new container notification: {e}")
        
        # Update container state in database
        self._update_container_state(container_id, 'created')
    
    def _handle_container_start(self, event: DockerEvent):
        """Handle container start event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        image_name = event.actor_attributes.get('image', 'unknown')
        
        logger.info(f"Container started: {container_name}")
        
        # Send start notification
        try:
            notify_container_started(
                container_name=container_name,
                container_id=container_id,
                image_name=image_name
            )
        except Exception as e:
            logger.error(f"Failed to send container start notification: {e}")
        
        # Update container state
        self._update_container_state(container_id, 'running')
    
    def _handle_container_stop(self, event: DockerEvent):
        """Handle container stop event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        image_name = event.actor_attributes.get('image', 'unknown')
        
        logger.info(f"Container stopped: {container_name}")
        
        # Send stop notification
        try:
            notify_container_stopped(
                container_name=container_name,
                container_id=container_id,
                image_name=image_name
            )
        except Exception as e:
            logger.error(f"Failed to send container stop notification: {e}")
        
        # Update container state
        self._update_container_state(container_id, 'stopped')
    
    def _handle_container_die(self, event: DockerEvent):
        """Handle container die event (usually indicates failure)"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        image_name = event.actor_attributes.get('image', 'unknown')
        exit_code = event.actor_attributes.get('exitCode', 'unknown')
        
        logger.warning(f"Container died: {container_name} (exit code: {exit_code})")
        
        # Send failure notification if exit code is not 0
        if exit_code != '0':
            try:
                notify_container_failed(
                    container_name=container_name,
                    container_id=container_id,
                    image_name=image_name,
                    exit_code=exit_code
                )
            except Exception as e:
                logger.error(f"Failed to send container failure notification: {e}")
        
        # Update container state
        self._update_container_state(container_id, 'exited')
    
    def _handle_container_restart(self, event: DockerEvent):
        """Handle container restart event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        image_name = event.actor_attributes.get('image', 'unknown')
        
        logger.info(f"Container restarted: {container_name}")
        
        # Send restart notification
        try:
            notify_container_restarted(
                container_name=container_name,
                container_id=container_id,
                image_name=image_name
            )
        except Exception as e:
            logger.error(f"Failed to send container restart notification: {e}")
        
        # Update container state
        self._update_container_state(container_id, 'running')
    
    def _handle_container_destroy(self, event: DockerEvent):
        """Handle container destroy event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        
        logger.info(f"Container destroyed: {container_name}")
        
        # Remove from known containers
        self.known_containers.discard(container_id)
        
        # Remove from database tracking
        self._remove_container_state(container_id)
    
    def _handle_container_kill(self, event: DockerEvent):
        """Handle container kill event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        signal = event.actor_attributes.get('signal', 'SIGTERM')
        
        logger.warning(f"Container killed: {container_name} (signal: {signal})")
        
        # Update container state
        self._update_container_state(container_id, 'killed')
    
    def _handle_container_oom(self, event: DockerEvent):
        """Handle container out-of-memory event"""
        container_id = event.actor_id
        container_name = event.actor_name or container_id[:12]
        
        logger.error(f"Container OOM: {container_name}")
        
        # Send high-priority system alert
        try:
            notify_system_alert(
                title="Container Out of Memory",
                message=f"Container '{container_name}' ({container_id[:12]}) ran out of memory and was killed.",
                priority=NotificationPriority.HIGH
            )
        except Exception as e:
            logger.error(f"Failed to send OOM notification: {e}")
    
    def _handle_image_pull(self, event: DockerEvent):
        """Handle image pull event"""
        image_name = event.actor_attributes.get('name', event.actor_id)
        logger.info(f"Image pulled: {image_name}")
    
    def _handle_image_delete(self, event: DockerEvent):
        """Handle image delete event"""
        image_name = event.actor_attributes.get('name', event.actor_id)
        logger.info(f"Image deleted: {image_name}")
    
    def _update_container_state(self, container_id: str, status: str):
        """Update container state in database"""
        try:
            db = next(get_db())
            try:
                # Find existing state record
                state = db.query(ContainerState).filter(
                    ContainerState.container_id == container_id
                ).first()
                
                if state:
                    # Update existing record
                    state.status = status
                    state.last_seen = datetime.utcnow()
                    if state.status != status:
                        state.last_status_change = datetime.utcnow()
                else:
                    # Get container info from Docker
                    try:
                        container_info = self.docker_manager.get_container(container_id)
                        if container_info:
                            # Create new state record
                            state = ContainerState(
                                container_id=container_id,
                                name=container_info.name,
                                image=container_info.image,
                                status=status,
                                created_at=container_info.created or datetime.utcnow(),
                                last_seen=datetime.utcnow(),
                                last_status_change=datetime.utcnow(),
                                is_tracked=True,
                                labels=json.dumps(container_info.labels)
                            )
                            db.add(state)
                    except Exception as e:
                        logger.error(f"Failed to get container info for {container_id}: {e}")
                
                db.commit()
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Failed to update container state for {container_id}: {e}")
    
    def _update_container_states(self, containers):
        """Update multiple container states in database"""
        try:
            db = next(get_db())
            try:
                for container in containers:
                    # Find existing state record
                    state = db.query(ContainerState).filter(
                        ContainerState.container_id == container.id
                    ).first()
                    
                    if state:
                        # Update existing record
                        state.status = container.status.value
                        state.last_seen = datetime.utcnow()
                        state.name = container.name
                        state.image = container.image
                        state.labels = json.dumps(container.labels)
                    else:
                        # Create new state record
                        state = ContainerState(
                            container_id=container.id,
                            name=container.name,
                            image=container.image,
                            status=container.status.value,
                            created_at=container.created or datetime.utcnow(),
                            last_seen=datetime.utcnow(),
                            last_status_change=datetime.utcnow(),
                            is_tracked=True,
                            labels=json.dumps(container.labels)
                        )
                        db.add(state)
                
                db.commit()
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Failed to update container states: {e}")
    
    def _remove_container_state(self, container_id: str):
        """Remove container state from database"""
        try:
            db = next(get_db())
            try:
                state = db.query(ContainerState).filter(
                    ContainerState.container_id == container_id
                ).first()
                
                if state:
                    # Mark as not tracked instead of deleting for history
                    state.is_tracked = False
                    state.last_seen = datetime.utcnow()
                    db.commit()
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Failed to remove container state for {container_id}: {e}")
    
    def get_status(self) -> Dict[str, Any]:
        """Get event monitor status"""
        return {
            'is_running': self.is_running,
            'mock_mode': self.mock_mode,
            'known_containers': len(self.known_containers),
            'registered_handlers': len(self.event_handlers),
            'thread_alive': self.monitor_thread.is_alive() if self.monitor_thread else False
        }


# Global event monitor instance
event_monitor = None

def get_event_monitor() -> DockerEventMonitor:
    """Get global event monitor instance"""
    global event_monitor
    if event_monitor is None:
        event_monitor = DockerEventMonitor()
    return event_monitor


def start_event_monitoring() -> bool:
    """Start Docker event monitoring"""
    monitor = get_event_monitor()
    return monitor.start_monitoring()


def stop_event_monitoring():
    """Stop Docker event monitoring"""
    monitor = get_event_monitor()
    monitor.stop_monitoring()


def get_monitoring_status() -> Dict[str, Any]:
    """Get event monitoring status"""
    monitor = get_event_monitor()
    return monitor.get_status()