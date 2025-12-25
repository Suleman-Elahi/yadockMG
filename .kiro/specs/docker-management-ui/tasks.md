# Implementation Plan: Docker Management UI

## Overview

This implementation plan breaks down the Docker Management UI into discrete coding tasks that build incrementally. The approach prioritizes core functionality first, with authentication, container management, and basic UI, followed by advanced features like notifications and image monitoring.

## Tasks

- [x] 1. Set up project structure and dependencies
  - Create FastAPI application structure with main.py, pyproject.toml (using uv for Python package management)
  - Install and configure FastAPI, HTMX, Tailwind CSS, Docker SDK, SQLAlchemy, Authlib, Apprise using uv
  - Set up basic project directories (/templates, /static, /tests)
  - Configure uv virtual environment and dependency management
  - _Requirements: All requirements (foundational)_

- [ ] 2. Implement database models and setup
  - [x] 2.1 Create SQLAlchemy models for User, Session, NotificationConfig, ContainerState
    - Define database schema with proper relationships and constraints
    - Implement database initialization and migration functions
    - _Requirements: 7.1, 7.2, 7.3, 7.5_

  - [x]* 2.2 Write property test for database operations
    - **Property 13: Database Operations**
    - **Validates: Requirements 7.1, 7.2, 7.4, 7.5**

- [ ] 3. Implement authentication system
  - [x] 3.1 Create magic link authentication with ItsDangerous
    - Implement token generation, email sending, and token validation
    - Create secure session management with HTTP-only cookies
    - _Requirements: 1.1, 1.2, 1.5, 8.2, 8.3_

  - [x]* 3.2 Write property test for magic link authentication
    - **Property 1: Magic Link Generation and Validation**
    - **Validates: Requirements 1.1, 1.2, 1.5, 8.2, 8.3**

  - [x] 3.3 Implement Google OAuth integration with Authlib
    - Set up OAuth flow with Google, user verification against allowed list
    - _Requirements: 1.3_

  - [x]* 3.4 Write property test for OAuth authentication
    - **Property 2: OAuth Authentication Flow**
    - **Validates: Requirements 1.3**

  - [x] 3.5 Create authentication middleware and route protection
    - Implement FastAPI dependency for user authentication
    - Add redirect logic for unauthenticated access
    - _Requirements: 1.4, 8.1, 8.4_

  - [x]* 3.6 Write property test for access control
    - **Property 3: Access Control Enforcement**
    - **Validates: Requirements 1.4, 8.1, 8.4**

- [x] 4. Checkpoint - Authentication system complete
  - Ensure all authentication tests pass, verify magic links and OAuth work correctly

- [ ] 5. Implement Docker integration
  - [x] 5.1 Create Docker manager class with container operations
    - Implement list, start, stop, restart container functions using Docker SDK
    - Add container stats retrieval and system metrics
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 4.1, 4.3_

  - [ ]* 5.2 Write property test for container state display
    - **Property 4: Container State Display**
    - **Validates: Requirements 2.1, 2.5**

  - [ ]* 5.3 Write property test for container control operations
    - **Property 5: Container Control Operations**
    - **Validates: Requirements 2.2, 2.3, 2.4, 4.4**

  - [ ]* 5.4 Write property test for statistics display
    - **Property 8: Statistics Display**
    - **Validates: Requirements 4.1, 4.3**

- [ ] 6. Create web interface templates and routes
  - [x] 6.1 Create base Jinja2 templates with Tailwind CSS
    - Implement base.html with sidebar layout, dashboard.html, containers.html, login.html
    - Add HTMX script and configure partial update patterns
    - _Requirements: 6.3, 6.4, 6.5_

  - [x] 6.2 Implement FastAPI routes for container management
    - Create routes for dashboard, container list, container actions (start/stop/restart)
    - Implement HTMX partial updates for container operations
    - _Requirements: 6.1, 6.2_

  - [ ]* 6.3 Write property test for HTMX partial updates
    - **Property 11: HTMX Partial Updates**
    - **Validates: Requirements 6.1, 6.2**

  - [ ]* 6.4 Write property test for server-side rendering
    - **Property 12: Server-Side Rendering**
    - **Validates: Requirements 6.3, 6.4, 6.5**

