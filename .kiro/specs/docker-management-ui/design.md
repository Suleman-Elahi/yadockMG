# Design Document: Docker Management UI

## Overview

The Docker Management UI is a web-based application that provides a minimal, efficient interface for monitoring and managing Docker containers. Built with FastAPI, HTMX, and Tailwind CSS, it emphasizes server-side rendering with dynamic partial updates, passwordless authentication, and comprehensive notification capabilities.

The system follows a hypermedia-driven architecture where the server renders HTML fragments that are dynamically swapped into the DOM, eliminating the need for complex client-side JavaScript while maintaining a responsive user experience.

## Architecture

### High-Level Architecture

```mermaid
graph TB
    subgraph "Web Browser"
        UI[HTMX Frontend]
    end
    
    subgraph "FastAPI Application"
        Router[FastAPI Router]
        Auth[Auth System]
        Templates[Jinja2 Templates]
    end
    
    subgraph "Core Services"
        DockerMgr[Docker Manager]
        Monitor[Container Monitor]
        Notifier[Notification Service]
    end
    
    subgraph "External Systems"
        Docker[Docker Engine]
        Registry[Docker Registry]
        SQLite[(SQLite DB)]
        Email[Email Service]
        NotifServices[Notification Services<br/>Discord, Telegram, etc.]
    end
    
    UI -->|HTMX Requests| Router
    Router --> Auth
    Router --> Templates
    Router --> DockerMgr
    
    DockerMgr --> Docker
    Monitor --> Docker
    Monitor --> Registry
    Monitor --> Notifier
    
    Auth --> SQLite
    Auth --> Email
    Notifier --> NotifServices
    
    DockerMgr --> SQLite
    Monitor --> SQLite
```

### Technology Stack

- **Backend Framework**: FastAPI (async, high-performance Python web framework)
- **Frontend Enhancement**: HTMX (enables AJAX and partial page updates via HTML attributes)
- **Styling**: Tailwind CSS (utility-first CSS framework via CDN)
- **Templating**: Jinja2 (server-side HTML template rendering)
- **Database**: SQLite (lightweight, file-based database)
- **Docker Integration**: Docker SDK for Python (official Docker API client)
- **Authentication**: Authlib (OAuth integration) + ItsDangerous (secure token generation)
- **Notifications**: Apprise (unified interface for 80+ notification services)

## Components and Interfaces

### 1. FastAPI Application Layer

**Main Application (`main.py`)**
- FastAPI application instance with middleware configuration
- Route definitions and dependency injection
- Static file serving and template configuration
- CORS and security headers setup

**Authentication System (`auth.py`)**
```python
class AuthSystem:
    async def generate_magic_link(email: str) -> str
    async def verify_magic_token(token: str) -> Optional[User]
    async def google_oauth_callback(code: str) -> Optional[User]
    async def create_session(user: User) -> str
    async def get_current_user(session_token: str) -> Optional[User]
```

**Session Management**
- HTTP-only cookies for session storage
- Secure token generation using ItsDangerous
- Session expiration and renewal logic
- User permission validation

### 2. Docker Management Layer

**Docker Manager (`docker_utils.py`)**
```python
class DockerManager:
    async def list_containers() -> List[Container]
    async def start_container(container_id: str) -> ContainerStatus
    async def stop_container(container_id: str) -> ContainerStatus
    async def restart_container(container_id: str) -> ContainerStatus
    async def get_container_stats(container_id: str) -> ContainerStats
    async def get_system_stats() -> SystemStats
```

**Container Monitor (`docker_utils.py`)**
```python
class ContainerMonitor:
    async def start_event_monitoring() -> None
    async def check_image_updates() -> List[ImageUpdate]
    async def get_container_logs(container_id: str) -> str
    def register_event_handler(event_type: str, handler: Callable)
```

### 3. Notification System

**Notification Service (`notifications.py`)**
```python
class NotificationService:
    def __init__(self, apprise_urls: List[str])
    async def send_container_failure(container_name: str, exit_code: int)
    async def send_new_deployment(container_name: str)
    async def send_image_update(container_name: str, new_version: str)
    async def test_notification_config() -> bool
```

**Apprise Integration**
- Support for Discord, Telegram, Email, Slack, and 80+ other services
- URL-based configuration for easy service setup
- Async notification delivery with error handling
- Notification templating and formatting

### 4. Data Layer

