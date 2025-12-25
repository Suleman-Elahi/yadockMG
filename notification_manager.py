"""
Notification Manager - Apprise-based notification service
Handles notification sending for multiple services (Discord, Telegram, Email, etc.)
"""
import apprise
import logging
from datetime import datetime
from typing import List, Dict, Optional, Any
from dataclasses import dataclass, asdict
from enum import Enum
from sqlalchemy.orm import Session

from database import NotificationConfig, get_db

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class NotificationType(Enum):
    """Notification type enumeration"""
    CONTAINER_STARTED = "container_started"
    CONTAINER_STOPPED = "container_stopped"
    CONTAINER_FAILED = "container_failed"
    CONTAINER_RESTARTED = "container_restarted"
    NEW_CONTAINER = "new_container"
    IMAGE_UPDATE_AVAILABLE = "image_update_available"
    SYSTEM_ALERT = "system_alert"
    HEALTH_CHECK_FAILED = "health_check_failed"


class NotificationPriority(Enum):
    """Notification priority levels"""
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    EMERGENCY = "emergency"


@dataclass
class NotificationMessage:
    """Notification message data class"""
    title: str
    body: str
    notification_type: NotificationType
    priority: NotificationPriority = NotificationPriority.NORMAL
    container_id: Optional[str] = None
    container_name: Optional[str] = None
    image_name: Optional[str] = None
    timestamp: Optional[datetime] = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.utcnow()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['notification_type'] = self.notification_type.value
        data['priority'] = self.priority.value
        data['timestamp'] = self.timestamp.isoformat() if self.timestamp else None
        return data


class NotificationManagerError(Exception):
    """Custom exception for notification manager errors"""
    pass


