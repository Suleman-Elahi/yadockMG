"""
Image Update Checker - Docker Hub API integration for image update detection
Handles periodic checking for newer container images and notification triggering
"""
import asyncio
import aiohttp
import logging
import json
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any, Tuple, Set
from dataclasses import dataclass, asdict
from enum import Enum
import re
from urllib.parse import urlparse

from database import get_db, ContainerState
from notification_manager import (
    get_notification_manager, NotificationType, NotificationPriority,
    notify_system_alert
)
from docker_manager import get_docker_manager, DockerManagerError

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class ImageInfo:
    """Image information data class"""
    name: str
    tag: str
    registry: str
    digest: str
    last_updated: datetime
    size: int
    architecture: str
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['last_updated'] = self.last_updated.isoformat() if self.last_updated else None
        return data


@dataclass
class ImageUpdateInfo:
    """Image update information"""
    container_name: str
    container_id: str
    current_image: str
    current_digest: str
    latest_digest: str
    update_available: bool
    last_checked: datetime
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['last_checked'] = self.last_checked.isoformat()
        return data


class RegistryType(Enum):
    """Supported registry types"""
    DOCKER_HUB = "docker_hub"
    GHCR = "ghcr"
    QUAY = "quay"
    PRIVATE = "private"


class ImageUpdateCheckerError(Exception):
    """Custom exception for image update checker errors"""
    pass