**Database Models (`database.py`)**
```python
class User(SQLAlchemyBase):
    id: int
    email: str
    google_id: Optional[str]
    created_at: datetime
    last_login: datetime

class Session(SQLAlchemyBase):
    id: str
    user_id: int
    created_at: datetime
    expires_at: datetime
    
class NotificationConfig(SQLAlchemyBase):
    user_id: int
    service_url: str
    enabled: bool
    event_types: List[str]

class ContainerState(SQLAlchemyBase):
    container_id: str
    name: str
    image_digest: str
    last_seen: datetime
    status: str
```

### 5. Web Interface Layer

**Template Structure**
```
/templates
├── base.html          # Layout with sidebar and HTMX setup
├── dashboard.html     # Main dashboard with stats
├── containers.html    # Container management interface
├── login.html         # Authentication forms
├── settings.html      # Notification configuration
└── components/        # Reusable HTMX components
    ├── container_row.html
    ├── stats_panel.html
    └── notification_form.html
```

**HTMX Integration Patterns**
- Partial page updates using `hx-get`, `hx-post`, `hx-target`
- Automatic polling for real-time stats with `hx-trigger="every 5s"`
- Form submissions with immediate UI feedback
- Error handling with `hx-on` event handlers

## Data Models

### Container Data Model
```python
@dataclass
class Container:
    id: str
    name: str
    image: str
    status: ContainerStatus  # running, stopped, paused, restarting
    created: datetime
    ports: List[PortMapping]
    labels: Dict[str, str]
    
@dataclass
class ContainerStats:
    cpu_percent: float
    memory_usage: int
    memory_limit: int
    network_rx: int
    network_tx: int
    block_read: int
    block_write: int
```

### Authentication Data Model
```python
@dataclass
class User:
    id: int
    email: str
    google_id: Optional[str]
    is_admin: bool
    allowed_containers: List[str]  # Container name patterns
    
@dataclass
class MagicLinkToken:
    email: str
    expires_at: datetime
    used: bool
```

### Notification Data Model
```python
@dataclass
class NotificationEvent:
    event_type: EventType  # container_failed, container_created, image_updated
    container_name: str
    timestamp: datetime
    details: Dict[str, Any]
    
@dataclass
class NotificationConfig:
    service_urls: List[str]
    enabled_events: List[EventType]
    rate_limit: int  # Max notifications per hour
```

Now I need to use the prework tool to analyze the acceptance criteria before writing the correctness properties:

<function_calls>
<invoke name="prework">
<parameter name="featureName">docker-management-ui

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system—essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

The following properties define the correctness requirements for the Docker Management UI system. Each property represents a universal rule that must hold across all valid inputs and system states.

### Authentication and Security Properties

**Property 1: Magic Link Generation and Validation**
*For any* valid email address, generating a magic link should produce a signed token that, when validated, creates a session with secure HTTP-only cookie attributes.
**Validates: Requirements 1.1, 1.2, 1.5, 8.2, 8.3**

**Property 2: OAuth Authentication Flow**
*For any* Google OAuth response, the system should only create sessions for users whose emails are in the allowed users list.
**Validates: Requirements 1.3**

**Property 3: Access Control Enforcement**
*For any* protected route accessed without valid authentication, the system should redirect to the login page and deny access to container operations.
**Validates: Requirements 1.4, 8.1, 8.4**

### Container Management Properties

**Property 4: Container State Display**
*For any* set of Docker containers, the dashboard should display all containers with their current status, names, and available actions in tabular format.
**Validates: Requirements 2.1, 2.5**

**Property 5: Container Control Operations**
*For any* container and any valid state change operation (start, stop, restart), executing the operation should change the container's state and update the UI display to reflect the new state.
**Validates: Requirements 2.2, 2.3, 2.4, 4.4**

### Notification System Properties

**Property 6: Event-Based Notifications**
*For any* container event (failure with non-zero exit code, creation, or image update), the notification service should send an alert containing the container name and relevant event details to all configured notification channels.
**Validates: Requirements 3.1, 3.2, 5.2**

**Property 7: Notification Configuration Management**
*For any* notification service URL and event type configuration, the system should store the configuration and use it to determine which notifications to send.
**Validates: Requirements 3.4, 3.5**

### Statistics and Monitoring Properties

**Property 8: Statistics Display**
*For any* running container or system-wide metrics, the dashboard should display CPU and memory usage statistics in the correct format.
**Validates: Requirements 4.1, 4.3**

