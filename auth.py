"""
Authentication system for Docker Management UI
Handles magic link authentication, Google OAuth, and session management
"""
import os
import secrets
import smtplib
import logging
from datetime import datetime, timedelta
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, List
from urllib.parse import urlencode

from fastapi import HTTPException, Request, Response, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import RedirectResponse
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from authlib.integrations.starlette_client import OAuth
from sqlalchemy.orm import Session
from dotenv import load_dotenv

from database import (
    User, UserSession, MagicLinkToken, SessionLocal, get_db
)

load_dotenv()

# Configure logging
logger = logging.getLogger(__name__)

# Configuration
SECRET_KEY = os.getenv("SECRET_KEY", "change-this-to-a-secure-random-string")
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
ALLOWED_EMAILS = os.getenv("ALLOWED_EMAILS", "").split(",")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD")
FROM_EMAIL = os.getenv("FROM_EMAIL", "Docker Manager <noreply@example.com>")
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")

# Initialize serializer for magic links
serializer = URLSafeTimedSerializer(SECRET_KEY)

# Initialize OAuth
oauth = OAuth()
google_oauth = None

def init_oauth():
    """Initialize OAuth configuration"""
    global google_oauth
    if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
        google_oauth = oauth.register(
            name='google',
            client_id=GOOGLE_CLIENT_ID,
            client_secret=GOOGLE_CLIENT_SECRET,
            server_metadata_url='https://accounts.google.com/.well-known/openid_configuration',
            client_kwargs={
                'scope': 'openid email profile'
            }
        )
        return True
    return False

# Initialize OAuth on module load
oauth_configured = init_oauth()

# Security scheme for FastAPI
security = HTTPBearer(auto_error=False)


class AuthenticationError(Exception):
    """Custom exception for authentication errors"""
    pass


class MagicLinkService:
    """Service for handling magic link authentication"""
    
    @staticmethod
    def generate_magic_link(email: str, db: Session) -> str:
        """Generate a magic link for the given email"""
        if not email or "@" not in email:
            raise AuthenticationError("Invalid email address")
        
        # Check if email is allowed (if ALLOWED_EMAILS is configured)
        if ALLOWED_EMAILS is not None and len(ALLOWED_EMAILS) > 0 and ALLOWED_EMAILS != ['']:
            if email not in ALLOWED_EMAILS:
                raise AuthenticationError("Email not authorized")
        
        # Generate secure token
        token_data = {
            'email': email,
            'timestamp': datetime.utcnow().isoformat()
        }
        token = serializer.dumps(token_data)
        
        # Store token in database
        magic_token = MagicLinkToken.create_token(email, minutes=15)
        magic_token.token = token
        db.add(magic_token)
        db.commit()
        
        # Generate magic link URL
        magic_link = f"{BASE_URL}/auth/verify?token={token}"
        return magic_link
    
    @staticmethod
    def send_magic_link_email(email: str, magic_link: str) -> bool:
        """Send magic link via email"""
        logger.info(f"Attempting to send magic link email to {email}")
        
        if not SMTP_USER or not SMTP_PASSWORD:
            # For development, just log the magic link
            logger.info(f"Development mode: Magic link for {email}: {magic_link}")
            print(f"Magic link for {email}: {magic_link}")
            return True
        
        try:
            # Create email message
            logger.info(f"Creating email message for {email}")
            msg = MIMEMultipart('alternative')
            msg['Subject'] = "Docker Manager - Sign In Link"
            msg['From'] = FROM_EMAIL
            msg['To'] = email
            
            # Create HTML and text versions
            text_content = f"""
            Hi there!
            
            Click the link below to sign in to Docker Manager:
            {magic_link}
            
            This link will expire in 15 minutes.
            
            If you didn't request this, you can safely ignore this email.
            """
            
            html_content = f"""
            <html>
            <body>
                <h2>Docker Manager Sign In</h2>
                <p>Hi there!</p>
                <p>Click the button below to sign in to Docker Manager:</p>
                <p>
                    <a href="{magic_link}" 
                       style="background-color: #ff6600; color: white; padding: 12px 24px; 
                              text-decoration: none; border-radius: 4px; display: inline-block;">
                        Sign In to Docker Manager
                    </a>
                </p>
                <p>Or copy and paste this link: <br><code>{magic_link}</code></p>
                <p><small>This link will expire in 15 minutes.</small></p>
                <p><small>If you didn't request this, you can safely ignore this email.</small></p>
            </body>
            </html>
            """
            
            # Attach parts
            text_part = MIMEText(text_content, 'plain')
            html_part = MIMEText(html_content, 'html')
            msg.attach(text_part)
            msg.attach(html_part)
            
            # Send email
            logger.info(f"Connecting to SMTP server {SMTP_HOST}:{SMTP_PORT}")
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.send_message(msg)
            
            logger.info(f"Magic link email sent successfully to {email}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to send email to {email}: {e}")
            print(f"Failed to send email: {e}")
            return False
    
    @staticmethod
    def verify_magic_link(token: str, db: Session) -> Optional[User]:
        """Verify magic link token and return user"""
        try:
            # Verify token signature and expiration (15 minutes)
            token_data = serializer.loads(token, max_age=900)  # 15 minutes
            email = token_data.get('email')
            
            if not email:
                raise AuthenticationError("Invalid token data")
            
            # Check token in database
            magic_token = db.query(MagicLinkToken).filter(
                MagicLinkToken.token == token,
                MagicLinkToken.email == email
            ).first()
            
            if not magic_token or not magic_token.is_valid():
                raise AuthenticationError("Token not found or already used")
            
            # Mark token as used
            magic_token.mark_as_used()
            
            # Get or create user
            user = db.query(User).filter(User.email == email).first()
            if not user:
                user = User(
                    email=email,
                    is_admin=email in ALLOWED_EMAILS[:1] if ALLOWED_EMAILS else False,  # First email is admin
                    is_active=True
                )
                db.add(user)
            
            user.update_last_login()
            db.commit()
            
            return user
            
        except SignatureExpired:
            raise AuthenticationError("Magic link has expired")
        except BadSignature:
            raise AuthenticationError("Invalid magic link")
        except Exception as e:
            raise AuthenticationError(f"Token verification failed: {str(e)}")


