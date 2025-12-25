"""
Database models and configuration for Docker Management UI
"""
from datetime import datetime, timedelta
from typing import List, Optional
import json

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Integer, String, Text, 
    create_engine, event
)
from sqlalchemy.orm import declarative_base, sessionmaker, Session, relationship
from sqlalchemy.sql import func
import os
from dotenv import load_dotenv

load_dotenv()

# Database configuration
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./docker_manager.db")

# Create engine
engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False} if "sqlite" in DATABASE_URL else {},
    echo=os.getenv("DEBUG", "false").lower() == "true"
)

# Create session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Base class for all models
Base = declarative_base()


class User(Base):
    """User model for authentication and authorization"""
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    google_id = Column(String(255), unique=True, nullable=True)
    is_admin = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_login = Column(DateTime(timezone=True), nullable=True)
    
    # Relationships
    sessions = relationship("UserSession", back_populates="user", cascade="all, delete-orphan")
    notification_configs = relationship("NotificationConfig", back_populates="user", cascade="all, delete-orphan")
    
    def __repr__(self) -> str:
        return f"<User(id={self.id}, email='{self.email}')>"
    
    def is_allowed_email(self, allowed_emails: List[str]) -> bool:
        """Check if user's email is in the allowed list"""
        return self.email in allowed_emails
    
    def update_last_login(self) -> None:
        """Update the last login timestamp"""
        self.last_login = datetime.utcnow()


class UserSession(Base):
    """User session model for maintaining login state"""
    __tablename__ = "user_sessions"
    
    id = Column(String(255), primary_key=True, index=True)  # Session token
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    user_agent = Column(String(500), nullable=True)
    ip_address = Column(String(45), nullable=True)  # IPv6 compatible
    
    # Relationships
    user = relationship("User", back_populates="sessions")
    
    def __repr__(self) -> str:
        return f"<UserSession(id='{self.id}', user_id={self.user_id})>"
    
    def is_expired(self) -> bool:
        """Check if the session has expired"""
        return datetime.utcnow() > self.expires_at
    
    def is_valid(self) -> bool:
        """Check if the session is valid (active and not expired)"""
        return self.is_active and not self.is_expired()
    
    @classmethod
    def create_session(cls, user_id: int, hours: int = 24) -> "UserSession":
        """Create a new session with expiration"""
        import secrets
        session_id = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(hours=hours)
        
        return cls(
            id=session_id,
            user_id=user_id,
            expires_at=expires_at
        )


class NotificationConfig(Base):
    """Notification configuration for users"""
    __tablename__ = "notification_configs"
    
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    service_name = Column(String(100), nullable=False)  # discord, telegram, email, etc.
    service_url = Column(Text, nullable=False)  # Apprise URL format
    is_enabled = Column(Boolean, default=True, nullable=False)
    event_types = Column(Text, nullable=False)  # JSON array of event types
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    
    # Relationships
    user = relationship("User", back_populates="notification_configs")
    
    def __repr__(self) -> str:
        return f"<NotificationConfig(id={self.id}, service='{self.service_name}')>"
    
    def get_event_types(self) -> List[str]:
        """Get the list of enabled event types"""
        try:
            return json.loads(self.event_types)
        except (json.JSONDecodeError, TypeError):
            return []
    
    def set_event_types(self, event_types: List[str]) -> None:
        """Set the list of enabled event types"""
        self.event_types = json.dumps(event_types)
    
    def supports_event(self, event_type: str) -> bool:
        """Check if this config supports a specific event type"""
        return self.is_enabled and event_type in self.get_event_types()