### Image Management Properties

**Property 9: Image Update Detection**
*For any* container image, comparing local and registry digests should correctly identify when newer versions are available and trigger appropriate notifications.
**Validates: Requirements 5.1, 5.4**

**Property 10: Container State Tracking**
*For any* container state change, the system should persist the new state and use it to detect new deployments versus existing containers.
**Validates: Requirements 5.5, 7.3**

### Web Interface Properties

**Property 11: HTMX Partial Updates**
*For any* user interaction with container controls, the response should contain HTMX attributes and update only the affected DOM elements without full page reloads.
**Validates: Requirements 6.1, 6.2**

**Property 12: Server-Side Rendering**
*For any* page request, the system should return fully rendered HTML using Jinja2 templates with appropriate Tailwind CSS classes and fixed sidebar layout.
**Validates: Requirements 6.3, 6.4, 6.5**

### Data Persistence Properties

**Property 13: Database Operations**
*For any* user session, notification configuration, or container state data, the system should correctly store and retrieve the data from SQLite, including proper restoration after system restarts.
**Validates: Requirements 7.1, 7.2, 7.4, 7.5**

## Error Handling

### Authentication Errors
- **Invalid Magic Links**: Expired or tampered tokens should be rejected with clear error messages
- **OAuth Failures**: Failed Google authentication should redirect to login with error indication
- **Session Expiration**: Expired sessions should trigger re-authentication without data loss

### Docker Operation Errors
- **Container Not Found**: Operations on non-existent containers should return appropriate error responses
- **Permission Denied**: Docker socket permission issues should be logged and reported to administrators
- **Operation Failures**: Failed container operations should be retried once and then reported as errors

### Notification Errors
- **Service Unavailable**: Failed notification deliveries should be logged and optionally retried
- **Invalid Configuration**: Malformed notification URLs should be validated and rejected with helpful messages
- **Rate Limiting**: Excessive notifications should be throttled to prevent spam

### Database Errors
- **Connection Failures**: Database unavailability should be handled gracefully with appropriate fallbacks
- **Migration Failures**: Schema update errors should be logged and prevent application startup
- **Data Corruption**: Invalid data should be detected and handled without crashing the application

### Network and External Service Errors
- **Docker Registry Unavailable**: Image update checks should handle registry timeouts gracefully
- **Email Service Failures**: Magic link delivery failures should be logged and reported to users
- **Docker Daemon Unavailable**: Loss of Docker connection should be detected and reported in the UI

## Testing Strategy

### Dual Testing Approach

The system will employ both unit testing and property-based testing to ensure comprehensive coverage:

**Unit Tests** will verify:
- Specific examples of authentication flows (valid/invalid tokens, OAuth responses)
- Edge cases in container operations (empty container lists, invalid container IDs)
- Error conditions and exception handling
- Integration points between components
- Database schema migrations and data integrity

**Property-Based Tests** will verify:
- Universal properties across all valid inputs using Hypothesis (Python property-based testing library)
- Each correctness property will be implemented as a separate property-based test
- Minimum 100 iterations per property test to ensure thorough input coverage
- Smart generators that create realistic test data (valid email addresses, container configurations, notification URLs)

### Property Test Configuration

Each property-based test will:
- Run a minimum of 100 iterations to ensure comprehensive input coverage
- Use Hypothesis library for Python property-based testing
- Include a comment tag referencing the design document property: **Feature: docker-management-ui, Property {number}: {property_text}**
- Generate realistic test data using custom strategies for Docker containers, user sessions, and notification configurations
- Test both success and failure scenarios where applicable

### Testing Framework Setup

- **Unit Testing**: pytest with async support for FastAPI testing
- **Property Testing**: Hypothesis with custom strategies for domain objects
- **Integration Testing**: TestClient for FastAPI with Docker test containers
- **Database Testing**: In-memory SQLite for fast test execution
- **Mock Services**: Mock Docker API and notification services for isolated testing

### Test Data Generation

Custom Hypothesis strategies will generate:
- Valid email addresses and user credentials
- Realistic container configurations with various states
- Notification service URLs for supported platforms
- Database records with proper relationships and constraints
- HTMX requests and responses with correct attributes

The testing strategy ensures that both specific examples work correctly (unit tests) and that universal properties hold across all possible inputs (property tests), providing confidence in the system's correctness and robustness.