class GoogleOAuthService:
    """Service for handling Google OAuth authentication"""
    
    @staticmethod
    def is_configured() -> bool:
        """Check if Google OAuth is properly configured"""
        return oauth_configured and google_oauth is not None
    
    @staticmethod
    def get_authorization_url(request: Request) -> str:
        """Get Google OAuth authorization URL"""
        if not GoogleOAuthService.is_configured():
            raise AuthenticationError("Google OAuth not configured")
        
        redirect_uri = f"{BASE_URL}/auth/callback"
        return str(request.url_for('google_callback'))
    
    @staticmethod
    async def initiate_oauth_flow(request: Request):
        """Initiate Google OAuth flow"""
        if not GoogleOAuthService.is_configured():
            raise AuthenticationError("Google OAuth not configured")
        
        redirect_uri = f"{BASE_URL}/auth/callback"
        return await google_oauth.authorize_redirect(request, redirect_uri)
    
    @staticmethod
    async def handle_callback(request: Request, db: Session) -> Optional[User]:
        """Handle Google OAuth callback"""
        if not GoogleOAuthService.is_configured():
            raise AuthenticationError("Google OAuth not configured")
        
        try:
            # Get token from Google
            token = await google_oauth.authorize_access_token(request)
            
            if not token:
                raise AuthenticationError("Failed to get access token from Google")
            
            user_info = token.get('userinfo')
            if not user_info:
                # Try to get user info from ID token
                id_token = token.get('id_token')
                if id_token:
                    user_info = id_token
                else:
                    raise AuthenticationError("Failed to get user information from Google")
            
            email = user_info.get('email')
            if not email:
                raise AuthenticationError("No email address provided by Google")
            
            google_id = user_info.get('sub')
            name = user_info.get('name', '')
            picture = user_info.get('picture', '')
            
            # Check if email is allowed
            if ALLOWED_EMAILS and len(ALLOWED_EMAILS) > 0 and ALLOWED_EMAILS != ['']:
                if email not in ALLOWED_EMAILS:
                    raise AuthenticationError("Email not authorized for this application")
            
            # Get or create user
            user = db.query(User).filter(User.email == email).first()
            if not user:
                # Create new user
                user = User(
                    email=email,
                    google_id=google_id,
                    is_admin=email in ALLOWED_EMAILS[:1] if ALLOWED_EMAILS else False,
                    is_active=True
                )
                db.add(user)
                db.flush()  # Get the user ID
            else:
                # Update existing user
                if not user.google_id and google_id:
                    user.google_id = google_id
                
                # Reactivate user if they were deactivated
                if not user.is_active:
                    user.is_active = True
            
            user.update_last_login()
            db.commit()
            
            return user
            
        except Exception as e:
            db.rollback()
            if isinstance(e, AuthenticationError):
                raise
            raise AuthenticationError(f"OAuth callback failed: {str(e)}")
    
    @staticmethod
    def get_oauth_user_info(token: dict) -> dict:
        """Extract user information from OAuth token"""
        user_info = token.get('userinfo', {})
        if not user_info:
            # Fallback to ID token
            id_token = token.get('id_token', {})
            user_info = id_token
        
        return {
            'email': user_info.get('email'),
            'google_id': user_info.get('sub'),
            'name': user_info.get('name', ''),
            'picture': user_info.get('picture', ''),
            'email_verified': user_info.get('email_verified', False)
        }


