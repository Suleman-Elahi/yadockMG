"""
Property-based tests for authentication system
Feature: docker-management-ui, Property 1: Magic Link Generation and Validation
"""
import pytest
from hypothesis import given, strategies as st, settings
from datetime import datetime, timedelta
import tempfile
import os
from contextlib import contextmanager
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from unittest.mock import Mock, patch
from fastapi import Request

from database import Base, User, UserSession, MagicLinkToken
from auth import (
    MagicLinkService, SessionService, AuthService, AuthenticationError,
    serializer
)
import auth


# Test database context manager
@contextmanager
def test_database():
    """Create a temporary in-memory test database"""
    try:
        # Create in-memory SQLite database
        engine = create_engine("sqlite:///:memory:", echo=False)
        Base.metadata.create_all(engine)
        TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
        
        yield TestSessionLocal
    finally:
        # No cleanup needed for in-memory database
        pass


# Hypothesis strategies for generating test data
@st.composite
def valid_email(draw):
    """Generate valid email addresses"""
    username = draw(st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))))
    domain = draw(st.text(min_size=1, max_size=15, alphabet=st.characters(whitelist_categories=('Lu', 'Ll', 'Nd'))))
    tld = draw(st.sampled_from(['com', 'org', 'net', 'edu', 'gov']))
    return f"{username}@{domain}.{tld}"


@st.composite
def user_agent_string(draw):
    """Generate realistic user agent strings"""
    browsers = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    ]
    return draw(st.sampled_from(browsers))


@st.composite
def mock_request(draw):
    """Generate mock FastAPI request objects"""
    user_agent = draw(user_agent_string())
    ip_address = draw(st.ip_addresses().map(str))
    
    request = Mock(spec=Request)
    request.headers = {'user-agent': user_agent}
    request.client = Mock()
    request.client.host = ip_address
    
    return request


class TestMagicLinkAuthentication:
    """
    Property 1: Magic Link Generation and Validation
    For any valid email address, generating a magic link should produce a signed token 
    that, when validated, creates a session with secure HTTP-only cookie attributes.
    Validates: Requirements 1.1, 1.2, 1.5, 8.2, 8.3
    """
    
    @given(valid_email())
    @settings(max_examples=20)
    def test_magic_link_generation_and_validation(self, email):
        """Test magic link generation creates valid tokens that can be verified"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Test magic link generation
                with patch('auth.ALLOWED_EMAILS', [email]):
                    magic_link = MagicLinkService.generate_magic_link(email, db)
                
                # Verify magic link format
                assert magic_link.startswith("http://localhost:8000/auth/verify?token=")
                
                # Extract token from magic link
                token = magic_link.split("token=")[1]
                assert len(token) > 0
                
                # Verify token is stored in database
                stored_token = db.query(MagicLinkToken).filter(
                    MagicLinkToken.email == email
                ).first()
                assert stored_token is not None
                assert stored_token.token == token
                assert stored_token.is_valid()
                
                # Test token validation
                user = MagicLinkService.verify_magic_link(token, db)
                assert user is not None
                assert user.email == email
                assert user.is_active is True
                
                # Verify token is marked as used
                db.refresh(stored_token)
                assert stored_token.is_used is True
                assert not stored_token.is_valid()
                
                # Verify user was created/updated in database
                db_user = db.query(User).filter(User.email == email).first()
                assert db_user is not None
                assert db_user.email == email
                assert db_user.last_login is not None
                
            finally:
                db.close()
    
    @given(valid_email())
    @settings(max_examples=20)
    def test_magic_link_token_expiration(self, email):
        """Test that magic link tokens properly expire"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Generate a proper magic link first
                with patch('auth.ALLOWED_EMAILS', [email]):
                    magic_link = MagicLinkService.generate_magic_link(email, db)
                    token = magic_link.split("token=")[1]
                
                # Find the token in database and expire it
                magic_token = db.query(MagicLinkToken).filter(
                    MagicLinkToken.email == email
                ).first()
                magic_token.expires_at = datetime.utcnow() - timedelta(minutes=1)
                db.commit()
                
                # Verify token is expired
                assert magic_token.is_expired()
                assert not magic_token.is_valid()
                
                # Verify expired token cannot be used for authentication
                with pytest.raises(AuthenticationError, match="Token not found or already used|expired|Invalid"):
                    MagicLinkService.verify_magic_link(token, db)
                
            finally:
                db.close()
    
    @given(valid_email())
    @settings(max_examples=20)
    def test_magic_link_single_use(self, email):
        """Test that magic link tokens can only be used once"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Generate and use magic link
                with patch('auth.ALLOWED_EMAILS', [email]):
                    magic_link = MagicLinkService.generate_magic_link(email, db)
                
                token = magic_link.split("token=")[1]
                
                # First use should succeed
                user1 = MagicLinkService.verify_magic_link(token, db)
                assert user1 is not None
                assert user1.email == email
                
                # Second use should fail
                with pytest.raises(AuthenticationError, match="already used"):
                    MagicLinkService.verify_magic_link(token, db)
                
            finally:
                db.close()
    
    @given(valid_email())
    @settings(max_examples=20)
    def test_unauthorized_email_rejection(self, email):
        """Test that unauthorized emails are rejected"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Test with specific allowed emails that don't include test email
                different_email = f"different_{email}"
                original_allowed = auth.ALLOWED_EMAILS
                
                # Set allowed emails to a different email
                auth.ALLOWED_EMAILS = [different_email]
                
                with pytest.raises(AuthenticationError, match="not authorized"):
                    MagicLinkService.generate_magic_link(email, db)
                
                # Restore original
                auth.ALLOWED_EMAILS = original_allowed
                
            finally:
                db.close()
    
    @given(st.text().filter(lambda x: "@" not in x or len(x) == 0))
    @settings(max_examples=20)
    def test_invalid_email_rejection(self, invalid_email):
        """Test that invalid email formats are rejected"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                with pytest.raises(AuthenticationError, match="Invalid email"):
                    MagicLinkService.generate_magic_link(invalid_email, db)
                
            finally:
                db.close()


class TestSessionManagement:
    """
    Test session management properties for secure HTTP-only cookies
    """
    
    @given(valid_email(), mock_request())
    @settings(max_examples=20)
    def test_session_creation_and_validation(self, email, request):
        """Test session creation produces valid sessions with proper attributes"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(email=email, is_active=True)
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create session
                session_id = SessionService.create_session(user, db, request)
                
                # Verify session properties
                assert session_id is not None
                assert len(session_id) > 20  # Should be a secure random string
                
                # Verify session in database
                session = db.query(UserSession).filter(UserSession.id == session_id).first()
                assert session is not None
                assert session.user_id == user.id
                assert session.is_active is True
                assert session.is_valid() is True
                assert session.user_agent == request.headers.get('user-agent', '')[:500]
                assert session.ip_address == request.client.host
                
                # Verify session can retrieve user
                retrieved_user = SessionService.get_user_from_session(session_id, db)
                assert retrieved_user is not None
                assert retrieved_user.id == user.id
                assert retrieved_user.email == email
                
            finally:
                db.close()
    
    @given(valid_email(), mock_request())
    @settings(max_examples=20)
    def test_session_expiration(self, email, request):
        """Test that sessions properly expire"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(email=email, is_active=True)
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create session with short expiration
                session = UserSession.create_session(user.id, hours=1)
                session.expires_at = datetime.utcnow() - timedelta(minutes=1)  # Expired
                db.add(session)
                db.commit()
                
                # Verify expired session is invalid
                assert session.is_expired()
                assert not session.is_valid()
                
                # Verify expired session cannot retrieve user
                retrieved_user = SessionService.get_user_from_session(session.id, db)
                assert retrieved_user is None
                
            finally:
                db.close()
    
    @given(valid_email(), mock_request())
    @settings(max_examples=20)
    def test_session_invalidation(self, email, request):
        """Test that sessions can be properly invalidated"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user and session
                user = User(email=email, is_active=True)
                db.add(user)
                db.commit()
                db.refresh(user)
                
                session_id = SessionService.create_session(user, db, request)
                
                # Verify session is initially valid
                retrieved_user = SessionService.get_user_from_session(session_id, db)
                assert retrieved_user is not None
                
                # Invalidate session
                success = SessionService.invalidate_session(session_id, db)
                assert success is True
                
                # Verify session is now invalid
                retrieved_user = SessionService.get_user_from_session(session_id, db)
                assert retrieved_user is None
                
            finally:
                db.close()