class ContainerState(Base):
    """Container state tracking for change detection"""
    __tablename__ = "container_states"
    
    id = Column(Integer, primary_key=True, index=True)
    container_id = Column(String(255), unique=True, index=True, nullable=False)
    name = Column(String(255), nullable=False)
    image = Column(String(500), nullable=False)
    image_digest = Column(String(255), nullable=True)
    status = Column(String(50), nullable=False)  # running, stopped, paused, etc.
    created_at = Column(DateTime(timezone=True), nullable=False)
    last_seen = Column(DateTime(timezone=True), server_default=func.now())
    last_status_change = Column(DateTime(timezone=True), server_default=func.now())
    is_tracked = Column(Boolean, default=True, nullable=False)
    labels = Column(Text, nullable=True)  # JSON object of container labels
    
    def __repr__(self) -> str:
        return f"<ContainerState(id='{self.container_id}', name='{self.name}', status='{self.status}')>"
    
    def get_labels(self) -> dict:
        """Get the container labels as a dictionary"""
        try:
            return json.loads(self.labels) if self.labels else {}
        except (json.JSONDecodeError, TypeError):
            return {}
    
    def set_labels(self, labels: dict) -> None:
        """Set the container labels from a dictionary"""
        self.labels = json.dumps(labels) if labels else None
    
    def update_status(self, new_status: str) -> bool:
        """Update container status and return True if changed"""
        if self.status != new_status:
            self.status = new_status
            self.last_status_change = datetime.utcnow()
            return True
        return False
    
    def update_last_seen(self) -> None:
        """Update the last seen timestamp"""
        self.last_seen = datetime.utcnow()
    
    def is_new_deployment(self, image_digest: str) -> bool:
        """Check if this represents a new deployment (different image)"""
        return self.image_digest != image_digest


class MagicLinkToken(Base):
    """Magic link tokens for passwordless authentication"""
    __tablename__ = "magic_link_tokens"
    
    id = Column(Integer, primary_key=True, index=True)
    token = Column(String(255), unique=True, index=True, nullable=False)
    email = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    is_used = Column(Boolean, default=False, nullable=False)
    
    def __repr__(self) -> str:
        return f"<MagicLinkToken(email='{self.email}', used={self.is_used})>"
    
    def is_expired(self) -> bool:
        """Check if the token has expired"""
        return datetime.utcnow() > self.expires_at
    
    def is_valid(self) -> bool:
        """Check if the token is valid (not used and not expired)"""
        return not self.is_used and not self.is_expired()
    
    def mark_as_used(self) -> None:
        """Mark the token as used"""
        self.is_used = True
        self.used_at = datetime.utcnow()
    
    @classmethod
    def create_token(cls, email: str, minutes: int = 15) -> "MagicLinkToken":
        """Create a new magic link token"""
        import secrets
        token = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(minutes=minutes)
        
        return cls(
            token=token,
            email=email,
            expires_at=expires_at
        )


# Database utility functions
def get_db() -> Session:
    """Dependency to get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def create_tables() -> None:
    """Create all database tables"""
    Base.metadata.create_all(bind=engine)


def drop_tables() -> None:
    """Drop all database tables (for testing)"""
    Base.metadata.drop_all(bind=engine)


def init_database() -> None:
    """Initialize the database with tables and default data"""
    create_tables()
    
    # Create default admin user if specified in environment
    admin_email = os.getenv("ADMIN_EMAIL")
    if admin_email:
        db = SessionLocal()
        try:
            existing_user = db.query(User).filter(User.email == admin_email).first()
            if not existing_user:
                admin_user = User(
                    email=admin_email,
                    is_admin=True,
                    is_active=True
                )
                db.add(admin_user)
                db.commit()
                print(f"Created admin user: {admin_email}")
        except Exception as e:
            print(f"Error creating admin user: {e}")
            db.rollback()
        finally:
            db.close()


# SQLite-specific optimizations
@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Set SQLite pragmas for better performance"""
    if "sqlite" in DATABASE_URL:
        cursor = dbapi_connection.cursor()
        # Enable foreign key constraints
        cursor.execute("PRAGMA foreign_keys=ON")
        # Set journal mode to WAL for better concurrency
        cursor.execute("PRAGMA journal_mode=WAL")
        # Set synchronous mode to NORMAL for better performance
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()


if __name__ == "__main__":
    # Initialize database when run directly
    init_database()
    print("Database initialized successfully!")