class ImageUpdateChecker:
    """
    Image Update Checker for monitoring container image updates
    
    Periodically checks Docker Hub and other registries for newer image versions
    and triggers notifications when updates are available.
    """
    
    def __init__(self, check_interval_minutes: int = 60):
        """Initialize the image update checker"""
        self.docker_manager = None
        self.notification_manager = None
        self.check_interval = check_interval_minutes * 60  # Convert to seconds
        self.is_running = False
        self.checker_thread = None
        self.known_images: Dict[str, ImageInfo] = {}
        self.last_check_time = None
        self.session = None
        self.mock_mode = False
        
        # Initialize components
        try:
            self.docker_manager = get_docker_manager()
            self.notification_manager = get_notification_manager()
            
            # Check if we're in mock mode
            self.mock_mode = getattr(self.docker_manager, 'mock_mode', False)
            
            logger.info(f"Image update checker initialized (mock_mode: {self.mock_mode}, interval: {check_interval_minutes}m)")
        except Exception as e:
            logger.error(f"Failed to initialize image update checker: {e}")
            raise ImageUpdateCheckerError(f"Initialization failed: {e}")
    
    async def start_checking(self) -> bool:
        """
        Start the image update checking in a background thread
        
        Returns:
            True if checking started successfully, False otherwise
        """
        if self.is_running:
            logger.warning("Image update checking is already running")
            return True
        
        try:
            if self.mock_mode:
                logger.info("Starting image update checker in mock mode")
                self.is_running = True
                return True
            
            # Create HTTP session
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=30),
                headers={'User-Agent': 'Docker-Management-UI/1.0'}
            )
            
            # Load initial image state
            await self._load_initial_image_state()
            
            # Start checking thread
            self.checker_thread = threading.Thread(
                target=self._run_checker_loop,
                daemon=True,
                name="ImageUpdateChecker"
            )
            self.checker_thread.start()
            self.is_running = True
            
            logger.info("Image update checking started")
            return True
            
        except Exception as e:
            logger.error(f"Failed to start image update checking: {e}")
            return False
    
    async def stop_checking(self):
        """Stop the image update checking"""
        if not self.is_running:
            return
        
        self.is_running = False
        
        if self.checker_thread and self.checker_thread.is_alive():
            logger.info("Stopping image update checking...")
            # The thread will stop when is_running becomes False
            self.checker_thread.join(timeout=10)
        
        # Close HTTP session
        if self.session:
            await self.session.close()
            self.session = None
        
        logger.info("Image update checking stopped")
    
    def _run_checker_loop(self):
        """Main checking loop (runs in background thread)"""
        try:
            # Create new event loop for this thread
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            
            logger.info("Starting image update checking loop...")
            
            while self.is_running:
                try:
                    # Run the async check
                    loop.run_until_complete(self._check_for_updates())
                    
                    # Wait for next check interval
                    for _ in range(self.check_interval):
                        if not self.is_running:
                            break
                        time.sleep(1)
                        
                except Exception as e:
                    logger.error(f"Error in image update checking loop: {e}")
                    # Wait a bit before retrying
                    time.sleep(60)
                    continue
                    
        except Exception as e:
            logger.error(f"Image update checking loop error: {e}")
        finally:
            self.is_running = False
            logger.info("Image update checking loop stopped")
    
    async def _load_initial_image_state(self):
        """Load initial image state from containers"""
        try:
            containers = self.docker_manager.list_containers(all_containers=True)
            
            for container in containers:
                try:
                    # Parse image name and get digest
                    image_info = await self._get_local_image_info(container.image)
                    if image_info:
                        self.known_images[container.image] = image_info
                        logger.debug(f"Loaded image info for {container.image}")
                        
                except Exception as e:
                    logger.warning(f"Failed to load image info for {container.image}: {e}")
                    continue
            
            logger.info(f"Loaded {len(self.known_images)} known images")
            
        except Exception as e:
            logger.error(f"Failed to load initial image state: {e}")
    
    async def _check_for_updates(self):
        """Check for image updates for all tracked containers"""
        try:
            self.last_check_time = datetime.utcnow()
            logger.info("Checking for image updates...")
            
            # Get current containers
            containers = self.docker_manager.list_containers(all_containers=True)
            updates_found = 0
            
            for container in containers:
                try:
                    # Check if this image has updates
                    update_info = await self._check_image_update(container)
                    
                    if update_info and update_info.update_available:
                        updates_found += 1
                        
                        # Send notification
                        await self._notify_image_update(update_info)
                        
                        # Update database state
                        self._update_container_image_state(container.id, update_info)
                        
                        logger.info(f"Update available for {container.name}: {container.image}")
                    
                except Exception as e:
                    logger.warning(f"Failed to check updates for {container.name}: {e}")
                    continue
            
            logger.info(f"Image update check completed. Found {updates_found} updates.")
            
        except Exception as e:
            logger.error(f"Failed to check for image updates: {e}")
    
    async def _check_image_update(self, container) -> Optional[ImageUpdateInfo]:
        """Check if a specific container image has updates"""
        try:
            # Get local image info
            local_image_info = await self._get_local_image_info(container.image)
            if not local_image_info:
                logger.warning(f"Could not get local image info for {container.image}")
                return None
            
            # Get registry image info
            registry_image_info = await self._get_registry_image_info(container.image)
            if not registry_image_info:
                logger.warning(f"Could not get registry image info for {container.image}")
                return None
            
            # Compare digests
            update_available = local_image_info.digest != registry_image_info.digest
            
            return ImageUpdateInfo(
                container_name=container.name,
                container_id=container.id,
                current_image=container.image,
                current_digest=local_image_info.digest,
                latest_digest=registry_image_info.digest,
                update_available=update_available,
                last_checked=datetime.utcnow()
            )
            
        except Exception as e:
            logger.error(f"Failed to check image update for {container.name}: {e}")
            return None
    
    async def _get_local_image_info(self, image_name: str) -> Optional[ImageInfo]:
        """Get local image information from Docker"""
        try:
            if self.mock_mode:
                return self._get_mock_image_info(image_name, is_local=True)
            
            # Use Docker client to inspect image
            if not hasattr(self.docker_manager, 'client') or self.docker_manager.client is None:
                return None
            
            try:
                image = self.docker_manager.client.images.get(image_name)
                
                # Extract image information
                image_data = image.attrs
                
                # Parse image name and tag
                name, tag = self._parse_image_name(image_name)
                
                # Get digest from RepoDigests
                digest = ""
                if 'RepoDigests' in image_data and image_data['RepoDigests']:
                    # Extract digest from first repo digest
                    repo_digest = image_data['RepoDigests'][0]
                    if '@sha256:' in repo_digest:
                        digest = repo_digest.split('@')[1]
                
                # Get creation date
                created_str = image_data.get('Created', '')
                created = datetime.fromisoformat(created_str.replace('Z', '+00:00')) if created_str else datetime.utcnow()
                
                return ImageInfo(
                    name=name,
                    tag=tag,
                    registry="docker.io",  # Default to Docker Hub
                    digest=digest,
                    last_updated=created,
                    size=image_data.get('Size', 0),
                    architecture=image_data.get('Architecture', 'amd64')
                )
                
            except Exception as e:
                logger.error(f"Failed to inspect local image {image_name}: {e}")
                return None
                
        except Exception as e:
            logger.error(f"Failed to get local image info for {image_name}: {e}")
            return None
    
    async def _get_registry_image_info(self, image_name: str) -> Optional[ImageInfo]:
        """Get image information from registry (Docker Hub)"""
        try:
            if self.mock_mode:
                return self._get_mock_image_info(image_name, is_local=False)
            
            # Parse image name and tag
            name, tag = self._parse_image_name(image_name)
            
            # Determine registry type
            registry_type = self._get_registry_type(name)
            
            if registry_type == RegistryType.DOCKER_HUB:
                return await self._get_dockerhub_image_info(name, tag)
            else:
                logger.warning(f"Registry type {registry_type} not supported yet for {name}")
                return None
                
        except Exception as e:
            logger.error(f"Failed to get registry image info for {image_name}: {e}")
            return None
    
    async def _get_dockerhub_image_info(self, image_name: str, tag: str) -> Optional[ImageInfo]:
        """Get image information from Docker Hub API"""
        try:
            # Handle official images (no namespace)
            if '/' not in image_name:
                namespace = 'library'
                repo = image_name
            else:
                namespace, repo = image_name.split('/', 1)
            
            # Docker Hub API v2 endpoints
            manifest_url = f"https://registry-1.docker.io/v2/{namespace}/{repo}/manifests/{tag}"
            
            # Get authentication token first
            auth_url = f"https://auth.docker.io/token?service=registry.docker.io&scope=repository:{namespace}/{repo}:pull"
            
            async with self.session.get(auth_url) as auth_response:
                if auth_response.status != 200:
                    logger.error(f"Failed to get Docker Hub auth token: {auth_response.status}")
                    return None
                
                auth_data = await auth_response.json()
                token = auth_data.get('token')
                
                if not token:
                    logger.error("No token received from Docker Hub auth")
                    return None
            
            # Get manifest with token
            headers = {
                'Authorization': f'Bearer {token}',
                'Accept': 'application/vnd.docker.distribution.manifest.v2+json'
            }
            
            async with self.session.get(manifest_url, headers=headers) as response:
                if response.status != 200:
                    logger.error(f"Failed to get Docker Hub manifest: {response.status}")
                    return None
                
                manifest_data = await response.json()
                
                # Extract digest from response headers
                digest = response.headers.get('Docker-Content-Digest', '')
                
                # Get config blob for more details
                config_digest = manifest_data.get('config', {}).get('digest', '')
                config_url = f"https://registry-1.docker.io/v2/{namespace}/{repo}/blobs/{config_digest}"
                
                config_data = {}
                if config_digest:
                    try:
                        async with self.session.get(config_url, headers=headers) as config_response:
                            if config_response.status == 200:
                                config_data = await config_response.json()
                    except Exception as e:
                        logger.warning(f"Failed to get config blob: {e}")
                
                # Extract information
                created_str = config_data.get('created', '')
                created = datetime.fromisoformat(created_str.replace('Z', '+00:00')) if created_str else datetime.utcnow()
                
                architecture = config_data.get('architecture', 'amd64')
                size = sum(layer.get('size', 0) for layer in manifest_data.get('layers', []))
                
                return ImageInfo(
                    name=image_name,
                    tag=tag,
                    registry="docker.io",
                    digest=digest,
                    last_updated=created,
                    size=size,
                    architecture=architecture
                )
                
        except Exception as e:
            logger.error(f"Failed to get Docker Hub image info for {image_name}:{tag}: {e}")
            return None
    
    def _parse_image_name(self, image_name: str) -> Tuple[str, str]:
        """Parse image name into name and tag components"""
        if ':' in image_name:
            name, tag = image_name.rsplit(':', 1)
        else:
            name = image_name
            tag = 'latest'
        
        return name, tag
    
    def _get_registry_type(self, image_name: str) -> RegistryType:
        """Determine registry type from image name"""
        if image_name.startswith('ghcr.io/'):
            return RegistryType.GHCR
        elif image_name.startswith('quay.io/'):
            return RegistryType.QUAY
        elif '.' in image_name.split('/')[0]:
            return RegistryType.PRIVATE
        else:
            return RegistryType.DOCKER_HUB
    
    def _get_mock_image_info(self, image_name: str, is_local: bool = True) -> ImageInfo:
        """Generate mock image info for testing"""
        name, tag = self._parse_image_name(image_name)
        
        # Generate different digests for local vs registry to simulate updates
        if is_local:
            digest = f"sha256:{'a' * 64}"
        else:
            digest = f"sha256:{'b' * 64}"  # Different digest = update available
        
        return ImageInfo(
            name=name,
            tag=tag,
            registry="docker.io",
            digest=digest,
            last_updated=datetime.utcnow() - timedelta(days=1 if is_local else 0),
            size=100 * 1024 * 1024,  # 100MB
            architecture="amd64"
        )
    
    async def _notify_image_update(self, update_info: ImageUpdateInfo):
        """Send notification about image update"""
        try:
            title = f"Image Update Available: {update_info.container_name}"
            message = (
                f"A newer version of the image is available for container '{update_info.container_name}'.\n\n"
                f"Image: {update_info.current_image}\n"
                f"Current Digest: {update_info.current_digest[:16]}...\n"
                f"Latest Digest: {update_info.latest_digest[:16]}...\n\n"
                f"Consider updating the container to get the latest features and security fixes."
            )
            
            # Send notification using notification manager
            success = self.notification_manager.send_container_event(
                event_type=NotificationType.IMAGE_UPDATE_AVAILABLE,
                container_name=update_info.container_name,
                container_id=update_info.container_id,
                image_name=update_info.current_image,
                additional_info=f"New digest: {update_info.latest_digest[:16]}...",
                priority=NotificationPriority.NORMAL
            )
            
            if success:
                logger.info(f"Image update notification sent for {update_info.container_name}")
            else:
                logger.warning(f"Failed to send image update notification for {update_info.container_name}")
                
        except Exception as e:
            logger.error(f"Failed to send image update notification: {e}")
    
    def _update_container_image_state(self, container_id: str, update_info: ImageUpdateInfo):
        """Update container image state in database"""
        try:
            db = next(get_db())
            try:
                # Find existing state record
                state = db.query(ContainerState).filter(
                    ContainerState.container_id == container_id
                ).first()
                
                if state:
                    # Update image digest information
                    state.image_digest = update_info.latest_digest
                    state.last_seen = datetime.utcnow()
                    
                    # Store update info in labels as JSON
                    labels = json.loads(state.labels) if state.labels else {}
                    labels['last_update_check'] = update_info.last_checked.isoformat()
                    labels['update_available'] = str(update_info.update_available)
                    labels['latest_digest'] = update_info.latest_digest
                    state.labels = json.dumps(labels)
                    
                    db.commit()
                    logger.debug(f"Updated image state for container {container_id}")
                
            finally:
                db.close()
                
        except Exception as e:
            logger.error(f"Failed to update container image state for {container_id}: {e}")
    
    def get_status(self) -> Dict[str, Any]:
        """Get image update checker status"""
        return {
            'is_running': self.is_running,
            'mock_mode': self.mock_mode,
            'check_interval_minutes': self.check_interval // 60,
            'known_images': len(self.known_images),
            'last_check_time': self.last_check_time.isoformat() if self.last_check_time else None,
            'thread_alive': self.checker_thread.is_alive() if self.checker_thread else False
        }
    
    async def check_image_now(self, image_name: str) -> Optional[ImageUpdateInfo]:
        """Manually check for updates for a specific image"""
        try:
            # Find container with this image
            containers = self.docker_manager.list_containers(all_containers=True)
            
            for container in containers:
                if container.image == image_name:
                    return await self._check_image_update(container)
            
            logger.warning(f"No container found with image {image_name}")
            return None
            
        except Exception as e:
            logger.error(f"Failed to check image {image_name}: {e}")
            return None


# Global image update checker instance
image_update_checker = None

def get_image_update_checker() -> ImageUpdateChecker:
    """Get global image update checker instance"""
    global image_update_checker
    if image_update_checker is None:
        image_update_checker = ImageUpdateChecker()
    return image_update_checker


async def start_image_update_checking() -> bool:
    """Start image update checking"""
    checker = get_image_update_checker()
    return await checker.start_checking()


async def stop_image_update_checking():
    """Stop image update checking"""
    checker = get_image_update_checker()
    await checker.stop_checking()


def get_image_update_status() -> Dict[str, Any]:
    """Get image update checking status"""
    checker = get_image_update_checker()
    return checker.get_status()