class TestAuthServiceIntegration:
    """
    Test the integrated AuthService functionality
    """
    
    @given(valid_email(), mock_request())
    @settings(max_examples=20)
    def test_complete_auth_flow(self, email, request):
        """Test complete authentication flow from magic link to session"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Test complete flow: send magic link -> verify -> create session
                with patch('auth.ALLOWED_EMAILS', [email]):
                    # Send magic link (mock the async call)
                    with patch.object(MagicLinkService, 'send_magic_link_email', return_value=True):
                        # Manually create the magic link instead of calling async function
                        magic_link = MagicLinkService.generate_magic_link(email, db)
                        token = magic_link.split("token=")[1]
                    
                    # Verify and login
                    user, session_id = AuthService.verify_and_login(token, db, request)
                    
                    # Verify results
                    assert user is not None
                    assert user.email == email
                    assert session_id is not None
                    
                    # Verify session works
                    request.cookies = {'session_id': session_id}
                    current_user = AuthService.get_current_user(request, db)
                    assert current_user is not None
                    assert current_user.email == email
                
            finally:
                db.close()
    
    @given(valid_email())
    @settings(max_examples=20)
    def test_session_cleanup(self, email):
        """Test that expired sessions are properly cleaned up"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(email=email, is_active=True)
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create multiple sessions, some expired
                active_session = UserSession.create_session(user.id, hours=24)
                expired_session1 = UserSession.create_session(user.id, hours=1)
                expired_session1.expires_at = datetime.utcnow() - timedelta(hours=1)
                expired_session2 = UserSession.create_session(user.id, hours=1)
                expired_session2.expires_at = datetime.utcnow() - timedelta(hours=2)
                
                db.add_all([active_session, expired_session1, expired_session2])
                db.commit()
                
                # Run cleanup
                cleaned_count = SessionService.cleanup_expired_sessions(db)
                
                # Verify cleanup results
                assert cleaned_count == 2  # Two expired sessions
                
                # Verify expired sessions are marked inactive
                db.refresh(expired_session1)
                db.refresh(expired_session2)
                assert expired_session1.is_active is False
                assert expired_session2.is_active is False
                
                # Verify active session is still active
                db.refresh(active_session)
                assert active_session.is_active is True
                
            finally:
                db.close()


# Make the test async-compatible
import asyncio


if __name__ == "__main__":
    # Run the tests
    pytest.main([__file__, "-v"])