- [x] 7. Checkpoint - Core functionality complete
  - Ensure authentication, container management, and basic UI work together correctly

- [ ] 8. Implement notification system
  - [x] 8.1 Create Apprise-based notification service
    - Implement notification sending for multiple services (Discord, Telegram, Email)
    - Add notification configuration management and storage
    - _Requirements: 3.4, 3.5_

  - [ ]* 8.2 Write property test for notification configuration
    - **Property 7: Notification Configuration Management**
    - **Validates: Requirements 3.4, 3.5**

  - [x] 8.3 Implement Docker event monitoring
    - Create background task to monitor Docker event stream
    - Add event handlers for container failures and new deployments
    - _Requirements: 3.1, 3.2_

  - [ ]* 8.4 Write property test for event-based notifications
    - **Property 6: Event-Based Notifications**
    - **Validates: Requirements 3.1, 3.2, 5.2**

- [ ] 9. Implement image update detection
  - [x] 9.1 Create image update checker with Docker Hub API integration
    - Implement digest comparison between local and registry images
    - Add periodic update checking and notification triggers
    - _Requirements: 5.1, 5.4, 5.5_

  - [ ]* 9.2 Write property test for image update detection
    - **Property 9: Image Update Detection**
    - **Validates: Requirements 5.1, 5.4**

  - [ ]* 9.3 Write property test for container state tracking
    - **Property 10: Container State Tracking**
    - **Validates: Requirements 5.5, 7.3**

- [ ] 10. Add real-time statistics polling
  - [x] 10.1 Implement HTMX polling for live stats updates
    - Create stats API endpoint that returns formatted HTML
    - Add automatic 5-second polling to dashboard
    - _Requirements: 4.2, 4.4_

  - [ ]* 10.2 Write unit tests for statistics polling
    - Test stats endpoint returns correct HTML format
    - Test polling behavior and error handling
    - _Requirements: 4.2_

- [ ] 11. Implement settings and configuration interface
  - [x] 11.1 Create settings page for notification configuration
    - Add forms for notification URL management and event type toggles
    - Implement HTMX form submission with validation
    - _Requirements: 3.5_

  - [ ]* 11.2 Write unit tests for settings interface
    - Test form validation and configuration persistence
    - Test notification URL format validation
    - _Requirements: 3.5_

- [x] 12. Add comprehensive error handling
  - [x] 12.1 Implement error handling for all major failure scenarios
    - Add error handling for Docker operations, authentication failures, database errors
    - Create user-friendly error messages and logging
    - _Requirements: All error handling scenarios_

  - [ ]* 12.2 Write unit tests for error conditions
    - Test authentication failures, Docker operation errors, notification failures
    - Test error message display and logging
    - _Requirements: All error handling scenarios_

- [x] 13. Final integration and testing
  - [x] 13.1 Wire all components together and test end-to-end flows
    - Integrate authentication, container management, notifications, and settings
    - Test complete user workflows from login to container management
    - _Requirements: All requirements integration_

  - [x]* 13.2 Write integration tests for complete workflows
    - Test full authentication flow with container operations
    - Test notification delivery for various events
    - _Requirements: All requirements integration_

- [x] 14. Final checkpoint - Complete system verification
  - Ensure all tests pass, verify all requirements are met, test system with real Docker containers

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Checkpoints ensure incremental validation and provide opportunities for user feedback
- Property tests validate universal correctness properties using Hypothesis
- Unit tests validate specific examples and edge cases
- The implementation builds incrementally: authentication → container management → UI → notifications → advanced features