class NotificationManager:
    """
    Notification Manager class for sending notifications via Apprise
    
    Supports multiple notification services:
    - Discord webhooks
    - Telegram bots
    - Email (SMTP)
    - Slack webhooks
    - Microsoft Teams
    - And 80+ other services via Apprise
    """
    
    def __init__(self):
        """Initialize notification manager"""
        self.apprise = apprise.Apprise()
        self._loaded_configs = set()
        logger.info("Notification manager initialized")
    
    def load_notification_configs(self, db: Session) -> int:
        """
        Load notification configurations from database
        
        Args:
            db: Database session
            
        Returns:
            Number of configurations loaded
        """
        try:
            # Get all active notification configurations
            configs = db.query(NotificationConfig).filter(
                NotificationConfig.is_enabled == True
            ).all()
            
            # Clear existing configurations
            self.apprise.clear()
            self._loaded_configs.clear()
            
            # Load each configuration
            loaded_count = 0
            for config in configs:
                try:
                    # Add the notification URL to Apprise
                    success = self.apprise.add(config.service_url)
                    if success:
                        self._loaded_configs.add(config.id)
                        loaded_count += 1
                        logger.info(f"Loaded notification config: {config.service_name}")
                    else:
                        logger.error(f"Failed to load notification config: {config.service_name}")
                        
                except Exception as e:
                    logger.error(f"Error loading notification config {config.service_name}: {e}")
                    continue
            
            logger.info(f"Loaded {loaded_count} notification configurations")
            return loaded_count
            
        except Exception as e:
            logger.error(f"Failed to load notification configurations: {e}")
            raise NotificationManagerError(f"Failed to load configurations: {e}")
    
    def send_notification(self, message: NotificationMessage, db: Session = None) -> bool:
        """
        Send a notification message
        
        Args:
            message: NotificationMessage to send
            db: Database session (optional, will create if not provided)
            
        Returns:
            True if sent successfully, False otherwise
        """
        try:
            # Load configurations if not already loaded
            if not self._loaded_configs:
                if db is None:
                    db = next(get_db())
                loaded_count = self.load_notification_configs(db)
                if loaded_count == 0:
                    logger.warning("No notification services configured, skipping notification")
                    return False
            
            # Check if we have any notification services configured
            if not self._loaded_configs:
                logger.warning("No active notification services available")
                return False
            
            # Format the notification
            formatted_title = self._format_title(message)
            formatted_body = self._format_body(message)
            
            # Send the notification with retry logic
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    success = self.apprise.notify(
                        title=formatted_title,
                        body=formatted_body,
                        notify_type=self._get_apprise_notify_type(message.priority)
                    )
                    
                    if success:
                        logger.info(f"Notification sent successfully: {message.notification_type.value}")
                        return True
                    else:
                        logger.warning(f"Notification send failed (attempt {attempt + 1}/{max_retries}): {message.notification_type.value}")
                        if attempt < max_retries - 1:
                            import time
                            time.sleep(2 ** attempt)  # Exponential backoff
                        
                except Exception as e:
                    logger.error(f"Error sending notification (attempt {attempt + 1}/{max_retries}): {e}")
                    if attempt < max_retries - 1:
                        import time
                        time.sleep(2 ** attempt)  # Exponential backoff
                    else:
                        raise NotificationManagerError(f"Failed to send notification after {max_retries} attempts: {e}")
            
            logger.error(f"Failed to send notification after {max_retries} attempts: {message.notification_type.value}")
            return False
                
        except NotificationManagerError:
            raise
        except Exception as e:
            logger.error(f"Unexpected error sending notification: {e}")
            raise NotificationManagerError(f"Notification system error: {e}")
    
    def send_container_event(
        self, 
        event_type: NotificationType, 
        container_name: str, 
        container_id: str = None,
        image_name: str = None,
        additional_info: str = None,
        priority: NotificationPriority = NotificationPriority.NORMAL,
        db: Session = None
    ) -> bool:
        """
        Send a container-related notification
        
        Args:
            event_type: Type of container event
            container_name: Name of the container
            container_id: ID of the container (optional)
            image_name: Image name (optional)
            additional_info: Additional information (optional)
            priority: Notification priority
            db: Database session (optional)
            
        Returns:
            True if sent successfully, False otherwise
        """
        # Generate appropriate title and body based on event type
        title_map = {
            NotificationType.CONTAINER_STARTED: f"Container Started: {container_name}",
            NotificationType.CONTAINER_STOPPED: f"Container Stopped: {container_name}",
            NotificationType.CONTAINER_FAILED: f"Container Failed: {container_name}",
            NotificationType.CONTAINER_RESTARTED: f"Container Restarted: {container_name}",
            NotificationType.NEW_CONTAINER: f"New Container Deployed: {container_name}",
        }
        
        body_map = {
            NotificationType.CONTAINER_STARTED: f"Container '{container_name}' has been started successfully.",
            NotificationType.CONTAINER_STOPPED: f"Container '{container_name}' has been stopped.",
            NotificationType.CONTAINER_FAILED: f"Container '{container_name}' has failed and exited unexpectedly.",
            NotificationType.CONTAINER_RESTARTED: f"Container '{container_name}' has been restarted.",
            NotificationType.NEW_CONTAINER: f"A new container '{container_name}' has been deployed.",
        }
        
        title = title_map.get(event_type, f"Container Event: {container_name}")
        body = body_map.get(event_type, f"Container '{container_name}' event: {event_type.value}")
        
        # Add additional information
        if image_name:
            body += f"\nImage: {image_name}"
        if container_id:
            body += f"\nContainer ID: {container_id[:12]}"
        if additional_info:
            body += f"\n{additional_info}"
        
        # Add timestamp
        body += f"\nTime: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}"
        
        message = NotificationMessage(
            title=title,
            body=body,
            notification_type=event_type,
            priority=priority,
            container_id=container_id,
            container_name=container_name,
            image_name=image_name
        )
        
        return self.send_notification(message, db)
    
    def send_system_alert(
        self, 
        title: str, 
        message: str, 
        priority: NotificationPriority = NotificationPriority.HIGH,
        db: Session = None
    ) -> bool:
        """
        Send a system alert notification
        
        Args:
            title: Alert title
            message: Alert message
            priority: Notification priority
            db: Database session (optional)
            
        Returns:
            True if sent successfully, False otherwise
        """
        notification = NotificationMessage(
            title=f"System Alert: {title}",
            body=f"{message}\n\nTime: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}",
            notification_type=NotificationType.SYSTEM_ALERT,
            priority=priority
        )
        
        return self.send_notification(notification, db)
    
    def test_notification_config(self, notification_url: str) -> bool:
        """
        Test a notification configuration
        
        Args:
            notification_url: Apprise notification URL to test
            
        Returns:
            True if test successful, False otherwise
        """
        try:
            # Validate URL format first
            if not notification_url or not notification_url.strip():
                logger.error("Empty notification URL provided")
                return False
            
            notification_url = notification_url.strip()
            
            # Basic URL validation
            if not any(notification_url.startswith(prefix) for prefix in [
                'discord://', 'tgram://', 'mailto://', 'slack://', 'msteams://',
                'pover://', 'gotify://', 'ntfy://', 'webhook://', 'json://'
            ]):
                logger.error(f"Unsupported notification URL format: {notification_url[:20]}...")
                return False
            
            # Create a temporary Apprise instance for testing
            test_apprise = apprise.Apprise()
            
            # Try to add the URL
            if not test_apprise.add(notification_url):
                logger.error("Invalid notification URL format or unsupported service")
                return False
            
            # Send a test notification with timeout
            import threading
            import time
            
            result = {'success': False, 'error': None}
            
            def send_test():
                try:
                    result['success'] = test_apprise.notify(
                        title="Docker Manager - Test Notification",
                        body="This is a test notification from Docker Management UI. If you receive this, your notification configuration is working correctly!",
                        notify_type=apprise.NotifyType.INFO
                    )
                except Exception as e:
                    result['error'] = str(e)
            
            # Run test with timeout
            test_thread = threading.Thread(target=send_test)
            test_thread.daemon = True
            test_thread.start()
            test_thread.join(timeout=30)  # 30 second timeout
            
            if test_thread.is_alive():
                logger.error("Test notification timed out after 30 seconds")
                return False
            
            if result['error']:
                logger.error(f"Test notification failed: {result['error']}")
                return False
            
            if result['success']:
                logger.info("Test notification sent successfully")
                return True
            else:
                logger.error("Test notification failed without specific error")
                return False
                
        except Exception as e:
            logger.error(f"Error testing notification config: {e}")
            return False
    
    def get_supported_services(self) -> List[Dict[str, str]]:
        """
        Get list of supported notification services
        
        Returns:
            List of supported services with their information
        """
        # Common notification services supported by Apprise
        services = [
            {
                "name": "Discord",
                "service_type": "discord",
                "url_format": "discord://webhook_id/webhook_token",
                "description": "Discord webhook notifications"
            },
            {
                "name": "Telegram",
                "service_type": "telegram",
                "url_format": "tgram://bot_token/chat_id",
                "description": "Telegram bot notifications"
            },
            {
                "name": "Email (SMTP)",
                "service_type": "email",
                "url_format": "mailto://user:password@smtp.server.com:port/to_email",
                "description": "Email notifications via SMTP"
            },
            {
                "name": "Slack",
                "service_type": "slack",
                "url_format": "slack://token_a/token_b/token_c/channel",
                "description": "Slack webhook notifications"
            },
            {
                "name": "Microsoft Teams",
                "service_type": "msteams",
                "url_format": "msteams://webhook_url",
                "description": "Microsoft Teams webhook notifications"
            },
            {
                "name": "Pushover",
                "service_type": "pushover",
                "url_format": "pover://user@token",
                "description": "Pushover push notifications"
            },
            {
                "name": "Gotify",
                "service_type": "gotify",
                "url_format": "gotify://hostname/token",
                "description": "Gotify self-hosted notifications"
            },
            {
                "name": "Ntfy",
                "service_type": "ntfy",
                "url_format": "ntfy://topic",
                "description": "Ntfy simple notifications"
            }
        ]
        
        return services
    
    def _format_title(self, message: NotificationMessage) -> str:
        """Format notification title"""
        return f"🐳 {message.title}"
    
    def _format_body(self, message: NotificationMessage) -> str:
        """Format notification body"""
        body = message.body
        
        # Add priority indicator for high/emergency notifications
        if message.priority == NotificationPriority.HIGH:
            body = f"⚠️ HIGH PRIORITY\n\n{body}"
        elif message.priority == NotificationPriority.EMERGENCY:
            body = f"🚨 EMERGENCY\n\n{body}"
        
        return body
    
    def _get_apprise_notify_type(self, priority: NotificationPriority) -> apprise.NotifyType:
        """Convert priority to Apprise notify type"""
        priority_map = {
            NotificationPriority.LOW: apprise.NotifyType.INFO,
            NotificationPriority.NORMAL: apprise.NotifyType.INFO,
            NotificationPriority.HIGH: apprise.NotifyType.WARNING,
            NotificationPriority.EMERGENCY: apprise.NotifyType.FAILURE
        }
        
        return priority_map.get(priority, apprise.NotifyType.INFO)