class SessionService:
    """Service for handling user sessions"""
    
    @staticmethod
    def create_session(user: User, db: Session, request: Request) -> str:
        """Create a new user session"""
        # Clean up expired sessions
        SessionService.cleanup_expired_sessions(db)
        
        # Create new session
        session = UserSession.create_session(user.id, hours=24)
        session.user_agent = request.headers.get('user-agent', '')[:500]
        session.ip_address = request.client.host if request.client else None
        
        db.add(session)
        db.commit()
        
        return session.id
    
    @staticmethod
    def get_user_from_session(session_id: str, db: Session) -> Optional[User]:
        """Get user from session ID"""
        if not session_id:
            return None
        
        session = db.query(UserSession).filter(
            UserSession.id == session_id,
            UserSession.is_active == True
        ).first()
        
        if not session or not session.is_valid():
            return None
        
        return session.user
    
    @staticmethod
    def invalidate_session(session_id: str, db: Session) -> bool:
        """Invalidate a user session"""
        session = db.query(UserSession).filter(UserSession.id == session_id).first()
        if session:
            session.is_active = False
            db.commit()
            return True
        return False
    
    @staticmethod
    def cleanup_expired_sessions(db: Session) -> int:
        """Clean up expired sessions"""
        expired_sessions = db.query(UserSession).filter(
            UserSession.expires_at < datetime.utcnow()
        ).all()
        
        count = len(expired_sessions)
        for session in expired_sessions:
            session.is_active = False
        
        db.commit()
        return count


class AuthService:
    """Main authentication service"""
    
    @staticmethod
    def get_current_user(request: Request, db: Session = None) -> Optional[User]:
        """Get current user from request"""
        if db is None:
            db = next(get_db())
        
        # Try to get session from cookie
        session_id = request.cookies.get('session_id')
        if session_id:
            user = SessionService.get_user_from_session(session_id, db)
            if user and user.is_active:
                return user
        
        return None
    
    @staticmethod
    def set_session_cookie(response: Response, session_id: str) -> None:
        """Set session cookie in response"""
        response.set_cookie(
            key="session_id",
            value=session_id,
            max_age=86400,  # 24 hours
            httponly=True,
            secure=False,  # Set to True in production with HTTPS
            samesite="lax"
        )
    
    @staticmethod
    def clear_session_cookie(response: Response) -> None:
        """Clear session cookie"""
        response.delete_cookie(key="session_id")
    
    @staticmethod
    async def send_magic_link(email: str, db: Session) -> bool:
        """Send magic link to email"""
        logger.info(f"Processing magic link request for {email}")
        try:
            magic_link = MagicLinkService.generate_magic_link(email, db)
            logger.info(f"Generated magic link for {email}")
            result = MagicLinkService.send_magic_link_email(email, magic_link)
            logger.info(f"Magic link email result for {email}: {result}")
            return result
        except AuthenticationError:
            raise
        except Exception as e:
            logger.error(f"Failed to send magic link for {email}: {e}")
            raise AuthenticationError(f"Failed to send magic link: {str(e)}")
    
    @staticmethod
    def verify_and_login(token: str, db: Session, request: Request) -> tuple[User, str]:
        """Verify magic link and create session"""
        user = MagicLinkService.verify_magic_link(token, db)
        if not user:
            raise AuthenticationError("Invalid or expired token")
        
        session_id = SessionService.create_session(user, db, request)
        return user, session_id
    
    @staticmethod
    async def google_login(request: Request, db: Session) -> tuple[User, str]:
        """Handle Google OAuth login"""
        user = await GoogleOAuthService.handle_callback(request, db)
        if not user:
            raise AuthenticationError("Google login failed")
        
        session_id = SessionService.create_session(user, db, request)
        return user, session_id
    
    @staticmethod
    async def initiate_google_oauth(request: Request):
        """Initiate Google OAuth flow"""
        return await GoogleOAuthService.initiate_oauth_flow(request)
    
    @staticmethod
    def logout(session_id: str, db: Session) -> bool:
        """Logout user by invalidating session"""
        return SessionService.invalidate_session(session_id, db)


