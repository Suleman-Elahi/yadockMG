# Requirements Document

## Introduction

A web-based Docker management tool that provides a minimal, efficient interface for monitoring and managing Docker containers. The system features passwordless authentication, real-time notifications, and a clean "Hacker News" style UI built with FastAPI, HTMX, and Tailwind CSS.

## Glossary

- **Docker_Manager**: The web application system for managing Docker containers
- **Container_Monitor**: Component that tracks Docker container states and events
- **Auth_System**: Authentication subsystem handling magic links and Google OAuth
- **Notification_Service**: Service that sends alerts via multiple channels using Apprise
- **Dashboard**: Main interface displaying container statistics and management controls
- **Magic_Link**: Passwordless authentication token sent via email
- **Session_Manager**: Component managing user session state and cookies

## Requirements

### Requirement 1: User Authentication

**User Story:** As a system administrator, I want to authenticate without passwords, so that I can securely access the Docker management interface with minimal friction.

#### Acceptance Criteria

1. WHEN a user enters their email address, THE Auth_System SHALL generate a signed magic link token and send it via email
2. WHEN a user clicks a magic link, THE Auth_System SHALL validate the token and create an HTTP-only session cookie
3. WHEN a user authenticates via Google OAuth, THE Auth_System SHALL verify the email against an allowed users list and create a session
4. WHEN an unauthenticated user accesses protected routes, THE Auth_System SHALL redirect them to the login page
5. THE Session_Manager SHALL maintain user sessions using secure HTTP-only cookies

### Requirement 2: Docker Container Management

**User Story:** As a system administrator, I want to view and control Docker containers, so that I can manage my containerized applications efficiently.

#### Acceptance Criteria

1. WHEN the dashboard loads, THE Container_Monitor SHALL display all Docker containers with their current status
2. WHEN a user clicks stop on a running container, THE Docker_Manager SHALL stop the container and update the display
3. WHEN a user clicks start on a stopped container, THE Docker_Manager SHALL start the container and update the display
4. WHEN a user clicks restart on a container, THE Docker_Manager SHALL restart the container and update the display
5. THE Container_Monitor SHALL display container names, status, and available actions in a tabular format

### Requirement 3: Real-time Container Monitoring

**User Story:** As a system administrator, I want to receive notifications about container events, so that I can respond quickly to issues and deployments.

#### Acceptance Criteria

1. WHEN a container fails with a non-zero exit code, THE Notification_Service SHALL send an alert with the container name and exit code
2. WHEN a new container is created, THE Notification_Service SHALL send a deployment notification
3. WHEN the system starts, THE Container_Monitor SHALL begin monitoring the Docker event stream continuously
4. THE Notification_Service SHALL support multiple notification channels including Discord, Telegram, and email
5. THE Docker_Manager SHALL allow users to configure notification URLs and toggle notification types

### Requirement 4: System Statistics Dashboard

**User Story:** As a system administrator, I want to view real-time system and container statistics, so that I can monitor resource usage and performance.

#### Acceptance Criteria

1. THE Dashboard SHALL display CPU and memory usage statistics for running containers
2. WHEN statistics are displayed, THE Dashboard SHALL update the data every 5 seconds automatically
3. THE Dashboard SHALL show system-wide resource utilization metrics
4. WHEN containers are started or stopped, THE Dashboard SHALL reflect the changes in real-time
5. THE Dashboard SHALL maintain a clean, minimal interface similar to Hacker News styling

### Requirement 5: Image Update Detection

**User Story:** As a system administrator, I want to be notified when newer container images are available, so that I can keep my deployments up to date.

#### Acceptance Criteria

1. WHEN checking for updates, THE Docker_Manager SHALL compare local image digests with registry digests
2. WHEN a newer image version is detected, THE Notification_Service SHALL send an update notification
3. THE Docker_Manager SHALL periodically check for image updates for tracked containers
4. THE Docker_Manager SHALL query Docker Hub API to retrieve latest image information
5. THE Docker_Manager SHALL store known image states to detect changes

### Requirement 6: Web Interface and User Experience

**User Story:** As a system administrator, I want a fast, responsive web interface, so that I can efficiently manage containers without page reloads.

#### Acceptance Criteria

1. THE Dashboard SHALL use HTMX for partial page updates without full page reloads
2. WHEN users interact with container controls, THE Dashboard SHALL update only the affected elements
3. THE Dashboard SHALL implement a fixed sidebar layout with fluid main content area
4. THE Dashboard SHALL use Tailwind CSS for styling with a minimal, clean aesthetic
5. THE Dashboard SHALL render server-side using Jinja2 templates for fast initial loads

### Requirement 7: Data Persistence and Configuration

**User Story:** As a system administrator, I want my settings and session data to persist, so that I don't lose configuration between restarts.

#### Acceptance Criteria

1. THE Docker_Manager SHALL store user sessions in SQLite database
2. THE Docker_Manager SHALL persist notification configuration settings
3. THE Docker_Manager SHALL maintain known container states to detect new deployments
4. WHEN the system restarts, THE Docker_Manager SHALL restore user sessions and settings
5. THE Docker_Manager SHALL provide database migration capabilities for schema updates

### Requirement 8: Security and Access Control

**User Story:** As a system administrator, I want secure access to Docker operations, so that unauthorized users cannot manage my containers.

#### Acceptance Criteria

1. THE Docker_Manager SHALL require authentication for all container management operations
2. THE Auth_System SHALL use secure token generation for magic links with expiration
3. THE Session_Manager SHALL implement secure session handling with HTTP-only cookies
4. THE Docker_Manager SHALL validate user permissions before executing Docker operations
5. THE Docker_Manager SHALL run with appropriate Docker socket permissions for container management