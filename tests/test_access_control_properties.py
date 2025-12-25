"""
Property-based tests for access control enforcement
Feature: docker-management-ui, Property 3: Access Control Enforcement
"""
import pytest
from hypothesis import given, strategies as st, settings
from datetime import datetime, timedelta
from contextlib import contextmanager
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from unittest.mock import Mock, patch, AsyncMock
from fastapi import Request, HTTPException
from fastapi.testclient import TestClient

from database import Base, User, UserSession
from auth import (
    AuthService, AuthenticationMiddleware, require_authentication, 
    require_admin, get_current_user_dependency, require_auth, require_admin_auth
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
def mock_request_with_session(draw, session_id=None):
    """Generate mock FastAPI request objects with session cookies"""
    user_agent = draw(st.sampled_from([
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"
    ]))
    ip_address = draw(st.ip_addresses().map(str))
    is_htmx = draw(st.booleans())
    
    request = Mock(spec=Request)
    request.headers = {'user-agent': user_agent}
    if is_htmx:
        request.headers['HX-Request'] = 'true'
    request.client = Mock()
    request.client.host = ip_address
    
    # Mock cookies
    cookies = {}
    if session_id:
        cookies['session_id'] = session_id
    request.cookies = cookies
    
    return request


@st.composite
def user_data(draw):
    """Generate user data for testing"""
    email = draw(valid_email())
    is_admin = draw(st.booleans())
    is_active = draw(st.booleans())
    
    return {
        'email': email,
        'is_admin': is_admin,
        'is_active': is_active
    }


@st.composite
def protected_route_path(draw):
    """Generate protected route paths"""
    return draw(st.sampled_from([
        "/",
        "/containers",
        "/settings",
        "/admin",
        "/api/containers",
        "/api/stats"
    ]))


@st.composite
def public_route_path(draw):
    """Generate public route paths"""
    return draw(st.sampled_from([
        "/login",
        "/auth/magic-link",
        "/auth/verify",
        "/auth/google",
        "/auth/callback",
        "/health",
        "/static/style.css",
        "/static/app.js"
    ]))


class TestAccessControlEnforcement:
    """
    Property 3: Access Control Enforcement
    For any protected route, the system should only allow access to authenticated users
    and redirect unauthenticated users to the login page.
    Validates: Requirements 1.4, 8.1, 8.4
    """
    
    @given(user_data())
    @settings(max_examples=20)
    def test_authenticated_user_access_granted(self, user_info):
        """Test that authenticated active users can access protected routes"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create active user
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True  # Force active for this test
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create valid session
                session = UserSession.create_session(user.id, hours=1)
                db.add(session)
                db.commit()
                db.refresh(session)
                
                # Mock request with session
                request = Mock(spec=Request)
                request.cookies = {'session_id': session.id}
                
                # Test get_current_user returns user
                with patch('auth.get_db', return_value=iter([db])):
                    current_user = AuthService.get_current_user(request, db)
                    assert current_user is not None
                    assert current_user.id == user.id
                    assert current_user.email == user_info['email']
                    assert current_user.is_active is True
                
            finally:
                db.close()
    
    @given(user_data())
    @settings(max_examples=20)
    def test_inactive_user_access_denied(self, user_info):
        """Test that inactive users cannot access protected routes"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create inactive user
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=False
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create session for inactive user
                session = UserSession.create_session(user.id, hours=1)
                db.add(session)
                db.commit()
                db.refresh(session)
                
                # Mock request with session
                request = Mock(spec=Request)
                request.cookies = {'session_id': session.id}
                
                # Test get_current_user returns None for inactive user
                with patch('auth.get_db', return_value=iter([db])):
                    current_user = AuthService.get_current_user(request, db)
                    assert current_user is None
                
            finally:
                db.close()
    
    @given(st.text(min_size=10, max_size=50))
    @settings(max_examples=20)
    def test_invalid_session_access_denied(self, invalid_session_id):
        """Test that invalid session IDs deny access"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Mock request with invalid session
                request = Mock(spec=Request)
                request.cookies = {'session_id': invalid_session_id}
                
                # Test get_current_user returns None
                with patch('auth.get_db', return_value=iter([db])):
                    current_user = AuthService.get_current_user(request, db)
                    assert current_user is None
                
            finally:
                db.close()
    
    @given(user_data())
    @settings(max_examples=20)
    def test_expired_session_access_denied(self, user_info):
        """Test that expired sessions deny access"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create expired session
                session = UserSession.create_session(user.id, hours=1)
                # Manually set expiration to past
                session.expires_at = datetime.utcnow() - timedelta(hours=1)
                db.add(session)
                db.commit()
                db.refresh(session)
                
                # Mock request with expired session
                request = Mock(spec=Request)
                request.cookies = {'session_id': session.id}
                
                # Test get_current_user returns None for expired session
                with patch('auth.get_db', return_value=iter([db])):
                    current_user = AuthService.get_current_user(request, db)
                    assert current_user is None
                
            finally:
                db.close()
    
    @given(user_data())
    @settings(max_examples=20)
    async def test_require_authentication_dependency(self, user_info):
        """Test require_authentication FastAPI dependency"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Test with no session (should raise HTTPException)
                request = Mock(spec=Request)
                request.cookies = {}
                
                with patch('auth.get_db', return_value=iter([db])):
                    with pytest.raises(HTTPException) as exc_info:
                        await require_authentication(request, db)
                    assert exc_info.value.status_code == 401
                
                # Test with valid session
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                session = UserSession.create_session(user.id, hours=1)
                db.add(session)
                db.commit()
                db.refresh(session)
                
                request.cookies = {'session_id': session.id}
                
                with patch('auth.get_db', return_value=iter([db])):
                    authenticated_user = await require_authentication(request, db)
                    assert authenticated_user is not None
                    assert authenticated_user.id == user.id
                
            finally:
                db.close()
    
    @given(user_data())
    @settings(max_examples=20)
    async def test_require_admin_dependency(self, user_info):
        """Test require_admin FastAPI dependency"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                session = UserSession.create_session(user.id, hours=1)
                db.add(session)
                db.commit()
                db.refresh(session)
                
                request = Mock(spec=Request)
                request.cookies = {'session_id': session.id}
                
                with patch('auth.get_db', return_value=iter([db])):
                    if user_info['is_admin']:
                        # Admin user should succeed
                        admin_user = await require_admin(request, db)
                        assert admin_user is not None
                        assert admin_user.is_admin is True
                    else:
                        # Non-admin user should raise 403
                        with pytest.raises(HTTPException) as exc_info:
                            await require_admin(request, db)
                        assert exc_info.value.status_code == 403
                
            finally:
                db.close()
    
    @given(st.booleans())
    @settings(max_examples=20)
    def test_session_cookie_management(self, secure_cookie):
        """Test session cookie setting and clearing"""
        from fastapi import Response
        
        # Test setting session cookie
        response = Response()
        session_id = "test_session_123"
        
        AuthService.set_session_cookie(response, session_id)
        
        # Verify cookie was set (check headers)
        set_cookie_header = None
        for header_name, header_value in response.headers.items():
            if header_name.lower() == 'set-cookie':
                set_cookie_header = header_value
                break
        
        assert set_cookie_header is not None
        assert f"session_id={session_id}" in set_cookie_header
        assert "HttpOnly" in set_cookie_header
        assert "SameSite=lax" in set_cookie_header
        
        # Test clearing session cookie
        response = Response()
        AuthService.clear_session_cookie(response)
        
        # Verify cookie was cleared
        set_cookie_header = None
        for header_name, header_value in response.headers.items():
            if header_name.lower() == 'set-cookie':
                set_cookie_header = header_value
                break
        
        assert set_cookie_header is not None
        assert "session_id=" in set_cookie_header


class TestAuthenticationMiddleware:
    """Test authentication middleware properties"""
    
    @given(public_route_path())
    @settings(max_examples=20)
    def test_public_routes_accessible_without_auth(self, route_path):
        """Test that public routes are accessible without authentication"""
        middleware = AuthenticationMiddleware(None)
        
        # Test public route detection
        assert middleware._is_public_route(route_path) is True
    
    @given(protected_route_path())
    @settings(max_examples=20)
    def test_protected_routes_require_auth(self, route_path):
        """Test that protected routes require authentication"""
        middleware = AuthenticationMiddleware(None)
        
        # Test protected route detection
        assert middleware._is_public_route(route_path) is False
    
    @given(st.booleans())
    @settings(max_examples=20)
    def test_htmx_request_detection(self, is_htmx):
        """Test HTMX request detection"""
        middleware = AuthenticationMiddleware(None)
        
        request = Mock(spec=Request)
        if is_htmx:
            request.headers = {'HX-Request': 'true'}
        else:
            request.headers = {}
        
        result = middleware._is_htmx_request(request)
        assert result == is_htmx


class TestRouteProtectionDecorators:
    """Test route protection decorator properties"""
    
    @given(user_data())
    @settings(max_examples=20)
    async def test_require_auth_decorator_with_valid_user(self, user_info):
        """Test require_auth decorator with authenticated user"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user and session
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                session = UserSession.create_session(user.id, hours=1)
                db.add(session)
                db.commit()
                
                # Create mock function
                @require_auth
                async def protected_function(request: Request, **kwargs):
                    return {"user": kwargs.get('current_user')}
                
                request = Mock(spec=Request)
                request.cookies = {'session_id': session.id}
                request.headers = {}
                
                with patch('auth.get_db', return_value=iter([db])):
                    result = await protected_function(request)
                    assert result is not None
                    assert result['user'] is not None
                    assert result['user'].email == user_info['email']
                
            finally:
                db.close()
    
    @given(st.booleans())
    @settings(max_examples=20)
    async def test_require_auth_decorator_without_user(self, is_htmx):
        """Test require_auth decorator without authenticated user"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create mock function
                @require_auth
                async def protected_function(request: Request, **kwargs):
                    return {"success": True}
                
                request = Mock(spec=Request)
                request.cookies = {}
                request.headers = {'HX-Request': 'true'} if is_htmx else {}
                
                with patch('auth.get_db', return_value=iter([db])):
                    with pytest.raises(HTTPException) as exc_info:
                        await protected_function(request)
                    
                    assert exc_info.value.status_code == 401
                    if is_htmx:
                        assert "HX-Redirect" in exc_info.value.headers
                
            finally:
                db.close()


class TestSessionManagement:
    """Test session management properties"""
    
    @given(user_data())
    @settings(max_examples=20)
    def test_session_creation_and_retrieval(self, user_info):
        """Test session creation and user retrieval"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(
                    email=user_info['email'],
                    is_admin=user_info['is_admin'],
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create session
                request = Mock(spec=Request)
                request.headers = {'user-agent': 'Test Agent'}
                request.client = Mock()
                request.client.host = '127.0.0.1'
                
                from auth import SessionService
                session_id = SessionService.create_session(user, db, request)
                
                # Verify session was created
                assert session_id is not None
                
                # Retrieve user from session
                retrieved_user = SessionService.get_user_from_session(session_id, db)
                assert retrieved_user is not None
                assert retrieved_user.id == user.id
                assert retrieved_user.email == user_info['email']
                
                # Test session invalidation
                success = SessionService.invalidate_session(session_id, db)
                assert success is True
                
                # Verify user cannot be retrieved from invalidated session
                retrieved_user = SessionService.get_user_from_session(session_id, db)
                assert retrieved_user is None
                
            finally:
                db.close()
    
    @given(st.integers(min_value=1, max_value=10))
    @settings(max_examples=20)
    def test_expired_session_cleanup(self, num_sessions):
        """Test cleanup of expired sessions"""
        with test_database() as test_db:
            db = test_db()
            
            try:
                # Create user
                user = User(
                    email="test@example.com",
                    is_admin=False,
                    is_active=True
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                
                # Create multiple expired sessions
                expired_sessions = []
                for i in range(num_sessions):
                    session = UserSession.create_session(user.id, hours=1)
                    # Make session expired
                    session.expires_at = datetime.utcnow() - timedelta(hours=1)
                    expired_sessions.append(session)
                    db.add(session)
                
                db.commit()
                
                # Cleanup expired sessions
                from auth import SessionService
                cleaned_count = SessionService.cleanup_expired_sessions(db)
                
                # Verify correct number of sessions were cleaned
                assert cleaned_count == num_sessions
                
                # Verify sessions are marked as inactive
                for session in expired_sessions:
                    db.refresh(session)
                    assert session.is_active is False
                
            finally:
                db.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])