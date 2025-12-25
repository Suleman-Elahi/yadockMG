# Docker Management UI

A minimal, efficient web-based Docker management tool built with FastAPI, HTMX, and Tailwind CSS.

## Features

- **Passwordless Authentication**: Magic links and Google OAuth
- **Real-time Container Management**: Start, stop, restart containers with live updates
- **System Monitoring**: CPU, memory, and container statistics
- **Multi-channel Notifications**: Discord, Telegram, Email, and 80+ services via Apprise
- **Image Update Detection**: Automatic checking for newer container images
- **Minimal UI**: Clean, Hacker News-inspired interface

## Tech Stack

- **Backend**: FastAPI (Python)
- **Frontend**: HTMX + Tailwind CSS CDN
- **Database**: SQLite with SQLAlchemy
- **Docker Integration**: Docker SDK for Python
- **Notifications**: Apprise
- **Authentication**: Authlib + ItsDangerous

## Quick Start

### Prerequisites

- Python 3.9+
- Docker
- uv (Python package manager)

### Installation

1. Clone the repository:
```bash
git clone <repository-url>
cd docker-management-ui
```

2. Install dependencies with uv:
```bash
uv sync
```

3. Set up environment variables:
```bash
cp .env.example .env
# Edit .env with your configuration
```

4. Run the application:
```bash
uv run python main.py
```

The application will be available at `http://localhost:8000`

## Configuration

### Environment Variables

Create a `.env` file with the following variables:

```env
# Application
SECRET_KEY=your-secret-key-here
DEBUG=true

# Database
DATABASE_URL=sqlite:///./docker_manager.db

# Authentication
GOOGLE_CLIENT_ID=your-google-client-id
GOOGLE_CLIENT_SECRET=your-google-client-secret
ALLOWED_EMAILS=admin@example.com,user@example.com

# Email (for magic links)
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your-email@gmail.com
SMTP_PASSWORD=your-app-password

# Notifications (optional)
DEFAULT_NOTIFICATION_URLS=discord://webhook_id/webhook_token,tgram://bot_token/chat_id
```

### Docker Permissions

The application needs access to the Docker socket. You can either:

1. **Run with Docker socket mounted** (recommended for containers):
```yaml
services:
  docker-manager:
    image: docker-management-ui
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
    user: "0"  # or add user to docker group
```

2. **Add user to docker group** (for local development):
```bash
sudo usermod -aG docker $USER
# Log out and back in
```

## Development

### Project Structure

```
docker-management-ui/
├── main.py                 # FastAPI application
├── auth.py                 # Authentication logic
├── docker_utils.py         # Docker SDK integration
├── notifications.py        # Apprise notifications
├── database.py            # SQLAlchemy models
├── templates/             # Jinja2 templates
│   ├── base.html
│   ├── dashboard.html
│   ├── containers.html
│   └── login.html
├── static/               # CSS and static files
└── tests/               # Test suite
```

### Running Tests

```bash
# Install dev dependencies
uv sync --dev

# Run tests
uv run pytest

# Run with coverage
uv run pytest --cov=.
```

### Code Quality

```bash
# Format code
uv run black .

# Lint code
uv run ruff check .

# Type checking
uv run mypy .
```

## API Endpoints

### Authentication
- `GET /auth/login` - Login page
- `POST /auth/magic-link` - Send magic link
- `GET /auth/verify` - Verify magic link token
- `GET /auth/google` - Google OAuth login
- `GET /auth/callback` - OAuth callback
- `POST /auth/logout` - Logout

### Container Management
- `GET /api/containers/list` - List all containers
- `POST /api/containers/{id}/start` - Start container
- `POST /api/containers/{id}/stop` - Stop container
- `POST /api/containers/{id}/restart` - Restart container

### Statistics
- `GET /api/stats/system` - System statistics
- `GET /api/stats/containers` - Container statistics

### Settings
- `GET /settings` - Settings page
- `POST /api/settings/notifications` - Update notification config

## Deployment

### Docker Compose

```yaml
version: '3.8'
services:
  docker-manager:
    build: .
    ports:
      - "8000:8000"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ./data:/app/data
    environment:
      - DATABASE_URL=sqlite:///./data/docker_manager.db
      - SECRET_KEY=${SECRET_KEY}
    restart: unless-stopped
```

### Environment Setup

1. Create production `.env` file
2. Set up reverse proxy (nginx/traefik)
3. Configure SSL certificates
4. Set up backup for SQLite database

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests
5. Run the test suite
6. Submit a pull request

## License

MIT License - see LICENSE file for details.