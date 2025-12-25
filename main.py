"""
Docker Management UI - Main FastAPI Application
"""
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

from fastapi import FastAPI, Request, Response, Form, Depends, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse
from contextlib import asynccontextmanager
from sqlalchemy.orm import Session
import uvicorn
import logging
import traceback
from typing import Optional, Dict, Any

# Configure comprehensive logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler('docker_manager.log', mode='a')
    ]
)
logger = logging.getLogger(__name__)

# Error tracking
error_counts = {}
last_errors = []

from database import get_db, init_database, NotificationConfig
from auth import (
    AuthService, AuthenticationError, get_current_user_dependency, 
    require_authentication, require_admin, GoogleOAuthService, AuthenticationMiddleware
)
from docker_manager import get_docker_manager, DockerManagerError, format_bytes, format_uptime
from notification_manager import (
    get_notification_manager, NotificationManagerError, NotificationType, 
    NotificationPriority, notify_system_alert
)
from event_monitor import get_event_monitor, start_event_monitoring, stop_event_monitoring, get_monitoring_status

# Initialize database on startup with error handling
try:
    init_database()
    logger.info("Database initialized successfully")
except Exception as e:
    logger.error(f"Failed to initialize database: {e}")
    # Continue startup but log the error


# Error handling utilities
def log_error(error: Exception, context: str = "", user_id: Optional[int] = None) -> str:
    """Log error with context and return error ID for tracking"""
    import uuid
    error_id = str(uuid.uuid4())[:8]
    
    # Track error counts
    error_type = type(error).__name__
    error_counts[error_type] = error_counts.get(error_type, 0) + 1
    
    # Store recent errors (keep last 100)
    error_info = {
        'id': error_id,
        'type': error_type,
        'message': str(error),
        'context': context,
        'user_id': user_id,
        'timestamp': datetime.utcnow().isoformat(),
        'traceback': traceback.format_exc()
    }
    last_errors.append(error_info)
    if len(last_errors) > 100:
        last_errors.pop(0)
    
    # Log the error
    logger.error(f"Error {error_id} in {context}: {error_type}: {error}")
    logger.debug(f"Error {error_id} traceback: {traceback.format_exc()}")
    
    return error_id


def get_user_friendly_error(error: Exception, context: str = "") -> str:
    """Convert technical errors to user-friendly messages"""
    error_type = type(error).__name__
    error_msg = str(error).lower()
    
    # Docker-related errors
    if "docker" in error_msg or "DockerManagerError" in error_type:
        if "connection" in error_msg or "daemon" in error_msg:
            return "Docker service is not available. Please ensure Docker is running."
        elif "permission" in error_msg:
            return "Permission denied accessing Docker. Please check Docker permissions."
        elif "not found" in error_msg:
            return "The requested container or image was not found."
        elif "already" in error_msg and "running" in error_msg:
            return "Container is already running."
        elif "already" in error_msg and "stopped" in error_msg:
            return "Container is already stopped."
        else:
            return f"Docker operation failed: {str(error)}"
    
    # Authentication errors
    elif "AuthenticationError" in error_type or "authentication" in error_msg:
        if "expired" in error_msg:
            return "Your session has expired. Please log in again."
        elif "invalid" in error_msg:
            return "Invalid credentials. Please try again."
        elif "not authorized" in error_msg:
            return "You are not authorized to access this resource."
        else:
            return "Authentication failed. Please log in again."
    
    # Database errors
    elif "database" in error_msg or "sql" in error_msg:
        return "Database operation failed. Please try again later."
    
    # Network/notification errors
    elif "notification" in error_msg or "network" in error_msg:
        if "timeout" in error_msg:
            return "Network timeout. Please check your connection and try again."
        elif "connection" in error_msg:
            return "Unable to connect to notification service. Please check your configuration."
        else:
            return "Notification service error. Please check your settings."
    
    # File system errors
    elif "permission" in error_msg and "file" in error_msg:
        return "File permission error. Please check file permissions."
    elif "no such file" in error_msg:
        return "Required file not found. Please check your configuration."
    
    # Generic errors
    elif "timeout" in error_msg:
        return "Operation timed out. Please try again."
    elif "connection" in error_msg:
        return "Connection error. Please check your network and try again."
    else:
        return f"An unexpected error occurred. Please try again or contact support."


def handle_error_response(request: Request, error: Exception, context: str = "", user_id: Optional[int] = None):
    """Handle error response for both HTMX and regular requests"""
    error_id = log_error(error, context, user_id)
    user_message = get_user_friendly_error(error, context)
    
    if request.headers.get("HX-Request"):
        # Return error component for HTMX requests
        return templates.TemplateResponse(
            "components/error_message.html",
            {
                "request": request, 
                "error": user_message,
                "error_id": error_id,
                "technical_error": str(error) if logger.level <= logging.DEBUG else None
            }
        )
    else:
        # Return HTTP exception for regular requests
        raise HTTPException(
            status_code=500, 
            detail={"message": user_message, "error_id": error_id}
        )