# Global notification manager instance
notification_manager = None

def get_notification_manager() -> NotificationManager:
    """Get global notification manager instance"""
    global notification_manager
    if notification_manager is None:
        notification_manager = NotificationManager()
    return notification_manager


# Convenience functions for common notifications
def notify_container_started(container_name: str, container_id: str = None, image_name: str = None, db: Session = None) -> bool:
    """Send container started notification"""
    return get_notification_manager().send_container_event(
        NotificationType.CONTAINER_STARTED, container_name, container_id, image_name, db=db
    )


def notify_container_stopped(container_name: str, container_id: str = None, image_name: str = None, db: Session = None) -> bool:
    """Send container stopped notification"""
    return get_notification_manager().send_container_event(
        NotificationType.CONTAINER_STOPPED, container_name, container_id, image_name, db=db
    )


def notify_container_failed(container_name: str, container_id: str = None, image_name: str = None, exit_code: str = None, db: Session = None) -> bool:
    """Send container failed notification"""
    additional_info = f"Exit code: {exit_code}" if exit_code else None
    return get_notification_manager().send_container_event(
        NotificationType.CONTAINER_FAILED, container_name, container_id, image_name, 
        additional_info=additional_info, priority=NotificationPriority.HIGH, db=db
    )


def notify_container_restarted(container_name: str, container_id: str = None, image_name: str = None, db: Session = None) -> bool:
    """Send container restarted notification"""
    return get_notification_manager().send_container_event(
        NotificationType.CONTAINER_RESTARTED, container_name, container_id, image_name, db=db
    )


def notify_new_container(container_name: str, container_id: str = None, image_name: str = None, db: Session = None) -> bool:
    """Send new container notification"""
    return get_notification_manager().send_container_event(
        NotificationType.NEW_CONTAINER, container_name, container_id, image_name, db=db
    )


def notify_system_alert(title: str, message: str, priority: NotificationPriority = NotificationPriority.HIGH, db: Session = None) -> bool:
    """Send system alert notification"""
    return get_notification_manager().send_system_alert(title, message, priority, db)