# FastAPI dependency for authentication
async def get_current_user_dependency(request: Request, db: Session = Depends(get_db)) -> Optional[User]:
    """FastAPI dependency to get current user"""
    return AuthService.get_current_user(request, db)


# FastAPI dependency for required authentication
async def require_authentication(request: Request, db: Session = Depends(get_db)) -> User:
    """FastAPI dependency that requires authentication"""
    user = AuthService.get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


# FastAPI dependency for admin authentication
async def require_admin(request: Request, db: Session = Depends(get_db)) -> User:
    """FastAPI dependency that requires admin authentication"""
    user = AuthService.get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


# Authentication middleware
class AuthenticationMiddleware:
    """Middleware for handling authentication and redirects"""
    
    def __init__(self, app):
        self.app = app
        # Routes that don't require authentication
        self.public_routes = {
            "/login",
            "/auth/magic-link", 
            "/auth/verify",
            "/auth/google",
            "/auth/callback",
            "/health",
            "/static",
            "/docs",
            "/redoc",
            "/openapi.json"
        }
    
    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        
        # Get request path
        path = scope["path"]
        
        # Check if route is public or static
        if self._is_public_route(path):
            await self.app(scope, receive, send)
            return
        
        # For protected routes, check authentication
        request = Request(scope, receive)
        
        # Get database session
        db = next(get_db())
        try:
            user = AuthService.get_current_user(request, db)
            
            if not user:
                # User not authenticated, redirect to login
                if self._is_htmx_request(request):
                    # For HTMX requests, return redirect header
                    response = Response(
                        status_code=401,
                        headers={"HX-Redirect": "/login"}
                    )
                else:
                    # For regular requests, redirect to login
                    response = RedirectResponse(url="/login", status_code=302)
                
                await response(scope, receive, send)
                return
            
            # User is authenticated, continue with request
            await self.app(scope, receive, send)
            
        finally:
            db.close()
    
    def _is_public_route(self, path: str) -> bool:
        """Check if route is public (doesn't require authentication)"""
        # Check exact matches
        if path in self.public_routes:
            return True
        
        # Check prefixes for static files and auth routes
        public_prefixes = ["/static/", "/auth/"]
        return any(path.startswith(prefix) for prefix in public_prefixes)
    
    def _is_htmx_request(self, request: Request) -> bool:
        """Check if request is from HTMX"""
        return request.headers.get("HX-Request") == "true"


# Route protection decorators
def require_auth(func):
    """Decorator to require authentication for a route"""
    async def wrapper(*args, **kwargs):
        # Extract request from args/kwargs
        request = None
        for arg in args:
            if isinstance(arg, Request):
                request = arg
                break
        
        if not request:
            raise HTTPException(status_code=500, detail="Request not found")
        
        # Check authentication
        db = next(get_db())
        try:
            user = AuthService.get_current_user(request, db)
            if not user:
                if request.headers.get("HX-Request") == "true":
                    raise HTTPException(
                        status_code=401, 
                        detail="Authentication required",
                        headers={"HX-Redirect": "/login"}
                    )
                else:
                    raise HTTPException(status_code=401, detail="Authentication required")
            
            # Add user to kwargs
            kwargs['current_user'] = user
            return await func(*args, **kwargs)
        finally:
            db.close()
    
    return wrapper


def require_admin_auth(func):
    """Decorator to require admin authentication for a route"""
    async def wrapper(*args, **kwargs):
        # Extract request from args/kwargs
        request = None
        for arg in args:
            if isinstance(arg, Request):
                request = arg
                break
        
        if not request:
            raise HTTPException(status_code=500, detail="Request not found")
        
        # Check authentication and admin status
        db = next(get_db())
        try:
            user = AuthService.get_current_user(request, db)
            if not user:
                if request.headers.get("HX-Request") == "true":
                    raise HTTPException(
                        status_code=401, 
                        detail="Authentication required",
                        headers={"HX-Redirect": "/login"}
                    )
                else:
                    raise HTTPException(status_code=401, detail="Authentication required")
            
            if not user.is_admin:
                raise HTTPException(status_code=403, detail="Admin access required")
            
            # Add user to kwargs
            kwargs['current_user'] = user
            return await func(*args, **kwargs)
        finally:
            db.close()
    
    return wrapper