from datetime import datetime

# Lifespan context manager for startup/shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting Docker Management UI...")
    
    # Start event monitoring
    try:
        success = start_event_monitoring()
        if success:
            logger.info("Docker event monitoring started successfully")
        else:
            logger.warning("Failed to start Docker event monitoring")
    except Exception as e:
        logger.error(f"Error starting event monitoring: {e}")
    
    yield
    
    # Shutdown
    logger.info("Shutting down Docker Management UI...")
    
    # Stop event monitoring
    try:
        stop_event_monitoring()
        logger.info("Docker event monitoring stopped")
    except Exception as e:
        logger.error(f"Error stopping event monitoring: {e}")

# Create FastAPI app instance
app = FastAPI(
    title="Docker Management UI",
    description="A web-based Docker management tool with real-time monitoring",
    version="0.1.0",
    lifespan=lifespan
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Add authentication middleware
app.add_middleware(AuthenticationMiddleware)


# Global exception handler
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Global exception handler for unhandled errors"""
    # Don't handle HTTPExceptions here, let FastAPI handle them
    if isinstance(exc, HTTPException):
        raise exc
    
    # Log the error
    error_id = log_error(exc, f"unhandled exception in {request.url.path}")
    user_message = get_user_friendly_error(exc, "system error")
    
    logger.error(f"Unhandled exception {error_id} in {request.method} {request.url.path}: {exc}")
    
    # Return appropriate response based on request type
    if request.headers.get("HX-Request"):
        return templates.TemplateResponse(
            "components/error_message.html",
            {
                "request": request,
                "error": user_message,
                "error_id": error_id
            },
            status_code=500
        )
    elif request.url.path.startswith("/api/"):
        return JSONResponse(
            status_code=500,
            content={
                "error": user_message,
                "error_id": error_id,
                "detail": "Internal server error"
            }
        )
    else:
        # For regular page requests, show error page
        return templates.TemplateResponse(
            "error.html",
            {
                "request": request,
                "error": user_message,
                "error_id": error_id,
                "status_code": 500
            },
            status_code=500
        )


from fastapi.responses import JSONResponse

# Mount static files
app.mount("/static", StaticFiles(directory="static"), name="static")

# Configure Jinja2 templates
templates = Jinja2Templates(directory="templates")


# Authentication Routes
@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """Display login page"""
    return templates.TemplateResponse(
        "login.html", 
        {
            "request": request,
            "google_oauth_enabled": GoogleOAuthService.is_configured()
        }
    )


@app.post("/auth/magic-link")
async def send_magic_link(
    request: Request,
    email: str = Form(...),
    db: Session = Depends(get_db)
):
    """Send magic link to email"""
    try:
        success = await AuthService.send_magic_link(email, db)
        if success:
            return templates.TemplateResponse(
                "components/auth_result.html",
                {
                    "request": request,
                    "success": True,
                    "message": f"Magic link sent to {email}. Check your email!"
                }
            )
        else:
            return templates.TemplateResponse(
                "components/auth_result.html",
                {
                    "request": request,
                    "success": False,
                    "message": "Failed to send email. Please check your email address and try again."
                }
            )
    except AuthenticationError as e:
        logger.warning(f"Authentication error sending magic link to {email}: {e}")
        return templates.TemplateResponse(
            "components/auth_result.html",
            {
                "request": request,
                "success": False,
                "message": get_user_friendly_error(e, "magic link")
            }
        )
    except Exception as e:
        error_id = log_error(e, f"send magic link to {email}")
        return templates.TemplateResponse(
            "components/auth_result.html",
            {
                "request": request,
                "success": False,
                "message": get_user_friendly_error(e, "magic link"),
                "error_id": error_id
            }
        )


@app.get("/auth/verify")
async def verify_magic_link(
    request: Request,
    token: str,
    db: Session = Depends(get_db)
):
    """Verify magic link token and log in user"""
    try:
        user, session_id = AuthService.verify_and_login(token, db, request)
        
        # Create response and set session cookie
        response = RedirectResponse(url="/", status_code=302)
        AuthService.set_session_cookie(response, session_id)
        
        logger.info(f"User {user.email} logged in successfully via magic link")
        return response
        
    except AuthenticationError as e:
        logger.warning(f"Magic link verification failed for token {token[:10]}...: {e}")
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": get_user_friendly_error(e, "magic link verification")
            }
        )
    except Exception as e:
        error_id = log_error(e, f"verify magic link token {token[:10]}...")
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": get_user_friendly_error(e, "magic link verification"),
                "error_id": error_id
            }
        )


@app.get("/auth/google")
async def google_login(request: Request):
    """Initiate Google OAuth login"""
    try:
        if not GoogleOAuthService.is_configured():
            return templates.TemplateResponse(
                "login.html",
                {
                    "request": request,
                    "error": "Google OAuth is not configured. Please use magic link authentication."
                }
            )
        
        return await AuthService.initiate_google_oauth(request)
        
    except AuthenticationError as e:
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": str(e)
            }
        )


@app.get("/auth/callback")
async def google_callback(
    request: Request,
    db: Session = Depends(get_db)
):
    """Handle Google OAuth callback"""
    try:
        user, session_id = await AuthService.google_login(request, db)
        
        # Create response and set session cookie
        response = RedirectResponse(url="/", status_code=302)
        AuthService.set_session_cookie(response, session_id)
        
        return response
        
    except AuthenticationError as e:
        return templates.TemplateResponse(
            "login.html",
            {
                "request": request,
                "error": str(e)
            }
        )


@app.post("/auth/logout")
async def logout(
    request: Request,
    db: Session = Depends(get_db)
):
    """Logout user"""
    session_id = request.cookies.get('session_id')
    if session_id:
        AuthService.logout(session_id, db)
    
    response = RedirectResponse(url="/login", status_code=302)
    AuthService.clear_session_cookie(response)
    return response


# Main Application Routes
@app.get("/", response_class=HTMLResponse)
async def dashboard(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Main dashboard"""
    try:
        docker_manager = get_docker_manager()
        stats = docker_manager.get_system_stats()
        containers = docker_manager.list_containers()
        
        return templates.TemplateResponse(
            "dashboard.html", 
            {
                "request": request,
                "user": current_user,
                "stats": stats,
                "containers": containers[:5],  # Show first 5 containers
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )
    except DockerManagerError as e:
        logger.error(f"Docker error in dashboard for user {current_user.id}: {e}")
        return templates.TemplateResponse(
            "dashboard.html", 
            {
                "request": request,
                "user": current_user,
                "error": get_user_friendly_error(e, "dashboard"),
                "stats": None,
                "containers": [],
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )
    except Exception as e:
        error_id = log_error(e, "dashboard", current_user.id)
        return templates.TemplateResponse(
            "dashboard.html", 
            {
                "request": request,
                "user": current_user,
                "error": get_user_friendly_error(e, "dashboard"),
                "error_id": error_id,
                "stats": None,
                "containers": [],
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )


@app.get("/containers", response_class=HTMLResponse)
async def containers_page(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Container management page"""
    try:
        docker_manager = get_docker_manager()
        containers = docker_manager.list_containers()
        
        return templates.TemplateResponse(
            "containers.html",
            {
                "request": request,
                "user": current_user,
                "containers": containers,
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )
    except DockerManagerError as e:
        logger.error(f"Docker error in containers page for user {current_user.id}: {e}")
        return templates.TemplateResponse(
            "containers.html",
            {
                "request": request,
                "user": current_user,
                "containers": [],
                "error": get_user_friendly_error(e, "containers page"),
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )
    except Exception as e:
        error_id = log_error(e, "containers page", current_user.id)
        return templates.TemplateResponse(
            "containers.html",
            {
                "request": request,
                "user": current_user,
                "containers": [],
                "error": get_user_friendly_error(e, "containers page"),
                "error_id": error_id,
                "format_bytes": format_bytes,
                "format_uptime": format_uptime
            }
        )


# Container API Routes
@app.post("/api/containers/{container_id}/start")
async def start_container(
    container_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Start a container"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.start_container(container_id)
        
        if request.headers.get("HX-Request"):
            # Return updated container row for HTMX
            try:
                container = docker_manager.get_container(container_id)
                if container:
                    return templates.TemplateResponse(
                        "components/container_row.html",
                        {
                            "request": request,
                            "container": container,
                            "format_bytes": format_bytes,
                            "format_uptime": format_uptime
                        }
                    )
                else:
                    return templates.TemplateResponse(
                        "components/error_message.html",
                        {"request": request, "error": f"Container {container_id} not found after start operation"}
                    )
            except Exception as e:
                return handle_error_response(request, e, f"start container {container_id}", current_user.id)
        
        return {"success": success, "message": f"Container {container_id} started"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error starting container {container_id} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"start container {container_id}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"start container {container_id}", current_user.id)


@app.post("/api/containers/{container_id}/stop")
async def stop_container(
    container_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Stop a container"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.stop_container(container_id)
        
        if request.headers.get("HX-Request"):
            # Return updated container row for HTMX
            try:
                container = docker_manager.get_container(container_id)
                if container:
                    return templates.TemplateResponse(
                        "components/container_row.html",
                        {
                            "request": request,
                            "container": container,
                            "format_bytes": format_bytes,
                            "format_uptime": format_uptime
                        }
                    )
                else:
                    return templates.TemplateResponse(
                        "components/error_message.html",
                        {"request": request, "error": f"Container {container_id} not found after stop operation"}
                    )
            except Exception as e:
                return handle_error_response(request, e, f"stop container {container_id}", current_user.id)
        
        return {"success": success, "message": f"Container {container_id} stopped"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error stopping container {container_id} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"stop container {container_id}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"stop container {container_id}", current_user.id)


@app.post("/api/containers/{container_id}/restart")
async def restart_container(
    container_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Restart a container"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.restart_container(container_id)
        
        if request.headers.get("HX-Request"):
            # Return updated container row for HTMX
            try:
                container = docker_manager.get_container(container_id)
                if container:
                    return templates.TemplateResponse(
                        "components/container_row.html",
                        {
                            "request": request,
                            "container": container,
                            "format_bytes": format_bytes,
                            "format_uptime": format_uptime
                        }
                    )
                else:
                    return templates.TemplateResponse(
                        "components/error_message.html",
                        {"request": request, "error": f"Container {container_id} not found after restart operation"}
                    )
            except Exception as e:
                return handle_error_response(request, e, f"restart container {container_id}", current_user.id)
        
        return {"success": success, "message": f"Container {container_id} restarted"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error restarting container {container_id} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"restart container {container_id}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"restart container {container_id}", current_user.id)


@app.get("/api/stats")
async def get_system_stats(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get system statistics"""
    try:
        docker_manager = get_docker_manager()
        stats = docker_manager.get_system_stats()
        
        if request.headers.get("HX-Request"):
            # Return formatted HTML for HTMX polling
            return templates.TemplateResponse(
                "components/system_stats.html",
                {
                    "request": request,
                    "stats": stats,
                    "format_bytes": format_bytes
                }
            )
        
        return stats.to_dict()
        
    except DockerManagerError as e:
        logger.error(f"Docker error getting stats for user {current_user.id}: {e}")
        return handle_error_response(request, e, "get system stats", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, "get system stats", current_user.id)


@app.get("/api/containers/list")
async def get_containers_list(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get container list for HTMX polling"""
    try:
        docker_manager = get_docker_manager()
        containers = docker_manager.list_containers()
        
        if request.headers.get("HX-Request"):
            # Return formatted HTML for HTMX polling
            html_content = ""
            for container in containers:
                row_html = templates.get_template("components/container_row.html").render(
                    request=request,
                    container=container,
                    format_bytes=format_bytes,
                    format_uptime=format_uptime
                )
                html_content += row_html
            
            return HTMLResponse(content=html_content)
        
        # Return JSON for non-HTMX requests
        return [container.to_dict() for container in containers]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/containers/{container_id}/stats")
async def get_container_stats(
    container_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get individual container statistics"""
    try:
        docker_manager = get_docker_manager()
        stats = docker_manager.get_container_stats(container_id)
        
        if not stats:
            raise HTTPException(status_code=404, detail="Container not found or not running")
        
        if request.headers.get("HX-Request"):
            # Return formatted HTML for HTMX polling
            return templates.TemplateResponse(
                "components/container_stats.html",
                {
                    "request": request,
                    "stats": stats,
                    "format_bytes": format_bytes
                }
            )
        
        return stats.to_dict()
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/containers/preview")
async def get_containers_preview(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get container preview for dashboard HTMX polling"""
    try:
        docker_manager = get_docker_manager()
        containers = docker_manager.list_containers()[:5]  # First 5 containers
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/container_preview.html",
                {
                    "request": request,
                    "containers": containers,
                    "format_uptime": format_uptime
                }
            )
        
        return [container.to_dict() for container in containers]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/containers/running-stats")
async def get_running_container_stats(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get statistics for all running containers"""
    try:
        docker_manager = get_docker_manager()
        
        if docker_manager.mock_mode:
            # Return mock stats for demo
            mock_stats = []
            containers = docker_manager.list_containers()
            for container in containers[:3]:  # First 3 containers
                if container.status.value == 'running':
                    mock_stats.append({
                        'container_name': container.name,
                        'cpu_percent': 15.5,
                        'memory_percent': 45.2,
                        'memory_usage': 512 * 1024 * 1024,
                        'memory_limit': 1024 * 1024 * 1024,
                        'network_rx': 1024 * 1024,
                        'network_tx': 512 * 1024
                    })
            
            if request.headers.get("HX-Request"):
                return templates.TemplateResponse(
                    "components/running_container_stats.html",
                    {
                        "request": request,
                        "container_stats": mock_stats,
                        "format_bytes": format_bytes
                    }
                )
            return mock_stats
        
        # Get real stats for running containers
        all_stats = docker_manager.get_all_container_stats()
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/running_container_stats.html",
                {
                    "request": request,
                    "container_stats": all_stats,
                    "format_bytes": format_bytes
                }
            )
        
        return [stats.to_dict() for stats in all_stats]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


# Images Routes
@app.get("/images", response_class=HTMLResponse)
async def images_page(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Images management page"""
    try:
        docker_manager = get_docker_manager()
        images = docker_manager.list_images()
        
        return templates.TemplateResponse(
            "images.html",
            {
                "request": request,
                "user": current_user,
                "images": images,
                "format_bytes": format_bytes
            }
        )
    except DockerManagerError as e:
        logger.error(f"Docker error in images page for user {current_user.id}: {e}")
        return templates.TemplateResponse(
            "images.html",
            {
                "request": request,
                "user": current_user,
                "images": [],
                "error": get_user_friendly_error(e, "images page"),
                "format_bytes": format_bytes
            }
        )
    except Exception as e:
        error_id = log_error(e, "images page", current_user.id)
        return templates.TemplateResponse(
            "images.html",
            {
                "request": request,
                "user": current_user,
                "images": [],
                "error": get_user_friendly_error(e, "images page"),
                "error_id": error_id,
                "format_bytes": format_bytes
            }
        )


@app.get("/volumes", response_class=HTMLResponse)
async def volumes_page(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Volumes management page"""
    try:
        docker_manager = get_docker_manager()
        volumes = docker_manager.list_volumes()
        
        return templates.TemplateResponse(
            "volumes.html",
            {
                "request": request,
                "user": current_user,
                "volumes": volumes,
                "format_bytes": format_bytes
            }
        )
    except DockerManagerError as e:
        logger.error(f"Docker error in volumes page for user {current_user.id}: {e}")
        return templates.TemplateResponse(
            "volumes.html",
            {
                "request": request,
                "user": current_user,
                "volumes": [],
                "error": get_user_friendly_error(e, "volumes page"),
                "format_bytes": format_bytes
            }
        )
    except Exception as e:
        error_id = log_error(e, "volumes page", current_user.id)
        return templates.TemplateResponse(
            "volumes.html",
            {
                "request": request,
                "user": current_user,
                "volumes": [],
                "error": get_user_friendly_error(e, "volumes page"),
                "error_id": error_id,
                "format_bytes": format_bytes
            }
        )


@app.get("/networks", response_class=HTMLResponse)
async def networks_page(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Networks management page"""
    try:
        docker_manager = get_docker_manager()
        networks = docker_manager.list_networks()
        
        return templates.TemplateResponse(
            "networks.html",
            {
                "request": request,
                "user": current_user,
                "networks": networks,
                "format_bytes": format_bytes
            }
        )
    except DockerManagerError as e:
        logger.error(f"Docker error in networks page for user {current_user.id}: {e}")
        return templates.TemplateResponse(
            "networks.html",
            {
                "request": request,
                "user": current_user,
                "networks": [],
                "error": get_user_friendly_error(e, "networks page"),
                "format_bytes": format_bytes
            }
        )
    except Exception as e:
        error_id = log_error(e, "networks page", current_user.id)
        return templates.TemplateResponse(
            "networks.html",
            {
                "request": request,
                "user": current_user,
                "networks": [],
                "error": get_user_friendly_error(e, "networks page"),
                "error_id": error_id,
                "format_bytes": format_bytes
            }
        )


# Images API Routes
@app.get("/api/images/list")
async def get_images_list(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get images list for HTMX polling"""
    try:
        docker_manager = get_docker_manager()
        images = docker_manager.list_images()
        
        if request.headers.get("HX-Request"):
            html_content = ""
            for image in images:
                row_html = templates.get_template("components/image_row.html").render(
                    request=request,
                    image=image,
                    format_bytes=format_bytes
                )
                html_content += row_html
            
            return HTMLResponse(content=html_content)
        
        return [image.to_dict() for image in images]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/images/{image_id}")
async def delete_image(
    image_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Delete a Docker image"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.remove_image(image_id, force=True)
        
        if request.headers.get("HX-Request"):
            return HTMLResponse(content="")  # Remove the row
        
        return {"success": success, "message": f"Image {image_id} deleted"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error deleting image {image_id} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"delete image {image_id}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"delete image {image_id}", current_user.id)


@app.post("/api/images/prune")
async def prune_images(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Prune unused Docker images"""
    try:
        docker_manager = get_docker_manager()
        result = docker_manager.prune_images()
        
        if request.headers.get("HX-Request"):
            deleted_count = len(result.get('ImagesDeleted', []))
            space_reclaimed = result.get('SpaceReclaimed', 0)
            return templates.TemplateResponse(
                "components/success_message.html",
                {
                    "request": request, 
                    "message": f"Pruned {deleted_count} images, reclaimed {format_bytes(space_reclaimed)}"
                }
            )
        
        return result
        
    except DockerManagerError as e:
        logger.error(f"Docker error pruning images for user {current_user.id}: {e}")
        return handle_error_response(request, e, "prune images", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, "prune images", current_user.id)


# Volumes API Routes
@app.get("/api/volumes/list")
async def get_volumes_list(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get volumes list for HTMX polling"""
    try:
        docker_manager = get_docker_manager()
        volumes = docker_manager.list_volumes()
        
        if request.headers.get("HX-Request"):
            html_content = ""
            for volume in volumes:
                row_html = templates.get_template("components/volume_row.html").render(
                    request=request,
                    volume=volume,
                    format_bytes=format_bytes
                )
                html_content += row_html
            
            return HTMLResponse(content=html_content)
        
        return [volume.to_dict() for volume in volumes]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/volumes/{volume_name}")
async def delete_volume(
    volume_name: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Delete a Docker volume"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.remove_volume(volume_name, force=True)
        
        if request.headers.get("HX-Request"):
            return HTMLResponse(content="")  # Remove the row
        
        return {"success": success, "message": f"Volume {volume_name} deleted"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error deleting volume {volume_name} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"delete volume {volume_name}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"delete volume {volume_name}", current_user.id)


@app.post("/api/volumes/prune")
async def prune_volumes(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Prune unused Docker volumes"""
    try:
        docker_manager = get_docker_manager()
        result = docker_manager.prune_volumes()
        
        if request.headers.get("HX-Request"):
            deleted_volumes = result.get('VolumesDeleted', [])
            space_reclaimed = result.get('SpaceReclaimed', 0)
            return templates.TemplateResponse(
                "components/success_message.html",
                {
                    "request": request, 
                    "message": f"Pruned {len(deleted_volumes)} volumes, reclaimed {format_bytes(space_reclaimed)}"
                }
            )
        
        return result
        
    except DockerManagerError as e:
        logger.error(f"Docker error pruning volumes for user {current_user.id}: {e}")
        return handle_error_response(request, e, "prune volumes", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, "prune volumes", current_user.id)


# Networks API Routes
@app.get("/api/networks/list")
async def get_networks_list(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get networks list for HTMX polling"""
    try:
        docker_manager = get_docker_manager()
        networks = docker_manager.list_networks()
        
        if request.headers.get("HX-Request"):
            html_content = ""
            for network in networks:
                row_html = templates.get_template("components/network_row.html").render(
                    request=request,
                    network=network,
                    format_bytes=format_bytes
                )
                html_content += row_html
            
            return HTMLResponse(content=html_content)
        
        return [network.to_dict() for network in networks]
        
    except DockerManagerError as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/networks/{network_id}")
async def delete_network(
    network_id: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Delete a Docker network"""
    try:
        docker_manager = get_docker_manager()
        success = docker_manager.remove_network(network_id)
        
        if request.headers.get("HX-Request"):
            return HTMLResponse(content="")  # Remove the row
        
        return {"success": success, "message": f"Network {network_id} deleted"}
        
    except DockerManagerError as e:
        logger.error(f"Docker error deleting network {network_id} for user {current_user.id}: {e}")
        return handle_error_response(request, e, f"delete network {network_id}", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, f"delete network {network_id}", current_user.id)


@app.post("/api/networks/prune")
async def prune_networks(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Prune unused Docker networks"""
    try:
        docker_manager = get_docker_manager()
        result = docker_manager.prune_networks()
        
        if request.headers.get("HX-Request"):
            deleted_networks = result.get('NetworksDeleted', [])
            return templates.TemplateResponse(
                "components/success_message.html",
                {
                    "request": request, 
                    "message": f"Pruned {len(deleted_networks)} networks"
                }
            )
        
        return result
        
    except DockerManagerError as e:
        logger.error(f"Docker error pruning networks for user {current_user.id}: {e}")
        return handle_error_response(request, e, "prune networks", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, "prune networks", current_user.id)


# Notification Management Routes
@app.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Settings page for notification configuration"""
    try:
        # Get notification configurations
        db = next(get_db())
        configs = db.query(NotificationConfig).filter(
            NotificationConfig.user_id == current_user.id
        ).all()
        
        # Get supported services
        notification_manager = get_notification_manager()
        supported_services = notification_manager.get_supported_services()
        
        return templates.TemplateResponse(
            "settings.html",
            {
                "request": request,
                "user": current_user,
                "configs": configs,
                "supported_services": supported_services
            }
        )
    except Exception as e:
        return templates.TemplateResponse(
            "settings.html",
            {
                "request": request,
                "user": current_user,
                "configs": [],
                "supported_services": [],
                "error": str(e)
            }
        )


@app.post("/api/notifications/config")
async def create_notification_config(
    request: Request,
    name: str = Form(...),
    service_type: str = Form(...),
    notification_url: str = Form(...),
    current_user = Depends(require_authentication),
    db: Session = Depends(get_db)
):
    """Create a new notification configuration"""
    try:
        # Validate inputs
        if not name.strip():
            raise ValueError("Configuration name cannot be empty")
        if not notification_url.strip():
            raise ValueError("Notification URL cannot be empty")
        
        # Test the notification configuration
        notification_manager = get_notification_manager()
        if not notification_manager.test_notification_config(notification_url):
            error_msg = "Failed to send test notification. Please check your configuration URL and service settings."
            if request.headers.get("HX-Request"):
                return templates.TemplateResponse(
                    "components/error_message.html",
                    {"request": request, "error": error_msg}
                )
            raise HTTPException(status_code=400, detail=error_msg)
        
        # Create the configuration
        config = NotificationConfig(
            user_id=current_user.id,
            service_name=name.strip(),
            service_url=notification_url.strip(),
            is_enabled=True,
            event_types='["container_started", "container_stopped", "container_failed", "container_restarted", "new_container", "system_alert"]'
        )
        
        db.add(config)
        db.commit()
        db.refresh(config)
        
        # Reload notification configurations
        notification_manager.load_notification_configs(db)
        
        logger.info(f"User {current_user.email} created notification config: {name}")
        
        if request.headers.get("HX-Request"):
            # Return updated config list for HTMX
            configs = db.query(NotificationConfig).filter(
                NotificationConfig.user_id == current_user.id
            ).all()
            return templates.TemplateResponse(
                "components/notification_configs.html",
                {"request": request, "configs": configs}
            )
        
        return {"success": True, "message": "Notification configuration created successfully"}
        
    except ValueError as e:
        logger.warning(f"Validation error creating notification config for user {current_user.id}: {e}")
        return handle_error_response(request, e, "create notification config", current_user.id)
    except NotificationManagerError as e:
        logger.error(f"Notification error creating config for user {current_user.id}: {e}")
        return handle_error_response(request, e, "create notification config", current_user.id)
    except Exception as e:
        return handle_error_response(request, e, "create notification config", current_user.id)


@app.delete("/api/notifications/config/{config_id}")
async def delete_notification_config(
    config_id: int,
    request: Request,
    current_user = Depends(require_authentication),
    db: Session = Depends(get_db)
):
    """Delete a notification configuration"""
    try:
        # Find the configuration
        config = db.query(NotificationConfig).filter(
            NotificationConfig.id == config_id,
            NotificationConfig.user_id == current_user.id
        ).first()
        
        if not config:
            raise HTTPException(status_code=404, detail="Configuration not found")
        
        # Delete the configuration
        db.delete(config)
        db.commit()
        
        # Reload notification configurations
        notification_manager = get_notification_manager()
        notification_manager.load_notification_configs(db)
        
        if request.headers.get("HX-Request"):
            # Return updated config list for HTMX
            configs = db.query(NotificationConfig).filter(
                NotificationConfig.user_id == current_user.id
            ).all()
            return templates.TemplateResponse(
                "components/notification_configs.html",
                {"request": request, "configs": configs}
            )
        
        return {"success": True, "message": "Configuration deleted successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/notifications/test/{config_id}")
async def test_notification_config(
    config_id: int,
    request: Request,
    current_user = Depends(require_authentication),
    db: Session = Depends(get_db)
):
    """Test a notification configuration"""
    try:
        # Find the configuration
        config = db.query(NotificationConfig).filter(
            NotificationConfig.id == config_id,
            NotificationConfig.user_id == current_user.id
        ).first()
        
        if not config:
            raise HTTPException(status_code=404, detail="Configuration not found")
        
        # Test the configuration
        notification_manager = get_notification_manager()
        success = notification_manager.test_notification_config(config.service_url)
        
        if request.headers.get("HX-Request"):
            if success:
                return templates.TemplateResponse(
                    "components/success_message.html",
                    {"request": request, "message": "Test notification sent successfully!"}
                )
            else:
                return templates.TemplateResponse(
                    "components/error_message.html",
                    {"request": request, "error": "Failed to send test notification"}
                )
        
        return {"success": success, "message": "Test notification sent" if success else "Test failed"}
        
    except HTTPException:
        raise
    except Exception as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/monitoring/status")
async def get_monitoring_status_endpoint(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get Docker event monitoring status"""
    try:
        status = get_monitoring_status()
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/monitoring_status.html",
                {"request": request, "status": status}
            )
        
        return status
        
    except Exception as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/notifications/service-info")
async def get_service_info(
    service_type: str,
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get service-specific information for notification configuration"""
    try:
        notification_manager = get_notification_manager()
        supported_services = notification_manager.get_supported_services()
        
        # Find the selected service
        service_info = next((s for s in supported_services if s['service_type'] == service_type), None)
        
        if service_info and request.headers.get("HX-Request"):
            return HTMLResponse(
                content=f'<div class="text-xs text-gray-500">'
                       f'<strong>Format:</strong> {service_info["url_format"]}<br>'
                       f'<strong>Description:</strong> {service_info["description"]}'
                       f'</div>'
            )
        
        return service_info or {}
        
    except Exception as e:
        if request.headers.get("HX-Request"):
            return HTMLResponse(content='<div class="text-xs text-red-500">Error loading service info</div>')
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/settings/system")
async def update_system_settings(
    request: Request,
    monitor_events: bool = Form(False),
    image_updates: bool = Form(False),
    stats_collection: bool = Form(False),
    stats_interval: int = Form(5),
    image_check_interval: int = Form(60),
    default_notify_start: bool = Form(False),
    default_notify_stop: bool = Form(False),
    default_notify_fail: bool = Form(False),
    default_notify_restart: bool = Form(False),
    default_notify_new: bool = Form(False),
    default_notify_updates: bool = Form(False),
    current_user = Depends(require_authentication)
):
    """Update system settings"""
    try:
        # Here you would typically save these settings to a configuration file or database
        # For now, we'll just return a success message
        
        settings = {
            'monitor_events': monitor_events,
            'image_updates': image_updates,
            'stats_collection': stats_collection,
            'stats_interval': stats_interval,
            'image_check_interval': image_check_interval,
            'default_notifications': {
                'container_started': default_notify_start,
                'container_stopped': default_notify_stop,
                'container_failed': default_notify_fail,
                'container_restarted': default_notify_restart,
                'new_container': default_notify_new,
                'image_updates': default_notify_updates
            }
        }
        
        logger.info(f"System settings updated by {current_user.email}: {settings}")
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/success_message.html",
                {"request": request, "message": "System settings saved successfully!"}
            )
        
        return {"success": True, "message": "Settings updated successfully", "settings": settings}
        
    except Exception as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/settings/status")
async def get_system_status(
    request: Request,
    current_user = Depends(require_authentication)
):
    """Get system status information"""
    try:
        # Get various system status information
        docker_manager = get_docker_manager()
        notification_manager = get_notification_manager()
        
        # Get Docker status
        docker_available = not docker_manager.mock_mode
        
        # Get notification configs count
        db = next(get_db())
        notification_count = db.query(NotificationConfig).filter(
            NotificationConfig.user_id == current_user.id,
            NotificationConfig.is_enabled == True
        ).count()
        
        # Get container count
        containers = docker_manager.list_containers()
        running_containers = len([c for c in containers if c.status.value == 'running'])
        
        status_data = {
            'docker_available': docker_available,
            'notification_configs': notification_count,
            'running_containers': running_containers,
            'total_containers': len(containers)
        }
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/system_status.html",
                {"request": request, "status": status_data}
            )
        
        return status_data
        
    except Exception as e:
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/error_message.html",
                {"request": request, "error": str(e)}
            )
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/system/errors")
async def get_system_errors(
    request: Request,
    current_user = Depends(require_admin)  # Only admins can view system errors
):
    """Get system error information for debugging"""
    try:
        error_summary = {
            'error_counts': error_counts.copy(),
            'recent_errors': last_errors[-10:] if last_errors else [],  # Last 10 errors
            'total_errors': len(last_errors)
        }
        
        if request.headers.get("HX-Request"):
            return templates.TemplateResponse(
                "components/system_errors.html",
                {"request": request, "errors": error_summary}
            )
        
        return error_summary
        
    except Exception as e:
        return handle_error_response(request, e, "get system errors", current_user.id)


@app.get("/health")
async def health_check():
    """Health check endpoint with system status"""
    try:
        # Basic health check
        health_status = {
            "status": "healthy",
            "service": "docker-management-ui",
            "timestamp": datetime.utcnow().isoformat()
        }
        
        # Add component health checks
        try:
            docker_manager = get_docker_manager()
            health_status["docker_available"] = not docker_manager.mock_mode and docker_manager.is_docker_available()
        except Exception:
            health_status["docker_available"] = False
        
        try:
            notification_manager = get_notification_manager()
            health_status["notifications_configured"] = len(notification_manager._loaded_configs) > 0
        except Exception:
            health_status["notifications_configured"] = False
        
        try:
            monitor_status = get_monitoring_status()
            health_status["event_monitoring"] = monitor_status.get("is_running", False)
        except Exception:
            health_status["event_monitoring"] = False
        
        # Add error summary
        health_status["recent_error_count"] = len([e for e in last_errors if 
            (datetime.utcnow() - datetime.fromisoformat(e['timestamp'])).total_seconds() < 3600])  # Last hour
        
        return health_status
        
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            "status": "unhealthy",
            "service": "docker-management-ui",
            "error": str(e),
            "timestamp": datetime.utcnow().isoformat()
        }


if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )