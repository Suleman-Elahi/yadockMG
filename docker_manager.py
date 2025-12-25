"""
Docker Manager - Container operations and system metrics
Handles Docker SDK integration for container management and monitoring
"""
import docker
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Any, Tuple
from dataclasses import dataclass, asdict
from enum import Enum
import json
import time

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ContainerStatus(Enum):
    """Container status enumeration"""
    RUNNING = "running"
    STOPPED = "exited"
    PAUSED = "paused"
    RESTARTING = "restarting"
    REMOVING = "removing"
    DEAD = "dead"
    CREATED = "created"
    UNKNOWN = "unknown"


@dataclass
class ContainerInfo:
    """Container information data class"""
    id: str
    name: str
    image: str
    status: ContainerStatus
    state: str
    created: datetime
    started: Optional[datetime]
    ports: Dict[str, Any]
    labels: Dict[str, str]
    command: str
    image_id: str
    network_mode: str
    restart_policy: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['status'] = self.status.value
        data['created'] = self.created.isoformat() if self.created else None
        data['started'] = self.started.isoformat() if self.started else None
        return data


@dataclass
class ContainerStats:
    """Container statistics data class"""
    container_id: str
    container_name: str
    cpu_percent: float
    memory_usage: int
    memory_limit: int
    memory_percent: float
    network_rx: int
    network_tx: int
    block_read: int
    block_write: int
    timestamp: datetime
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['timestamp'] = self.timestamp.isoformat()
        return data


@dataclass
class ImageInfo:
    """Docker image information data class"""
    id: str
    repository: str
    tag: str
    size: int
    created: datetime
    labels: Dict[str, str]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['created'] = self.created.isoformat() if self.created else None
        return data


@dataclass
class VolumeInfo:
    """Docker volume information data class"""
    name: str
    driver: str
    mountpoint: str
    created: datetime
    labels: Dict[str, str]
    size: Optional[int] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['created'] = self.created.isoformat() if self.created else None
        return data


@dataclass
class NetworkInfo:
    """Docker network information data class"""
    id: str
    name: str
    driver: str
    scope: str
    created: datetime
    labels: Dict[str, str]
    containers: List[str]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['created'] = self.created.isoformat() if self.created else None
        return data


@dataclass
class SystemStats:
    """System statistics data class"""
    containers_running: int
    containers_stopped: int
    containers_total: int
    images_total: int
    volumes_total: int
    networks_total: int
    cpu_count: int
    memory_total: int
    memory_used: int
    memory_percent: float
    disk_total: int
    disk_used: int
    disk_percent: float
    timestamp: datetime
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization"""
        data = asdict(self)
        data['timestamp'] = self.timestamp.isoformat()
        return data


class DockerManagerError(Exception):
    """Custom exception for Docker manager errors"""
    pass


class DockerManager:
    """
    Docker Manager class for container operations and system monitoring
    
    Provides methods for:
    - Container lifecycle management (start, stop, restart, remove)
    - Container information retrieval
    - System statistics and monitoring
    - Container statistics collection
    """
    
    def __init__(self, mock_mode: bool = False):
        """Initialize Docker manager with Docker client"""
        self.mock_mode = mock_mode
        self._connection_retries = 0
        self._max_retries = 3
        self._retry_delay = 2  # seconds
        
        if mock_mode:
            # Mock mode for testing without Docker daemon
            self.client = None
            logger.info("Docker manager initialized in mock mode")
            return
        
        self._initialize_docker_client()
    
    def _initialize_docker_client(self):
        """Initialize Docker client with retry logic"""
        for attempt in range(self._max_retries):
            try:
                self.client = docker.from_env()
                # Test connection
                self.client.ping()
                logger.info("Docker client initialized successfully")
                self._connection_retries = 0
                return
            except docker.errors.DockerException as e:
                self._connection_retries += 1
                logger.warning(f"Docker connection attempt {attempt + 1} failed: {e}")
                
                if attempt < self._max_retries - 1:
                    import time
                    time.sleep(self._retry_delay)
                else:
                    logger.error(f"Failed to initialize Docker client after {self._max_retries} attempts: {e}")
                    raise DockerManagerError(f"Docker connection failed after {self._max_retries} attempts: {e}")
    
    def _ensure_connection(self):
        """Ensure Docker connection is available, retry if needed"""
        if self.mock_mode:
            return True
            
        try:
            if self.client is None:
                self._initialize_docker_client()
            else:
                # Test existing connection
                self.client.ping()
            return True
        except docker.errors.DockerException as e:
            logger.warning(f"Docker connection lost, attempting to reconnect: {e}")
            try:
                self._initialize_docker_client()
                return True
            except DockerManagerError:
                logger.error("Failed to reconnect to Docker daemon")
                return False
    
    def is_docker_available(self) -> bool:
        """Check if Docker daemon is available"""
        if self.mock_mode:
            return True
            
        try:
            self.client.ping()
            return True
        except docker.errors.DockerException:
            return False
    
    def list_containers(self, all_containers: bool = True) -> List[ContainerInfo]:
        """
        List all containers
        
        Args:
            all_containers: If True, include stopped containers
            
        Returns:
            List of ContainerInfo objects
        """
        if self.mock_mode:
            return self._get_mock_containers(all_containers)
        
        if not self._ensure_connection():
            raise DockerManagerError("Docker daemon is not available. Please ensure Docker is running.")
        
        try:
            containers = self.client.containers.list(all=all_containers)
            container_list = []
            
            for container in containers:
                try:
                    container_info = self._container_to_info(container)
                    container_list.append(container_info)
                except Exception as e:
                    logger.warning(f"Failed to process container {container.id}: {e}")
                    # Continue with other containers instead of failing completely
                    continue
            
            logger.info(f"Retrieved {len(container_list)} containers")
            return container_list
            
        except docker.errors.APIError as e:
            logger.error(f"Docker API error listing containers: {e}")
            raise DockerManagerError(f"Failed to list containers: Docker API error - {e}")
        except docker.errors.DockerException as e:
            logger.error(f"Docker error listing containers: {e}")
            raise DockerManagerError(f"Failed to list containers: Docker service error - {e}")
        except Exception as e:
            logger.error(f"Unexpected error listing containers: {e}")
            raise DockerManagerError(f"Failed to list containers: Unexpected error - {e}")
    
    def get_container(self, container_id: str) -> Optional[ContainerInfo]:
        """
        Get container information by ID or name
        
        Args:
            container_id: Container ID or name
            
        Returns:
            ContainerInfo object or None if not found
        """
        try:
            container = self.client.containers.get(container_id)
            return self._container_to_info(container)
            
        except docker.errors.NotFound:
            logger.warning(f"Container not found: {container_id}")
            return None
        except docker.errors.DockerException as e:
            logger.error(f"Failed to get container {container_id}: {e}")
            raise DockerManagerError(f"Failed to get container: {e}")
    
    def start_container(self, container_id: str) -> bool:
        """
        Start a container
        
        Args:
            container_id: Container ID or name
            
        Returns:
            True if successful, False otherwise
        """
        if self.mock_mode:
            logger.info(f"Mock: Started container: {container_id}")
            return True
        
        if not self._ensure_connection():
            raise DockerManagerError("Docker daemon is not available. Please ensure Docker is running.")
        
        try:
            container = self.client.containers.get(container_id)
            
            # Check current status
            container.reload()
            if container.status == 'running':
                logger.info(f"Container {container_id} is already running")
                return True
            
            container.start()
            logger.info(f"Started container: {container_id}")
            return True
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            raise DockerManagerError(f"Container '{container_id}' not found. It may have been removed.")
        except docker.errors.APIError as e:
            if "already started" in str(e).lower():
                logger.info(f"Container {container_id} is already running")
                return True
            logger.error(f"Docker API error starting container {container_id}: {e}")
            raise DockerManagerError(f"Failed to start container: {e}")
        except docker.errors.DockerException as e:
            logger.error(f"Docker error starting container {container_id}: {e}")
            raise DockerManagerError(f"Failed to start container: Docker service error - {e}")
        except Exception as e:
            logger.error(f"Unexpected error starting container {container_id}: {e}")
            raise DockerManagerError(f"Failed to start container: Unexpected error - {e}")
    
    def stop_container(self, container_id: str, timeout: int = 10) -> bool:
        """
        Stop a container
        
        Args:
            container_id: Container ID or name
            timeout: Timeout in seconds before force kill
            
        Returns:
            True if successful, False otherwise
        """
        if self.mock_mode:
            logger.info(f"Mock: Stopped container: {container_id}")
            return True
        
        try:
            container = self.client.containers.get(container_id)
            container.stop(timeout=timeout)
            logger.info(f"Stopped container: {container_id}")
            return True
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            raise DockerManagerError(f"Container not found: {container_id}")
        except docker.errors.APIError as e:
            logger.error(f"Failed to stop container {container_id}: {e}")
            raise DockerManagerError(f"Failed to stop container: {e}")
    
    def restart_container(self, container_id: str, timeout: int = 10) -> bool:
        """
        Restart a container
        
        Args:
            container_id: Container ID or name
            timeout: Timeout in seconds before force kill
            
        Returns:
            True if successful, False otherwise
        """
        if self.mock_mode:
            logger.info(f"Mock: Restarted container: {container_id}")
            return True
        
        try:
            container = self.client.containers.get(container_id)
            container.restart(timeout=timeout)
            logger.info(f"Restarted container: {container_id}")
            return True
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            raise DockerManagerError(f"Container not found: {container_id}")
        except docker.errors.APIError as e:
            logger.error(f"Failed to restart container {container_id}: {e}")
            raise DockerManagerError(f"Failed to restart container: {e}")
    
    def remove_container(self, container_id: str, force: bool = False) -> bool:
        """
        Remove a container
        
        Args:
            container_id: Container ID or name
            force: Force removal of running container
            
        Returns:
            True if successful, False otherwise
        """
        try:
            container = self.client.containers.get(container_id)
            container.remove(force=force)
            logger.info(f"Removed container: {container_id}")
            return True
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            raise DockerManagerError(f"Container not found: {container_id}")
        except docker.errors.APIError as e:
            logger.error(f"Failed to remove container {container_id}: {e}")
            raise DockerManagerError(f"Failed to remove container: {e}")
    
    def get_container_logs(self, container_id: str, lines: int = 100) -> str:
        """
        Get container logs
        
        Args:
            container_id: Container ID or name
            lines: Number of lines to retrieve
            
        Returns:
            Container logs as string
        """
        try:
            container = self.client.containers.get(container_id)
            logs = container.logs(tail=lines, timestamps=True)
            return logs.decode('utf-8', errors='replace')
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            raise DockerManagerError(f"Container not found: {container_id}")
        except docker.errors.APIError as e:
            logger.error(f"Failed to get logs for container {container_id}: {e}")
            raise DockerManagerError(f"Failed to get container logs: {e}")
    
    def get_container_stats(self, container_id: str) -> Optional[ContainerStats]:
        """
        Get real-time container statistics
        
        Args:
            container_id: Container ID or name
            
        Returns:
            ContainerStats object or None if container not running
        """
        try:
            container = self.client.containers.get(container_id)
            
            # Only get stats for running containers
            if container.status != 'running':
                return None
            
            # Get stats (single reading, not streaming)
            stats = container.stats(stream=False)
            
            return self._parse_container_stats(container_id, container.name, stats)
            
        except docker.errors.NotFound:
            logger.error(f"Container not found: {container_id}")
            return None
        except docker.errors.APIError as e:
            logger.error(f"Failed to get stats for container {container_id}: {e}")
            return None
    
    def get_system_stats(self) -> SystemStats:
        """
        Get system-wide Docker statistics
        
        Returns:
            SystemStats object
        """
        if self.mock_mode:
            return self._get_mock_system_stats()
        
        try:
            # Get container counts
            all_containers = self.client.containers.list(all=True)
            running_containers = [c for c in all_containers if c.status == 'running']
            stopped_containers = [c for c in all_containers if c.status != 'running']
            
            # Get image count
            images = self.client.images.list()
            
            # Get volume count
            volumes = self.client.volumes.list()
            
            # Get network count
            networks = self.client.networks.list()
            
            # Get system info
            system_info = self.client.info()
            
            # Calculate memory stats
            memory_total = system_info.get('MemTotal', 0)
            memory_used = memory_total - system_info.get('MemoryLimit', memory_total)
            memory_percent = (memory_used / memory_total * 100) if memory_total > 0 else 0
            
            # Get disk usage (Docker system df equivalent)
            try:
                df_info = self.client.df()
                disk_used = sum([
                    df_info.get('LayersSize', 0),
                    df_info.get('ImagesSize', 0),
                    df_info.get('ContainersSize', 0),
                    df_info.get('VolumesSize', 0)
                ])
                # Estimate total disk as used + available space
                disk_total = disk_used + 50 * 1024 * 1024 * 1024  # Assume 50GB available
                disk_percent = (disk_used / disk_total * 100) if disk_total > 0 else 0
            except:
                disk_used = 0
                disk_total = 0
                disk_percent = 0
            
            return SystemStats(
                containers_running=len(running_containers),
                containers_stopped=len(stopped_containers),
                containers_total=len(all_containers),
                images_total=len(images),
                volumes_total=len(volumes),
                networks_total=len(networks),
                cpu_count=system_info.get('NCPU', 0),
                memory_total=memory_total,
                memory_used=memory_used,
                memory_percent=memory_percent,
                disk_total=disk_total,
                disk_used=disk_used,
                disk_percent=disk_percent,
                timestamp=datetime.utcnow()
            )
            
        except docker.errors.DockerException as e:
            logger.error(f"Failed to get system stats: {e}")
            raise DockerManagerError(f"Failed to get system stats: {e}")
    
    def get_all_container_stats(self) -> List[ContainerStats]:
        """
        Get statistics for all running containers
        
        Returns:
            List of ContainerStats objects
        """
        try:
            running_containers = self.client.containers.list(filters={'status': 'running'})
            stats_list = []
            
            for container in running_containers:
                try:
                    stats = self.get_container_stats(container.id)
                    if stats:
                        stats_list.append(stats)
                except Exception as e:
                    logger.warning(f"Failed to get stats for container {container.name}: {e}")
                    continue
            
            return stats_list
            
        except docker.errors.DockerException as e:
            logger.error(f"Failed to get container stats: {e}")
            raise DockerManagerError(f"Failed to get container stats: {e}")
    
    def _container_to_info(self, container) -> ContainerInfo:
        """Convert Docker container object to ContainerInfo"""
        # Parse container status
        status_map = {
            'running': ContainerStatus.RUNNING,
            'exited': ContainerStatus.STOPPED,
            'paused': ContainerStatus.PAUSED,
            'restarting': ContainerStatus.RESTARTING,
            'removing': ContainerStatus.REMOVING,
            'dead': ContainerStatus.DEAD,
            'created': ContainerStatus.CREATED
        }
        
        status = status_map.get(container.status, ContainerStatus.UNKNOWN)
        
        # Parse dates
        created = None
        started = None
        
        try:
            created_str = container.attrs.get('Created')
            if created_str:
                created = datetime.fromisoformat(created_str.replace('Z', '+00:00'))
        except:
            pass
        
        try:
            started_str = container.attrs.get('State', {}).get('StartedAt')
            if started_str and started_str != '0001-01-01T00:00:00Z':
                started = datetime.fromisoformat(started_str.replace('Z', '+00:00'))
        except:
            pass
        
        # Parse ports
        ports = {}
        port_bindings = container.attrs.get('NetworkSettings', {}).get('Ports', {})
        for container_port, host_bindings in port_bindings.items():
            if host_bindings:
                ports[container_port] = [
                    f"{binding.get('HostIp', '0.0.0.0')}:{binding.get('HostPort')}"
                    for binding in host_bindings
                ]
            else:
                ports[container_port] = []
        
        return ContainerInfo(
            id=container.id[:12],  # Short ID
            name=container.name,
            image=container.image.tags[0] if container.image.tags else container.image.id[:12],
            status=status,
            state=container.attrs.get('State', {}).get('Status', 'unknown'),
            created=created,
            started=started,
            ports=ports,
            labels=container.labels or {},
            command=container.attrs.get('Config', {}).get('Cmd', []),
            image_id=container.image.id[:12],
            network_mode=container.attrs.get('HostConfig', {}).get('NetworkMode', 'default'),
            restart_policy=container.attrs.get('HostConfig', {}).get('RestartPolicy', {})
        )
    
    def _parse_container_stats(self, container_id: str, container_name: str, stats: Dict) -> ContainerStats:
        """Parse Docker stats JSON into ContainerStats object"""
        try:
            # CPU calculation
            cpu_delta = stats['cpu_stats']['cpu_usage']['total_usage'] - \
                       stats['precpu_stats']['cpu_usage']['total_usage']
            system_delta = stats['cpu_stats']['system_cpu_usage'] - \
                          stats['precpu_stats']['system_cpu_usage']
            
            cpu_percent = 0.0
            if system_delta > 0 and cpu_delta > 0:
                cpu_count = len(stats['cpu_stats']['cpu_usage'].get('percpu_usage', [1]))
                cpu_percent = (cpu_delta / system_delta) * cpu_count * 100.0
            
            # Memory calculation
            memory_usage = stats['memory_stats']['usage']
            memory_limit = stats['memory_stats']['limit']
            memory_percent = (memory_usage / memory_limit * 100) if memory_limit > 0 else 0
            
            # Network calculation
            network_rx = 0
            network_tx = 0
            networks = stats.get('networks', {})
            for interface in networks.values():
                network_rx += interface.get('rx_bytes', 0)
                network_tx += interface.get('tx_bytes', 0)
            
            # Block I/O calculation
            block_read = 0
            block_write = 0
            blkio_stats = stats.get('blkio_stats', {})
            for entry in blkio_stats.get('io_service_bytes_recursive', []):
                if entry.get('op') == 'Read':
                    block_read += entry.get('value', 0)
                elif entry.get('op') == 'Write':
                    block_write += entry.get('value', 0)
            
            return ContainerStats(
                container_id=container_id,
                container_name=container_name,
                cpu_percent=round(cpu_percent, 2),
                memory_usage=memory_usage,
                memory_limit=memory_limit,
                memory_percent=round(memory_percent, 2),
                network_rx=network_rx,
                network_tx=network_tx,
                block_read=block_read,
                block_write=block_write,
                timestamp=datetime.utcnow()
            )
            
        except (KeyError, ZeroDivisionError, TypeError) as e:
            logger.error(f"Failed to parse container stats: {e}")
            # Return zero stats if parsing fails
            return ContainerStats(
                container_id=container_id,
                container_name=container_name,
                cpu_percent=0.0,
                memory_usage=0,
                memory_limit=0,
                memory_percent=0.0,
                network_rx=0,
                network_tx=0,
                block_read=0,
                block_write=0,
                timestamp=datetime.utcnow()
            )
    
    def list_images(self) -> List[ImageInfo]:
        """List all Docker images"""
        if self.mock_mode:
            return self._get_mock_images()
        
        try:
            self._ensure_connection()
            images = self.client.images.list()
            image_list = []
            
            for image in images:
                # Handle images without repository tags
                repo_tags = image.tags if image.tags else ["<none>:<none>"]
                for tag in repo_tags:
                    if ":" in tag:
                        repository, tag_name = tag.rsplit(":", 1)
                    else:
                        repository, tag_name = tag, "latest"
                    
                    image_info = ImageInfo(
                        id=image.id,
                        repository=repository,
                        tag=tag_name,
                        size=image.attrs.get('Size', 0),
                        created=datetime.fromisoformat(image.attrs.get('Created', '').replace('Z', '+00:00')),
                        labels=image.attrs.get('Config', {}).get('Labels') or {}
                    )
                    image_list.append(image_info)
            
            return image_list
            
        except Exception as e:
            logger.error(f"Failed to list images: {e}")
            raise DockerManagerError(f"Failed to list images: {e}")
    
    def remove_image(self, image_id: str, force: bool = False) -> bool:
        """Remove a Docker image"""
        if self.mock_mode:
            logger.info(f"Mock: Would remove image {image_id}")
            return True
        
        try:
            self._ensure_connection()
            self.client.images.remove(image_id, force=force)
            logger.info(f"Image {image_id} removed successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to remove image {image_id}: {e}")
            raise DockerManagerError(f"Failed to remove image: {e}")
    
    def list_volumes(self) -> List[VolumeInfo]:
        """List all Docker volumes"""
        if self.mock_mode:
            return self._get_mock_volumes()
        
        try:
            self._ensure_connection()
            volumes = self.client.volumes.list()
            volume_list = []
            
            for volume in volumes:
                volume_info = VolumeInfo(
                    name=volume.name,
                    driver=volume.attrs.get('Driver', 'local'),
                    mountpoint=volume.attrs.get('Mountpoint', ''),
                    created=datetime.fromisoformat(volume.attrs.get('CreatedAt', '').replace('Z', '+00:00')),
                    labels=volume.attrs.get('Labels') or {}
                )
                volume_list.append(volume_info)
            
            return volume_list
            
        except Exception as e:
            logger.error(f"Failed to list volumes: {e}")
            raise DockerManagerError(f"Failed to list volumes: {e}")
    
    def remove_volume(self, volume_name: str, force: bool = False) -> bool:
        """Remove a Docker volume"""
        if self.mock_mode:
            logger.info(f"Mock: Would remove volume {volume_name}")
            return True
        
        try:
            self._ensure_connection()
            volume = self.client.volumes.get(volume_name)
            volume.remove(force=force)
            logger.info(f"Volume {volume_name} removed successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to remove volume {volume_name}: {e}")
            raise DockerManagerError(f"Failed to remove volume: {e}")
    
    def list_networks(self) -> List[NetworkInfo]:
        """List all Docker networks"""
        if self.mock_mode:
            return self._get_mock_networks()
        
        try:
            self._ensure_connection()
            networks = self.client.networks.list()
            network_list = []
            
            for network in networks:
                containers = []
                if 'Containers' in network.attrs:
                    containers = list(network.attrs['Containers'].keys())
                
                network_info = NetworkInfo(
                    id=network.id,
                    name=network.name,
                    driver=network.attrs.get('Driver', 'bridge'),
                    scope=network.attrs.get('Scope', 'local'),
                    created=datetime.fromisoformat(network.attrs.get('Created', '').replace('Z', '+00:00')),
                    labels=network.attrs.get('Labels') or {},
                    containers=containers
                )
                network_list.append(network_info)
            
            return network_list
            
        except Exception as e:
            logger.error(f"Failed to list networks: {e}")
            raise DockerManagerError(f"Failed to list networks: {e}")
    
    def remove_network(self, network_id: str) -> bool:
        """Remove a Docker network"""
        if self.mock_mode:
            logger.info(f"Mock: Would remove network {network_id}")
            return True
        
        try:
            self._ensure_connection()
            network = self.client.networks.get(network_id)
            network.remove()
            logger.info(f"Network {network_id} removed successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to remove network {network_id}: {e}")
            raise DockerManagerError(f"Failed to remove network: {e}")
    
    def prune_images(self) -> Dict[str, Any]:
        """Remove unused images"""
        if self.mock_mode:
            return {"ImagesDeleted": [{"Deleted": "mock_image_1"}, {"Deleted": "mock_image_2"}], "SpaceReclaimed": 1024*1024*100}
        
        try:
            self._ensure_connection()
            result = self.client.images.prune()
            logger.info(f"Pruned images, reclaimed {result.get('SpaceReclaimed', 0)} bytes")
            
            # Ensure all fields exist and are not None
            cleaned_result = {
                "ImagesDeleted": result.get('ImagesDeleted') or [],
                "SpaceReclaimed": result.get('SpaceReclaimed') or 0
            }
            return cleaned_result
            
        except Exception as e:
            logger.error(f"Failed to prune images: {e}")
            raise DockerManagerError(f"Failed to prune images: {e}")
    
    def prune_volumes(self) -> Dict[str, Any]:
        """Remove unused volumes"""
        if self.mock_mode:
            return {"VolumesDeleted": ["mock_volume_1", "mock_volume_2"], "SpaceReclaimed": 1024*1024*50}
        
        try:
            self._ensure_connection()
            result = self.client.volumes.prune()
            logger.info(f"Pruned volumes, reclaimed {result.get('SpaceReclaimed', 0)} bytes")
            
            # Ensure all fields exist and are not None
            cleaned_result = {
                "VolumesDeleted": result.get('VolumesDeleted') or [],
                "SpaceReclaimed": result.get('SpaceReclaimed') or 0
            }
            return cleaned_result
            
        except Exception as e:
            logger.error(f"Failed to prune volumes: {e}")
            raise DockerManagerError(f"Failed to prune volumes: {e}")
    
    def prune_networks(self) -> Dict[str, Any]:
        """Remove unused networks"""
        if self.mock_mode:
            return {"NetworksDeleted": ["mock_network_1"]}
        
        try:
            self._ensure_connection()
            result = self.client.networks.prune()
            logger.info(f"Pruned networks: {result}")
            
            # Ensure all fields exist and are not None
            cleaned_result = {
                "NetworksDeleted": result.get('NetworksDeleted') or []
            }
            return cleaned_result
            
        except Exception as e:
            logger.error(f"Failed to prune networks: {e}")
            raise DockerManagerError(f"Failed to prune networks: {e}")
    
    def _get_mock_images(self) -> List[ImageInfo]:
        """Generate mock image data for testing"""
        return [
            ImageInfo(
                id="sha256:abc123",
                repository="nginx",
                tag="latest",
                size=133 * 1024 * 1024,  # 133MB
                created=datetime.utcnow() - timedelta(days=7),
                labels={"maintainer": "NGINX Docker Maintainers"}
            ),
            ImageInfo(
                id="sha256:def456",
                repository="postgres",
                tag="13",
                size=314 * 1024 * 1024,  # 314MB
                created=datetime.utcnow() - timedelta(days=14),
                labels={"version": "13.8"}
            ),
            ImageInfo(
                id="sha256:ghi789",
                repository="python",
                tag="3.9",
                size=885 * 1024 * 1024,  # 885MB
                created=datetime.utcnow() - timedelta(days=21),
                labels={"python.version": "3.9.16"}
            )
        ]
    
    def _get_mock_volumes(self) -> List[VolumeInfo]:
        """Generate mock volume data for testing"""
        return [
            VolumeInfo(
                name="postgres_data",
                driver="local",
                mountpoint="/var/lib/docker/volumes/postgres_data/_data",
                created=datetime.utcnow() - timedelta(days=5),
                labels={"app": "database"},
                size=512 * 1024 * 1024  # 512MB
            ),
            VolumeInfo(
                name="nginx_logs",
                driver="local",
                mountpoint="/var/lib/docker/volumes/nginx_logs/_data",
                created=datetime.utcnow() - timedelta(days=2),
                labels={"app": "web"},
                size=128 * 1024 * 1024  # 128MB
            )
        ]
    
    def _get_mock_networks(self) -> List[NetworkInfo]:
        """Generate mock network data for testing"""
        return [
            NetworkInfo(
                id="abc123456789",
                name="bridge",
                driver="bridge",
                scope="local",
                created=datetime.utcnow() - timedelta(days=30),
                labels={},
                containers=["web-server", "database"]
            ),
            NetworkInfo(
                id="def456789012",
                name="host",
                driver="host",
                scope="local",
                created=datetime.utcnow() - timedelta(days=30),
                labels={},
                containers=[]
            ),
            NetworkInfo(
                id="ghi789012345",
                name="app_network",
                driver="bridge",
                scope="local",
                created=datetime.utcnow() - timedelta(days=7),
                labels={"project": "myapp"},
                containers=["web-server"]
            )
        ]
    
    def _get_mock_containers(self, all_containers: bool = True) -> List[ContainerInfo]:
        """Generate mock container data for testing"""
        mock_containers = [
            ContainerInfo(
                id="abc123456789",
                name="web-server",
                image="nginx:latest",
                status=ContainerStatus.RUNNING,
                state="running",
                created=datetime.utcnow() - timedelta(days=2),
                started=datetime.utcnow() - timedelta(hours=1),
                ports={"80/tcp": ["0.0.0.0:8080"]},
                labels={"app": "web", "env": "production"},
                command=["nginx", "-g", "daemon off;"],
                image_id="def456789012",
                network_mode="bridge",
                restart_policy={"Name": "unless-stopped"}
            ),
            ContainerInfo(
                id="def456789012",
                name="database",
                image="postgres:13",
                status=ContainerStatus.RUNNING,
                state="running",
                created=datetime.utcnow() - timedelta(days=5),
                started=datetime.utcnow() - timedelta(days=1),
                ports={"5432/tcp": ["127.0.0.1:5432"]},
                labels={"app": "db", "env": "production"},
                command=["postgres"],
                image_id="ghi789012345",
                network_mode="bridge",
                restart_policy={"Name": "always"}
            ),
            ContainerInfo(
                id="ghi789012345",
                name="worker",
                image="python:3.9",
                status=ContainerStatus.STOPPED,
                state="exited",
                created=datetime.utcnow() - timedelta(days=1),
                started=None,
                ports={},
                labels={"app": "worker", "env": "development"},
                command=["python", "worker.py"],
                image_id="jkl012345678",
                network_mode="bridge",
                restart_policy={"Name": "no"}
            )
        ]
        
        if all_containers:
            return mock_containers
        else:
            return [c for c in mock_containers if c.status == ContainerStatus.RUNNING]
    
    def _get_mock_system_stats(self) -> SystemStats:
        """Generate mock system statistics for testing"""
        return SystemStats(
            containers_running=2,
            containers_stopped=1,
            containers_total=3,
            images_total=5,
            volumes_total=2,
            networks_total=3,
            cpu_count=4,
            memory_total=8 * 1024 * 1024 * 1024,  # 8GB
            memory_used=4 * 1024 * 1024 * 1024,   # 4GB
            memory_percent=50.0,
            disk_total=100 * 1024 * 1024 * 1024,  # 100GB
            disk_used=25 * 1024 * 1024 * 1024,    # 25GB
            disk_percent=25.0,
            timestamp=datetime.utcnow()
        )


# Global Docker manager instance
docker_manager = None

def get_docker_manager(mock_mode: bool = False) -> DockerManager:
    """Get global Docker manager instance"""
    global docker_manager
    if docker_manager is None:
        try:
            docker_manager = DockerManager(mock_mode=False)
        except DockerManagerError:
            # Fall back to mock mode if Docker is not available
            logger.warning("Docker not available, falling back to mock mode")
            docker_manager = DockerManager(mock_mode=True)
    return docker_manager


def format_bytes(bytes_value: int) -> str:
    """Format bytes into human readable format"""
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_value < 1024.0:
            return f"{bytes_value:.1f} {unit}"
        bytes_value /= 1024.0
    return f"{bytes_value:.1f} PB"


def format_uptime(started: Optional[datetime]) -> str:
    """Format container uptime"""
    if not started:
        return "Not started"
    
    uptime = datetime.utcnow() - started.replace(tzinfo=None)
    
    if uptime.days > 0:
        return f"{uptime.days}d {uptime.seconds // 3600}h"
    elif uptime.seconds >= 3600:
        return f"{uptime.seconds // 3600}h {(uptime.seconds % 3600) // 60}m"
    elif uptime.seconds >= 60:
        return f"{uptime.seconds // 60}m {uptime.seconds % 60}s"
    else:
        return f"{uptime.seconds}s"